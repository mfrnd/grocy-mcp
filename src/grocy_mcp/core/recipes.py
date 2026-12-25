"""Core recipe management functions for Grocy."""

from __future__ import annotations

import unicodedata

from grocy_mcp.client import NO_AUTO_LIST, GrocyClient
from grocy_mcp.core.descriptions import (
    LIST_DESCRIPTION_LENGTH,
    DescriptionFormat,
    DescriptionLength,
    description_from_grocy,
    description_to_grocy,
    list_description,
    list_lines,
    with_description,
)
from grocy_mcp.core.locks import keyed_lock, new_registry
from grocy_mcp.core.meal_plan import (
    NO_SERVINGS,
    RERUN,
    Household,
    Need,
    amount_unknown,
    no_servings,
    nothing_known,
    require_shopping_list,
    shopping_actions,
    workflow_meal_plan_shopping_apply_data,
)
from grocy_mcp.core.products import is_truthy_value
from grocy_mcp.core.resolve import resolve_product, resolve_recipe
from grocy_mcp.core.stock import require_own_stock
from grocy_mcp.core.utils import (
    format_amount,
    id_as_text,
    newest_id,
    tidy_amount,
)
from grocy_mcp.exceptions import (
    GrocyAuthError,
    GrocyError,
    GrocyResolveError,
    GrocyServerError,
    GrocyValidationError,
)

_recipe_locks = new_registry()
_copy_locks = new_registry()

# What tells a copied ingredient from the recipe's others: the fields Grocy copies
_COPIED_FIELDS = (
    "product_id",
    "amount",
    "note",
    "qu_id",
    "only_check_single_unit_in_stock",
    "ingredient_group",
    "not_check_stock_fulfillment",
    "variable_amount",
    "price_factor",
)


async def recipe_list(
    client: GrocyClient,
    description_length: DescriptionLength = LIST_DESCRIPTION_LENGTH,
    description_format: DescriptionFormat = "plain",
) -> str:
    """Return a formatted list of all recipes, with their descriptions.

    `description_length` is the most characters of each description shown, as one line of plain
    text (0 leaves them out), or "full" for the whole description in `description_format`.
    """
    recipes = await client.get_recipes()
    if not recipes:
        return "No recipes found."
    items = (
        (
            f"[{r['id']}] {r.get('name', '?')}",
            list_description(r.get("description"), description_length, description_format),
        )
        for r in recipes
    )
    return "\n".join(["Recipes:", *list_lines(items, description_length == "full")])


async def recipe_list_data(
    client: GrocyClient,
    description_length: DescriptionLength | None = None,
    description_format: DescriptionFormat | None = None,
) -> list[dict]:
    """Return the recipes as Grocy stores them, each description as `recipe_list` shows it.

    Without a length or a format, the descriptions are Grocy's HTML.
    """
    recipes = await client.get_recipes()
    return [with_description(r, description_format, description_length) for r in recipes]


async def recipe_details(
    client: GrocyClient, recipe: str, description_format: DescriptionFormat = "plain"
) -> str:
    """Return detailed information about a recipe including ingredients.

    The description comes last, unindented and in `description_format`, so that it can be
    copied into an update as it is.
    """
    recipe_id = await resolve_recipe(client, recipe)
    r = await client.get_recipe(recipe_id)
    description = description_from_grocy(r.get("description"), description_format)

    positions = await client.get_objects("recipes_pos")
    recipe_positions = [p for p in positions if p.get("recipe_id") == recipe_id]
    products = {p["id"]: p for p in await client.get_objects("products")}
    units = {u["id"]: u.get("name", "") for u in await client.get_objects("quantity_units")}

    lines = [f"Recipe: {r.get('name', f'Recipe {recipe_id}')}"]
    if r.get("base_servings"):
        lines.append(f"  Servings: {format_amount(r['base_servings'])}")

    if recipe_positions:
        lines.append("  Ingredients:")
        for pos in recipe_positions:
            product = products.get(pos.get("product_id")) or {}
            name = product.get("name", f"Product {pos.get('product_id')}")
            # Grocy stores ingredient amounts in the product's stock unit; the ingredient's own
            # unit only applies when the recipe just checks that some stock exists.
            own_unit = pos.get("only_check_single_unit_in_stock")
            unit = units.get(pos.get("qu_id") if own_unit else product.get("qu_id_stock"), "")
            amount = (
                pos.get("variable_amount")
                or f"{format_amount(pos.get('amount') or 0)} {unit}".rstrip()
            )
            note = f" ({pos['note']})" if pos.get("note") else ""
            lines.append(f"    - {name}: {amount}{note} [position {pos.get('id', '?')}]")
    else:
        lines.append("  Ingredients: none listed")

    if description:
        lines += ["  Description:", description]
    return "\n".join(lines)


def _without_servings(recipe: dict, positions: list[dict]) -> list[dict]:
    """The ingredients of `recipe`, without the amounts that its servings make meaningless."""
    if no_servings(recipe):
        for position in positions:
            position["recipe_amount"] = None
    return positions


async def _resolved_positions(client: GrocyClient, recipe_id: int, recipe: dict) -> list[dict]:
    """The ingredients of `recipe` as Grocy calculates them.

    Includes nested recipes, the selected number of servings, unit conversion, parent products
    and the per-ingredient stock settings, none of which the raw `recipes_pos` rows reflect.
    """
    rows = await client.get_objects("recipes_pos_resolved", f"recipe_id={recipe_id}")
    positions = [row for row in rows if row.get("recipe_id") == recipe_id]
    if positions:
        # the view does not say which ingredients are set not to be checked for stock
        unchecked = {
            row["id"]
            for row in await client.get_objects("recipes_pos", "not_check_stock_fulfillment=1")
            if row.get("id") is not None
        }
        for position in positions:
            position["stock_unchecked"] = position.get("recipe_pos_id") in unchecked
    return _without_servings(recipe, positions)


def _name(position: dict) -> str:
    return str(position.get("product_name") or f"Product {position.get('product_id')}")


def _unchecked(position: dict) -> bool:
    """Whether the ingredient is set in Grocy not to be checked for stock.

    Grocy reports such an ingredient as fulfilled whatever is in stock, and its consume still
    deducts what is there.
    """
    return bool(position.get("stock_unchecked"))


def _no_amount(position: dict) -> bool:
    """Whether Grocy has no usable amount for an ingredient that its consume deducts."""
    return amount_unknown(position) and not position.get("only_check_single_unit_in_stock")


def _shortfalls(positions: list[dict]) -> list[str]:
    """`Name (short N)`, or `Name (not in stock)`, for each ingredient Grocy finds short.

    Grocy's own verdict per ingredient decides, as it does for its consume and its shopping list.
    An ingredient that only needs one unit in stock is never deducted, so it has no amount; a
    shortfall that rounds to nothing is float noise in Grocy's exact comparison, not a shortfall.
    One whose amount is unknown is short whatever Grocy says, which can be either.
    """
    short = []
    for position in positions:
        if _no_amount(position):
            short.append(f"{_name(position)} (amount unknown: {NO_SERVINGS})")
        elif int(position.get("need_fulfilled") or 0):
            continue
        elif position.get("only_check_single_unit_in_stock"):
            short.append(f"{_name(position)} (not in stock)")
        elif (missing := tidy_amount(position.get("missing_amount"))) is None:
            # Grocy says short without a usable amount: short all the same
            short.append(f"{_name(position)} (short)")
        elif missing:
            short.append(f"{_name(position)} (short {format_amount(missing)})")
    return short


def _on_shopping_list(recipe: dict, positions: list[dict]) -> bool:
    """Whether the shopping lists cover each ingredient the recipe is short of.

    Grocy rounds to two decimals for its verdict, so it also counts an ingredient that only needs
    some in stock, or whose shortfall the rounding hides, as covered when no list holds it. A recipe
    set not to check against the shopping list is never covered; as in Grocy, the setting of a
    nested recipe does not count. Each ingredient is checked on its own, as Grocy does it.
    """
    return not int(recipe.get("not_check_shoppinglist") or 0) and all(
        not _no_amount(position)
        and int(position.get("need_fulfilled_with_shopping_list") or 0)
        and (tidy_amount(position.get("amount_on_shopping_list")) or 0) > 0
        for position in positions
        if _shortfalls([position])
    )


async def _fulfillment_of_all(client: GrocyClient) -> str:
    """All recipes, those that can be made first, then the others, fewest missing first.

    Reads the ingredients of all recipes at once rather than `/recipes/fulfillment`, which Grocy
    derives from the same rows: only the rows tell a real shortfall from float noise, so the list
    says of each recipe what `recipe_fulfillment` says of it alone.
    """
    recipes = await client.get_recipes()
    if not recipes:
        return "No recipes found."
    rows: dict[int, list[dict]] = {}
    # No condition on need_fulfilled: on this computed column, Grocy finds nothing for `=0`
    for row in await client.get_objects("recipes_pos_resolved", "recipe_type=normal"):
        rows.setdefault(row["recipe_id"], []).append(row)

    ready: list[str] = []
    short: list[tuple[int, str]] = []
    for recipe in recipes:
        label = f"  [{recipe['id']}] {recipe.get('name', '?')}"
        positions = _without_servings(recipe, rows.get(recipe["id"], []))
        if missing := len(_shortfalls(positions)):
            covered = _on_shopping_list(recipe, positions)
            note = ", covered by the shopping list" if covered else ""
            short.append((missing, f"{label} — {missing} product(s) missing{note}"))
        else:
            ready.append(label if positions else f"{label} — no ingredients to check")

    lines = ["Can be made:", *(ready or ["  none"])]
    if short:
        lines.append("Cannot be made:")
        lines.extend(line for _, line in sorted(short, key=lambda item: item[0]))
    return "\n".join(lines)


async def recipe_fulfillment_data(client: GrocyClient, recipe: str | None = None) -> dict | list:
    """Grocy's fulfillment record of a recipe, or those of all recipes with each `name` added."""
    if recipe is not None:
        return await client.get_recipe_fulfillment(await resolve_recipe(client, recipe))
    names = {r["id"]: r.get("name") for r in await client.get_recipes()}
    return [
        {**record, "name": names[record["recipe_id"]]}
        for record in await client.get_recipes_fulfillment()
        if record["recipe_id"] in names
    ]


async def recipe_fulfillment(client: GrocyClient, recipe: str | None = None) -> str:
    """Check if a recipe can be fulfilled with current stock, or list which recipes can be."""
    if recipe is None:
        return await _fulfillment_of_all(client)
    recipe_id = await resolve_recipe(client, recipe)
    record = await client.get_recipe(recipe_id)
    name = record.get("name", f"Recipe {recipe_id}")
    positions = await _resolved_positions(client, recipe_id, record)
    missing = _shortfalls(positions)
    if not missing:
        return f"Recipe '{name}' can be fulfilled: everything is in stock."
    lines = [f"Recipe '{name}' cannot be fulfilled: {len(missing)} product(s) missing."]
    lines.extend(f"  {item}" for item in missing)
    if _on_shopping_list(record, positions):
        lines.append("Everything missing is already on the shopping list.")
    return "\n".join(lines)


async def recipe_consume(client: GrocyClient, recipe: str, allow_partial: bool = False) -> str:
    """Consume stock for all ingredients of a recipe.

    Grocy's own consume deducts what is in stock of each ingredient and skips the rest without
    an error. So when Grocy finds an ingredient short, nothing is consumed and the shortfall is
    listed, unless `allow_partial` is set. Grocy checks each ingredient against the whole stock,
    so ingredients that draw on the same stock (one product in two rows, a parent product and
    its child) can each pass and still be short together. The check and the consume are two
    requests: stock that changes in between is consumed as Grocy does it.

    Grocy deducts the ingredients first and then books the product the recipe produces, and does
    not bring them back when that fails. A product it never books, inactive or without stock of
    its own, is refused before anything is deducted; after any other failure the error says that
    the ingredients are gone, so that nobody consumes the recipe a second time.
    """
    recipe_id = await resolve_recipe(client, recipe)
    record = await client.get_recipe(recipe_id)
    name = record.get("name") or f"Recipe {recipe_id}"
    positions = await _resolved_positions(client, recipe_id, record)
    if any(map(_no_amount, positions)):
        raise GrocyValidationError(
            f"Recipe '{name}' was not consumed and nothing was deducted: {NO_SERVINGS}. Set both "
            "there with entity_update on recipes."
        )
    short = _shortfalls(positions)
    if short and not allow_partial:
        raise GrocyValidationError(
            f"Recipe '{name}' was not consumed, as ingredients are short: {', '.join(short)}. "
            "Nothing was deducted. With allow_partial (--allow-partial in the CLI), Grocy "
            "deducts what is in stock and skips the rest."
        )

    produced = None
    if record.get("product_id") and record.get("type", "normal") == "normal":
        # read before the consume: a failed read afterwards would report a done consume as failed
        product = await client.get_object("products", int(record["product_id"]))
        if not is_truthy_value(product.get("active", 1)):
            raise GrocyValidationError(
                f"Recipe '{name}' was not consumed: it produces '{product.get('name')}', which is "
                "inactive, so Grocy could not book it. Nothing was deducted. Activate the product "
                "or remove it from the recipe first."
            )
        require_own_stock(product)
        servings = format_amount(float(record.get("desired_servings") or 1))
        produced = f"Grocy booked {servings} of '{product.get('name')}', which it produces."

    async with keyed_lock(_recipe_locks, recipe_id):
        booking = ("stock_log", f"recipe_id={recipe_id}")
        before = await newest_id(client, *booking)
        try:
            await client.consume_recipe(recipe_id)
        except (GrocyValidationError, GrocyServerError) as error:
            try:
                deducted = await newest_id(client, *booking) != before
            except GrocyError:
                raise type(error)(
                    f"{error} Whether Grocy deducted the ingredients of recipe '{name}' all the "
                    "same could not be checked; see stock_journal before trying again."
                ) from error
            if deducted:
                raise type(error)(
                    f"The ingredients of recipe '{name}' were deducted, but Grocy then failed: "
                    f"{error} Do not consume it again. If it produces a product, check in "
                    "stock_journal whether and how much of it was booked, and add the rest with "
                    "stock_add."
                ) from error
            if NO_AUTO_LIST in str(error):
                # Here the list comes before the end of the transaction, which is rolled back
                raise type(error)(
                    f"Recipe '{name}' was not consumed and nothing was deducted: Grocy could not "
                    "add products below their minimum stock to the shopping list, as the list "
                    "chosen for that in Grocy's stock settings does not exist. Choose another one "
                    "there."
                ) from error
            raise

    if short:
        lines = [f"Recipe '{name}' consumed with what was in stock; short: {', '.join(short)}."]
    else:
        lines = [f"Recipe '{name}' consumed."]
    unchecked = list(dict.fromkeys(_name(p) for p in positions if _unchecked(p)))
    if unchecked:
        lines.append(
            "Not checked for stock, as set in Grocy; deducted as far as the stock went: "
            + ", ".join(unchecked)
            + "."
        )
    if produced:
        lines.append(produced)
    return "\n".join(lines)


async def recipe_consume_preview(client: GrocyClient, recipe: str) -> str:
    """Preview what stock would be consumed for a recipe without actually consuming."""
    recipe_id = await resolve_recipe(client, recipe)
    positions = await _resolved_positions(client, recipe_id, await client.get_recipe(recipe_id))
    if not positions:
        return f"Recipe '{recipe}' has no ingredients — nothing to consume."
    if any(map(_no_amount, positions)):
        return f"Recipe '{recipe}' cannot be consumed: {NO_SERVINGS}."

    lines = [f"Preview — consuming recipe '{recipe}' would deduct:"]
    for pos in positions:
        name = pos.get("product_name", f"Product {pos.get('product_id')}")
        needed = pos.get("recipe_amount") or 0
        in_stock = pos.get("stock_amount") or 0
        if pos.get("only_check_single_unit_in_stock"):
            status = "nothing deducted, " + ("in stock" if in_stock else "NOT IN STOCK")
        elif _unchecked(pos):
            status = f"not checked, deducts what is there (have {format_amount(in_stock)})"
        elif int(pos.get("need_fulfilled") or 0) or not tidy_amount(pos.get("missing_amount")):
            status = "OK"
        else:
            status = f"SHORT (have {format_amount(in_stock)})"
        lines.append(f"  {name}: {format_amount(needed)} — {status}")

    if short := _shortfalls(positions):
        lines.append(
            f"Short: {', '.join(short)}. Consuming is refused unless allow_partial is set "
            "(--allow-partial in the CLI); with it, Grocy deducts what is in stock and skips "
            "the rest."
        )
    return "\n".join(lines)


async def recipe_add_to_shopping_list_preview_data(
    client: GrocyClient, recipe: str, list_id: int = 1
) -> dict:
    """Work out what a recipe needs beyond stock and the shopping lists; write nothing.

    The recipe's ingredients, nested recipes included, are added up per product at its desired
    servings and netted once against stock and against what all shopping lists hold, as
    `workflow_meal_plan_shopping_preview_data` does for planned meals: one product in two rows,
    or in the recipe and a nested one, is ordered once for both. Grocy's own "put missing
    products on shopping list" checks each row alone and puts new lines on list 1 only. A recipe
    set in Grocy not to check against the shopping list orders its whole shortfall, whatever the
    lists hold, as Grocy does, so each run adds it again; a warning says so. Ingredients set not
    to be checked for stock are left out, and one that only needs some in stock is ordered only
    when none is left.

    Returns:
        `actions` that `workflow_meal_plan_shopping_apply_data` writes, all or some, `products`
        with how each product's amount came about, the `servings` they are worked out at,
        `lists_counted`, false for a recipe set not to check against the shopping list,
        `not_counted` with the ingredients whose amounts Grocy cannot work out, and `warnings`.
    """
    recipe_id = await resolve_recipe(client, recipe)
    await require_shopping_list(client, list_id)
    recipes = {int(row["id"]): row for row in await client.get_objects("recipes")}
    products = {int(row["id"]): row for row in await client.get_objects("products")}
    row = recipes.get(recipe_id)
    if row is None:
        raise GrocyValidationError(f"There is no recipe with ID {recipe_id}.")
    servings = tidy_amount(row.get("desired_servings", 1)) or 0
    count_lists = not int(row.get("not_check_shoppinglist") or 0)
    result: dict = {
        "recipe_id": recipe_id,
        "recipe_name": str(row.get("name") or recipe),
        "servings": servings,
        "list_id": list_id,
        "lists_counted": count_lists,
        "actions": [],
        "products": [],
        "not_counted": [],
        "warnings": [],
    }
    if not count_lists:
        result["warnings"].append(
            f"'{result['recipe_name']}' is set in Grocy not to check against the shopping list: "
            "what the lists hold does not count, and each run adds the shortfall again."
        )
    needs: dict[int, Need] = {}
    meal = {"type": "recipe", "recipe_id": recipe_id, "recipe_servings": servings}
    household = Household(client, recipes, products)
    await household.add_needs(needs, [meal])
    household.report_not_counted(result)
    await shopping_actions(
        client,
        result,
        needs,
        {},
        products,
        list_id,
        count_lists=count_lists,
    )
    return result


def recipe_add_to_shopping_list_preview_text(preview: dict) -> str:
    """A recipe's shopping preview for people to read."""
    servings = preview["servings"]
    name = (
        f"'{preview['recipe_name']}' at {format_amount(servings)} "
        f"{'serving' if servings == 1 else 'servings'}"
    )
    if not preview["actions"]:
        if preview["not_counted"]:
            head = nothing_known(name)
        elif preview["products"]:
            cover = "stock and the lists cover" if preview["lists_counted"] else "stock covers"
            head = f"Nothing to put on a shopping list for {name}: {cover} it."
        else:
            head = f"Recipe {name} has no ingredients to buy."
        return "\n".join([head, *preview["warnings"]])
    units = {item["product_id"]: item["unit"] for item in preview["products"]}
    lines = [f"Would put on shopping list {preview['list_id']} for {name}:"]
    for action in preview["actions"]:
        unit = units.get(action["product_id"], "")
        lines.append(
            f"  {action['product_name']}: {format_amount(action['amount'])} {unit}".rstrip()
        )
    return "\n".join([*lines, *preview["warnings"]])


async def recipe_add_to_shopping_list(client: GrocyClient, recipe: str, list_id: int = 1) -> str:
    """Put what a recipe needs beyond stock and the lists on a shopping list, in one step.

    The same as `recipe_add_to_shopping_list_preview_data` followed by
    `workflow_meal_plan_shopping_apply_data` with all of its actions; see there.
    """
    preview = await recipe_add_to_shopping_list_preview_data(client, recipe, list_id)
    text = recipe_add_to_shopping_list_preview_text(preview)
    if not preview["actions"]:
        return text
    rerun = (
        RERUN
        if preview["lists_counted"]
        else "Check the list before running it again: the recipe does not count the lists, so "
        "a second run adds all of it again."
    )
    await workflow_meal_plan_shopping_apply_data(client, preview["actions"], rerun=rerun)
    return text.replace("Would put on shopping list", "Put on shopping list", 1)


async def recipe_create(
    client: GrocyClient,
    name: str,
    description: str = "",
    ingredients: list[dict] | None = None,
    description_format: DescriptionFormat = "html",
) -> str:
    """Create a new recipe with optional ingredients.

    Ingredients are dicts with 'product_id' and 'amount' keys; the description is given in
    `description_format`. An ingredient Grocy refuses does not keep the others out; the error
    names it and says that the recipe exists.
    """
    recipe_data: dict = {"name": name}
    if description:
        recipe_data["description"] = description_to_grocy(description, description_format)

    recipe_id = await client.create_object("recipes", recipe_data)

    positions = [
        (f"product {ingredient.get('product_id', '?')}", {"recipe_id": recipe_id, **ingredient})
        for ingredient in ingredients or []
    ]
    return await _add_ingredients(client, name, recipe_id, positions)


async def _add_ingredients(
    client: GrocyClient, name: str, recipe_id: int, positions: list[tuple[str, dict]]
) -> str:
    """Add the ingredients of a recipe just created.

    Raises:
        GrocyValidationError: An ingredient is missing. The message says that the recipe exists
            and which ingredients Grocy refused, which it may have added and which were not tried.
    """
    added = 0
    refused: list[str] = []
    unsure = ""
    not_tried: list[str] = []
    for index, (label, position) in enumerate(positions):
        try:
            await client.create_object("recipes_pos", position)
            added += 1
        except (GrocyAuthError, GrocyServerError) as exc:
            # The next ones would fail too, each perhaps after a timeout
            if isinstance(exc, GrocyServerError):
                unsure = f"{label} ({exc})"
            else:
                refused.append(f"{label} ({exc})")
            not_tried = [later for later, _ in positions[index + 1 :]]
            break
        except GrocyError as exc:
            refused.append(f"{label} ({exc})")

    result = f"Recipe '{name}' created (ID {recipe_id}) with {added} ingredient(s)."
    if not refused and not unsure:
        return result
    lines = [result]
    if refused:
        lines.append(f"Failed ingredients: {', '.join(refused)}.")
    if unsure:
        lines.append(f"Not confirmed: {unsure}. See recipe_details for whether it was added.")
    if not_tried:
        lines.append(f"Not tried: {', '.join(not_tried)}.")
    lines.append(
        "Add what is missing with recipe_add_ingredient; creating the recipe again would make a "
        "second one."
    )
    raise GrocyValidationError("\n".join(lines))


async def recipe_create_by_name(
    client: GrocyClient,
    name: str,
    description: str = "",
    ingredients: list[dict] | None = None,
    description_format: DescriptionFormat = "html",
) -> str:
    """Create a recipe with ingredients specified by product name.

    Each ingredient dict should have 'product' (an exact name or ID) and 'amount'. Every
    product is resolved before anything is created: when one does not resolve, no recipe is
    created. The description is given in `description_format`.
    """
    resolved: list[tuple[str, int, object]] = []
    unresolved: list[str] = []
    for ingredient in ingredients or []:
        product = ingredient.get("product", "")
        if isinstance(product, bool):
            unresolved.append(f"{str(product).lower()} (not a name or ID)")
            continue
        product_name = str(id_as_text(product))
        try:
            product_id = await resolve_product(client, product_name)
        except GrocyResolveError as exc:
            unresolved.append(f"{product_name} ({exc})")
            continue
        resolved.append((product_name, product_id, ingredient.get("amount", 1)))
    if unresolved:
        raise GrocyResolveError(
            f"No recipe was created: {len(unresolved)} ingredient(s) not found: "
            + "; ".join(unresolved)
        )

    recipe_data: dict = {"name": name}
    if description:
        recipe_data["description"] = description_to_grocy(description, description_format)

    recipe_id = await client.create_object("recipes", recipe_data)

    positions = [
        (label, {"recipe_id": recipe_id, "product_id": product_id, "amount": amount})
        for label, product_id, amount in resolved
    ]
    return await _add_ingredients(client, name, recipe_id, positions)


async def recipe_copy(client: GrocyClient, recipe: str, name: str | None = None) -> str:
    """Copy a recipe into a new one, optionally under a new name.

    Grocy copies the recipe, its ingredients and its nested recipes, and names the copy
    "Copy of <name>" in its own language. It leaves out an ingredient's `round_up`, which is set
    on the copy here, and userfields and meal plan entries, which are not.

    Raises:
        GrocyValidationError: The name is blank, or the copy exists but could not be renamed or
            completed; the message then gives its ID.
        GrocyError: Grocy's copy failed. It has no transaction, so the message says when a new
            recipe is there all the same, or that this could not be checked.
    """
    if name is not None:
        name = unicodedata.normalize("NFC", " ".join(name.split()))
        if not name:
            raise GrocyValidationError("name must not be blank.")
    recipe_id = await resolve_recipe(client, recipe)
    rounded = [
        position
        for position in await client.get_objects("recipes_pos", f"recipe_id={recipe_id}")
        if is_truthy_value(position.get("round_up"))
    ]
    copy_id = await _copy_recipe(client, recipe_id)

    problems: list[str] = []
    failed: GrocyError | None = None
    if name is not None:
        try:
            await client.update_object("recipes", copy_id, {"name": name})
        except GrocyError as error:
            failed = error
    # Grocy may change a name on saving (it drops what looks like an HTML tag)
    try:
        saved = (await client.get_recipe(copy_id)).get("name")
    except GrocyError:
        saved = None
    if failed is not None and saved != name:
        problems.append(
            f"Renaming it to '{name}' failed or could not be confirmed: {failed} "
            "Rename it with recipe_update."
        )
    if rounded:
        try:
            await _round_up(client, copy_id, rounded)
        except GrocyError as error:
            problems.append(
                "The original has ingredients that are rounded up, which Grocy does not copy, "
                f"and not all of them could be set so on the copy: {error} Set `round_up` with "
                "entity_update on recipes_pos where entity_list shows it on the original only."
            )

    title = f"'{saved}' (ID {copy_id})" if saved is not None else f"ID {copy_id}"
    if problems:
        raise GrocyValidationError(
            "\n".join(
                [f"Recipe {recipe_id} was copied to recipe {title}. Do not copy it again."]
                + problems
            )
        )
    return (
        f"Copied recipe {recipe_id} to {title}. Userfields and meal plan entries are not "
        "copied, and the desired servings are the base servings."
    )


async def _copy_recipe(client: GrocyClient, recipe_id: int) -> int:
    """Have Grocy copy a recipe, and after an error say whether a new recipe is there.

    Grocy inserts the recipe, its ingredients and its nested recipes one after another, so a
    failure can leave a copy without the later ones. The lock keeps an overlapping copy from
    being taken for this one; it covers this server process only.
    """
    newest = ("recipes", "id>0")  # not the meal plan's recipes, which have negative IDs
    async with keyed_lock(_copy_locks, 0):
        before = await newest_id(client, *newest)
        try:
            return await client.copy_recipe(recipe_id)
        except (GrocyValidationError, GrocyServerError) as error:
            try:
                after = await newest_id(client, *newest)
            except GrocyError:
                raise type(error)(
                    f"{error} Whether Grocy created a copy all the same could not be checked; "
                    "see recipe_list before copying again."
                ) from error
            if after != before:
                raise type(error)(
                    f"{error} The newest recipe is now ID {after}: probably the copy, but another "
                    "client may have created it. A copy left this way can lack ingredients, nested "
                    "recipes, the ingredients' `round_up` and the new name. Compare it with the "
                    "original (entity_list on recipes and recipes_pos) before copying again or "
                    "deleting it."
                ) from error
            if isinstance(error, GrocyServerError):
                raise GrocyServerError(
                    f"{error} No new recipe is there yet; see recipe_list before copying again."
                ) from error
            raise


async def _round_up(client: GrocyClient, copy_id: int, originals: list[dict]) -> None:
    """Set `round_up` on the copy's ingredients that stand for these of the original."""
    copies = await client.get_objects("recipes_pos", f"recipe_id={copy_id}")
    for original in originals:
        match = next(
            (c for c in copies if all(c.get(f) == original.get(f) for f in _COPIED_FIELDS)), None
        )
        if match is None:
            raise GrocyValidationError(
                f"The copy has no ingredient like position {original.get('id')}."
            )
        copies.remove(match)
        await client.update_object("recipes_pos", match["id"], {"round_up": 1})


async def recipe_update(
    client: GrocyClient,
    recipe: str,
    name: str | None = None,
    description: str | None = None,
    description_format: DescriptionFormat = "html",
) -> str:
    """Update a recipe's name or description, the description given in `description_format`."""
    recipe_id = await resolve_recipe(client, recipe)
    data: dict = {}
    if name is not None:
        data["name"] = name
    if description is not None:
        data["description"] = description_to_grocy(description, description_format)

    if not data:
        return "No fields to update."

    await client.update_object("recipes", recipe_id, data)
    return f"Recipe '{recipe}' updated."


async def recipe_add_ingredient(
    client: GrocyClient,
    recipe: str,
    product: str,
    amount: float = 1.0,
) -> str:
    """Add an ingredient to an existing recipe by product name."""
    recipe_id = await resolve_recipe(client, recipe)
    product_id = await resolve_product(client, product)
    pos_data = {"recipe_id": recipe_id, "product_id": product_id, "amount": amount}
    pos_id = await client.create_object("recipes_pos", pos_data)
    return f"Added '{product}' (amount {amount}) to recipe '{recipe}' (position ID {pos_id})."


async def recipe_remove_ingredient(client: GrocyClient, position_id: int) -> str:
    """Remove an ingredient from a recipe by position ID."""
    await client.delete_object("recipes_pos", position_id)
    return f"Recipe ingredient (position {position_id}) removed."
