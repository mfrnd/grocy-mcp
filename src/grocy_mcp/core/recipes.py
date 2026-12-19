"""Core recipe management functions for Grocy."""

from __future__ import annotations

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.resolve import resolve_product, resolve_recipe
from grocy_mcp.core.utils import format_amount, plain_text
from grocy_mcp.exceptions import GrocyError

_LIST_DESCRIPTION_LENGTH = 100


async def recipes_list(client: GrocyClient) -> str:
    """Return a formatted list of all recipes, with the start of each description."""
    recipes = await client.get_recipes()
    if not recipes:
        return "No recipes found."
    lines = ["Recipes:"]
    for r in recipes:
        desc = plain_text(r.get("description"), _LIST_DESCRIPTION_LENGTH)
        desc_str = f" — {desc}" if desc else ""
        lines.append(f"  [{r['id']}] {r.get('name', '?')}{desc_str}")
    return "\n".join(lines)


async def recipe_details(client: GrocyClient, recipe: str) -> str:
    """Return detailed information about a recipe including ingredients."""
    recipe_id = await resolve_recipe(client, recipe)
    r = await client.get_recipe(recipe_id)
    description = plain_text(r.get("description"))

    positions = await client.get_objects("recipes_pos")
    recipe_positions = [p for p in positions if p.get("recipe_id") == recipe_id]
    products = {p["id"]: p for p in await client.get_objects("products")}
    units = {u["id"]: u.get("name", "") for u in await client.get_objects("quantity_units")}

    lines = [f"Recipe: {r.get('name', f'Recipe {recipe_id}')}"]
    if r.get("base_servings"):
        lines.append(f"  Servings: {format_amount(r['base_servings'])}")
    if description:
        lines.append("  Description: " + description.replace("\n", "\n    "))

    if recipe_positions:
        lines.append("  Ingredients:")
        for pos in recipe_positions:
            product = products.get(pos.get("product_id")) or {}
            name = product.get("name", f"Product {pos.get('product_id')}")
            # Grocy stores ingredient amounts in the product's stock unit; the ingredient's own
            # unit only applies when the recipe just checks that some stock exists.
            own_unit = pos.get("only_check_single_unit_in_stock")
            unit = units.get(pos.get("qu_id") if own_unit else product.get("qu_id_stock"), "")
            amount = pos.get("variable_amount") or f"{pos.get('amount', '?')} {unit}".rstrip()
            note = f" ({pos['note']})" if pos.get("note") else ""
            lines.append(f"    - {name}: {amount}{note} [position {pos.get('id', '?')}]")
    else:
        lines.append("  Ingredients: none listed")

    return "\n".join(lines)


async def _resolved_positions(client: GrocyClient, recipe_id: int) -> list[dict]:
    """A recipe's ingredients as Grocy calculates them.

    Includes nested recipes, the selected number of servings, unit conversion, parent products
    and the per-ingredient stock settings, none of which the raw `recipes_pos` rows reflect.
    """
    rows = await client.get_objects("recipes_pos_resolved", f"recipe_id={recipe_id}")
    return [row for row in rows if row.get("recipe_id") == recipe_id]


def _shortfalls(positions: list[dict]) -> list[str]:
    """`Name (short N)` for each ingredient whose need stock does not cover."""
    return [
        f"{p.get('product_name', p.get('product_id'))} (short {format_amount(p['missing_amount'])})"
        for p in positions
        if not int(p.get("need_fulfilled") or 0)
    ]


async def recipe_fulfillment(client: GrocyClient, recipe: str) -> str:
    """Check if a recipe can be fulfilled with current stock."""
    recipe_id = await resolve_recipe(client, recipe)
    name = (await client.get_recipe(recipe_id)).get("name", f"Recipe {recipe_id}")
    fulfillment = await client.get_recipe_fulfillment(recipe_id)

    # `need_fulfilled` means "the need is fulfilled": 1 when everything is in stock
    if int(fulfillment.get("need_fulfilled") or 0):
        return f"Recipe '{name}' can be fulfilled: everything is in stock."

    missing = _shortfalls(await _resolved_positions(client, recipe_id))
    count = fulfillment.get("missing_products_count", len(missing))
    lines = [f"Recipe '{name}' cannot be fulfilled: {count} product(s) missing."]
    lines.extend(f"  {item}" for item in missing)
    if int(fulfillment.get("need_fulfilled_with_shopping_list") or 0):
        lines.append("Everything missing is already on the shopping list.")
    return "\n".join(lines)


async def recipe_consume(client: GrocyClient, recipe: str) -> str:
    """Consume stock for all ingredients of a recipe."""
    recipe_id = await resolve_recipe(client, recipe)
    await client.consume_recipe(recipe_id)
    return f"Recipe '{recipe}' consumed — stock updated."


async def recipe_consume_preview(client: GrocyClient, recipe: str) -> str:
    """Preview what stock would be consumed for a recipe without actually consuming."""
    recipe_id = await resolve_recipe(client, recipe)
    positions = await _resolved_positions(client, recipe_id)
    if not positions:
        return f"Recipe '{recipe}' has no ingredients — nothing to consume."

    lines = [f"Preview — consuming recipe '{recipe}' would deduct:"]
    for pos in positions:
        name = pos.get("product_name", f"Product {pos.get('product_id')}")
        needed = pos.get("recipe_amount") or 0
        in_stock = pos.get("stock_amount") or 0
        if pos.get("only_check_single_unit_in_stock"):
            status = "nothing deducted, " + ("in stock" if in_stock else "NOT IN STOCK")
        elif int(pos.get("need_fulfilled") or 0):
            status = "OK"
        else:
            status = f"SHORT (have {format_amount(in_stock)})"
        lines.append(f"  {name}: {format_amount(needed)} — {status}")

    return "\n".join(lines)


async def recipe_add_to_shopping(client: GrocyClient, recipe: str) -> str:
    """Add missing recipe ingredients to the shopping list."""
    recipe_id = await resolve_recipe(client, recipe)
    await client.add_recipe_to_shopping_list(recipe_id)
    return f"Missing ingredients for recipe '{recipe}' added to shopping list."


async def recipe_create(
    client: GrocyClient,
    name: str,
    description: str = "",
    ingredients: list[dict] | None = None,
) -> str:
    """Create a new recipe with optional ingredients.

    Ingredients are dicts with 'product_id' and 'amount' keys.
    """
    recipe_data: dict = {"name": name}
    if description:
        recipe_data["description"] = description

    recipe_id = await client.create_object("recipes", recipe_data)

    ingredient_count = 0
    if ingredients:
        for ingredient in ingredients:
            pos_data = {"recipe_id": recipe_id, **ingredient}
            await client.create_object("recipes_pos", pos_data)
            ingredient_count += 1

    return f"Recipe '{name}' created (ID {recipe_id}) with {ingredient_count} ingredient(s)."


async def recipe_create_by_name(
    client: GrocyClient,
    name: str,
    description: str = "",
    ingredients: list[dict] | None = None,
) -> str:
    """Create a recipe with ingredients specified by product name.

    Each ingredient dict should have 'product' (name) and 'amount'.
    Product names are resolved to IDs automatically.
    """
    recipe_data: dict = {"name": name}
    if description:
        recipe_data["description"] = description

    recipe_id = await client.create_object("recipes", recipe_data)

    ingredient_count = 0
    failed: list[str] = []
    if ingredients:
        for ingredient in ingredients:
            product_name = ingredient.get("product", "")
            amount = ingredient.get("amount", 1)
            try:
                product_id = await resolve_product(client, product_name)
                pos_data = {"recipe_id": recipe_id, "product_id": product_id, "amount": amount}
                await client.create_object("recipes_pos", pos_data)
                ingredient_count += 1
            except GrocyError as exc:
                failed.append(f"{product_name} ({exc})")

    result = f"Recipe '{name}' created (ID {recipe_id}) with {ingredient_count} ingredient(s)."
    if failed:
        result += f"\nFailed ingredients: {', '.join(failed)}"
    return result


async def recipe_update(
    client: GrocyClient,
    recipe: str,
    name: str | None = None,
    description: str | None = None,
) -> str:
    """Update a recipe's name or description."""
    recipe_id = await resolve_recipe(client, recipe)
    data: dict = {}
    if name is not None:
        data["name"] = name
    if description is not None:
        data["description"] = description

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
