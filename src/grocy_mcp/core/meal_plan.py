"""Core meal plan management functions for Grocy."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import date, timedelta

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.resolve import resolve_recipe
from grocy_mcp.core.utils import format_amount, require_dates, tidy_amount
from grocy_mcp.core.workflows import _parse_model_list, _stopped_at
from grocy_mcp.exceptions import GrocyError, GrocyValidationError
from grocy_mcp.workflow_models import MealPlanShoppingAction


def _meal_plan_section_id(entry: dict) -> int | None:
    for field in ("meal_plan_section_id", "section_id"):
        value = entry.get(field)
        if value is not None:
            return int(value)
    return None


async def with_meal_names(client: GrocyClient, entries: list[dict]) -> list[dict]:
    """Meal plan entries with the `recipe_name` or `product_name` of what is planned, or None."""
    recipes = {
        recipe["id"]: recipe.get("name", f"Recipe {recipe['id']}")
        for recipe in await client.get_objects("recipes")
    }
    products = {}
    if any(entry.get("product_id") for entry in entries):
        products = {
            product["id"]: product.get("name", f"Product {product['id']}")
            for product in await client.get_objects("products")
        }
    return [
        {
            **entry,
            "recipe_name": recipes.get(entry.get("recipe_id")),
            "product_name": products.get(entry.get("product_id")),
        }
        for entry in entries
    ]


async def meal_plan_list(client: GrocyClient) -> str:
    """Return a formatted list of meal plan entries."""
    entries = await client.get_objects("meal_plan")
    if not entries:
        return "No meal plan entries found."

    entries = await with_meal_names(client, entries)
    sections = await client.get_objects("meal_plan_sections")
    section_map = {
        section["id"]: section.get("name", f"Section {section['id']}") for section in sections
    }

    entries.sort(key=lambda entry: entry.get("day", ""))

    lines = ["Meal plan:"]
    for entry in entries:
        day = entry.get("day", "?")
        meal_name = entry["recipe_name"] or entry["product_name"]
        meal_type = entry.get("type", "")
        note = entry.get("note", "")
        section_name = section_map.get(_meal_plan_section_id(entry))

        parts = [f"  [{entry['id']}] {day}"]
        if meal_type:
            parts.append(f"({meal_type})")
        if meal_name:
            parts.append(f"— {meal_name}")
        if section_name:
            parts.append(f"[{section_name}]")
        if note:
            parts.append(f"— {note}")

        lines.append(" ".join(parts))

    return "\n".join(lines)


async def meal_plan_add(
    client: GrocyClient,
    day: str,
    recipe: str | None = None,
    note: str = "",
    type: str = "",
    servings: float | None = None,
) -> str:
    """Add an entry to the meal plan.

    A recipe is planned at `servings`, or at its base servings as Grocy's own form does;
    Grocy stores 1 serving when none is given. A note has no servings.
    """
    require_dates(day=day)
    if servings is not None and recipe is None:
        raise GrocyValidationError("servings needs a recipe: a note has no servings.")
    if servings is not None and servings <= 0:
        raise GrocyValidationError("servings must be more than 0.")
    data: dict = {"day": day}

    if recipe is not None:
        recipe_id = await resolve_recipe(client, recipe)
        data["recipe_id"] = recipe_id
        data["type"] = type or "recipe"
        if servings is None:
            servings = float((await client.get_recipe(recipe_id)).get("base_servings") or 1)
        data["recipe_servings"] = servings
    else:
        data["type"] = type or "note"

    if note:
        data["note"] = note

    entry_id = await client.create_object("meal_plan", data)
    label = (
        f"recipe '{recipe}' ({format_amount(servings or 1)} servings)"
        if recipe
        else f"note '{note}'"
    )
    return f"Meal plan entry added for {day}: {label} (ID {entry_id})."


async def meal_plan_remove(client: GrocyClient, entry_id: int) -> str:
    """Remove a meal plan entry."""
    await client.delete_object("meal_plan", entry_id)
    return f"Meal plan entry {entry_id} removed."


NO_SERVINGS = (
    "the recipe has no base_servings or desired_servings above 0, or a nested one no "
    "base_servings above 0"
)


def no_servings(recipe: dict) -> bool:
    """Whether a recipe's own servings leave Grocy's amounts for its ingredients meaningless.

    Grocy multiplies by the desired servings and divides by the base servings. The web form takes
    no 0 for either, the API does. Of a nested recipe only the base servings count, and they show
    in the rows: see `amount_unknown`.
    """
    return any(
        (tidy_amount(recipe.get(field, 1)) or 0) <= 0
        for field in ("base_servings", "desired_servings")
    )


def amount_unknown(row: dict) -> bool:
    """Whether a resolved ingredient has no usable amount: none, or one below 0."""
    amount = tidy_amount(row.get("recipe_amount"))
    return amount is None or amount < 0


@dataclass
class Need:
    """What meals or a recipe need of one product, in its stock unit."""

    name: str
    amount: float = 0.0
    # an ingredient that only needs some in stock: Grocy never deducts it, but orders this much
    # when none is left
    some: float = 0.0


def _meals(entries: list[dict], first: str, last: str | None) -> list[dict]:
    """The recipe and product entries planned from `first` to `last` that are not done yet.

    Grocy marks a meal done when it is cooked or eaten; its stock is gone already.
    """
    return [
        entry
        for entry in entries
        if entry.get("type") in ("recipe", "product")
        and not int(entry.get("done") or 0)
        and first <= str(entry.get("day") or "")[:10] <= (last or "9999-12-31")
    ]


class Household:
    """What Grocy holds that the needs are worked out from, each read once."""

    def __init__(self, client: GrocyClient, recipes: dict[int, dict], products: dict[int, dict]):
        self.client = client
        self.recipes = recipes
        self.products = products
        self._rows: dict[int, list[dict]] = {}
        self._unchecked: set[int] | None = None
        self._factors: dict[int, dict[tuple[int, int], float]] = {}
        # by recipe, the products whose amounts Grocy cannot work out
        self._not_counted: dict[int, set[str]] = {}

    async def rows(self, recipe_id: int) -> list[dict]:
        """The recipe's resolved ingredients, nested recipes included, at its desired servings.

        The real recipe is read, not the hidden one Grocy keeps per planned meal: Grocy scales
        a recipe nested in a hidden one by the servings along the way without the middle
        recipe's base servings, and orders far too much of it.
        """
        if recipe_id not in self._rows:
            rows = await self.client.get_objects("recipes_pos_resolved", f"recipe_id={recipe_id}")
            self._rows[recipe_id] = [row for row in rows if row.get("recipe_id") == recipe_id]
        return self._rows[recipe_id]

    async def unchecked(self) -> set[int]:
        """The ingredients set in Grocy not to be checked for stock; the view does not say."""
        if self._unchecked is None:
            rows = await self.client.get_objects("recipes_pos", "not_check_stock_fulfillment=1")
            self._unchecked = {int(row["id"]) for row in rows}
        return self._unchecked

    async def in_stock_unit(self, row: dict) -> float:
        """A single-unit ingredient's amount, which Grocy keeps in its own unit, in stock units.

        Grocy converts it the same way when it orders it, and takes it as it is without a
        conversion.
        """
        product_id = int(row["product_id"])
        stock_unit = int((self.products.get(product_id) or {}).get("qu_id_stock") or 0)
        unit = int(row.get("qu_id") or stock_unit)
        amount = tidy_amount(row.get("recipe_amount")) or 0.0
        if unit == stock_unit:
            return amount
        if product_id not in self._factors:
            conversions = await self.client.get_objects(
                "quantity_unit_conversions_resolved", f"product_id={product_id}"
            )
            self._factors[product_id] = {
                (int(c["from_qu_id"]), int(c["to_qu_id"])): float(c.get("factor") or 1)
                for c in conversions
                if c.get("product_id") in (None, product_id)
            }
        return amount * self._factors[product_id].get((unit, stock_unit), 1.0)

    async def add_needs(self, needs: dict[int, Need], meals: list[dict]) -> None:
        """Add what `meals` need, at each meal's servings, to `needs`."""
        for meal in meals:
            if meal.get("type") == "product":
                product_id = int(meal.get("product_id") or 0)
                if product_id:
                    need = needs.setdefault(product_id, Need(self._product_name(product_id)))
                    need.amount += tidy_amount(meal.get("product_amount")) or 0.0
                continue
            recipe_id = int(meal.get("recipe_id") or 0)
            recipe = self.recipes.get(recipe_id)
            if recipe is None:
                continue
            # the rows are worked out at the recipe's desired servings
            servings = float(meal.get("recipe_servings") or 1)
            factor = servings / float(recipe.get("desired_servings") or 1)
            unchecked = await self.unchecked()
            for row in await self.rows(recipe_id):
                if int(row.get("recipe_pos_id") or 0) in unchecked:
                    continue
                product_id = int(row["product_id"])
                name = str(row.get("product_name") or self._product_name(product_id))
                if amount_unknown(row) or no_servings(recipe):
                    self._not_counted.setdefault(recipe_id, set()).add(name)
                    continue
                need = needs.setdefault(product_id, Need(name))
                if row.get("only_check_single_unit_in_stock"):
                    need.some = max(need.some, await self.in_stock_unit(row) * factor)
                else:
                    need.amount += (tidy_amount(row.get("recipe_amount")) or 0.0) * factor

    def report_not_counted(self, result: dict) -> None:
        """Say in `result` which ingredients `add_needs` left out, as they have no amount."""
        for recipe_id, names in self._not_counted.items():
            recipe_name = str(self.recipes[recipe_id].get("name") or f"Recipe {recipe_id}")
            products = sorted(names)
            result["not_counted"].append(
                {"recipe_id": recipe_id, "recipe_name": recipe_name, "products": products}
            )
            result["warnings"].append(
                f"Not counted for '{recipe_name}', as the amounts are unknown: "
                f"{', '.join(products)}. The reason: {NO_SERVINGS}. Set both there with "
                "entity_update on recipes and work it out again."
            )

    def _product_name(self, product_id: int) -> str:
        return str((self.products.get(product_id) or {}).get("name") or f"Product {product_id}")


@dataclass
class Share:
    """What one product's needs in the window get from the stock."""

    # the stock they can count on, a parent product's with what its child products leave
    available: float = 0.0
    # what they need beyond it
    short: float = 0.0
    # what the meals before the window need of the product beyond the stock they get
    earlier_short: float = 0.0
    # the stock left once every need has its share
    left: float = 0.0
    # the children in another unit, with no unit conversion, whose stock a parent counts on
    unconverted: list[int] = dataclasses.field(default_factory=list)


class StockPool:
    """The stock, shared out once among the needs of a parent product and its child products.

    Grocy counts the stock of a parent's active child products in the parent's, in the parent's
    unit through a unit conversion that applies to the child, and as it is without one. Only a
    product without a parent of its own is a parent in this; a grandchild's stock counts for its
    own parent only, as in Grocy. A child's need draws on its own stock; a parent's draws on its
    own first, then on what its children leave. Which stock Grocy books when a meal is cooked
    goes by best-before date, so this is a share that fits the needs, not a forecast of it.
    """

    def __init__(
        self,
        own: dict[int, float],
        children: dict[int, list[tuple[int, float]]],
        unconverted: set[int],
    ):
        self.own = dict(own)
        self.children = children
        self.unconverted = unconverted

    def total(self, product_id: int) -> float:
        """The stock a need of `product_id` can draw on now, in its stock unit."""
        return self.own.get(product_id, 0.0) + sum(
            self.own.get(child, 0.0) * factor for child, factor in self.children.get(product_id, [])
        )

    def draw(
        self, product_id: int, amount: float, reserved: dict[int, float] | None = None
    ) -> float:
        """Take `amount` of `product_id` from the stock; return what the stock does not hold.

        A parent takes its children's stock beyond `reserved`, what later needs of each child
        want of it, before the rest.
        """
        take = min(amount, self.own.get(product_id, 0.0))
        self.own[product_id] = self.own.get(product_id, 0.0) - take
        rest = amount - take
        for keep in (reserved or {}, {}):
            for child, factor in self.children.get(product_id, []):
                if rest <= 1e-9:
                    break
                spare = self.own.get(child, 0.0) - keep.get(child, 0.0)
                take = min(rest, max(0.0, spare) * factor)
                if take > 0:
                    self.own[child] -= take / factor
                    rest -= take
        return rest if rest > 1e-9 else 0.0


def _draw_order(products: dict[int, dict], needs: dict[int, Need]) -> list[int]:
    """Child products first, so a parent's need takes only what they leave."""
    return sorted(
        needs, key=lambda pid: (not (products.get(pid) or {}).get("parent_product_id"), pid)
    )


async def stock_pool(
    client: GrocyClient, products: dict[int, dict], stock: list[dict]
) -> StockPool:
    """The stock of `client`'s Grocy as a pool to share out, read from Grocy's `/stock` rows."""
    own = {int(row["product_id"]): tidy_amount(row.get("amount")) or 0.0 for row in stock}
    children: dict[int, list[tuple[int, float]]] = {}
    unconverted: set[int] = set()
    for child_id in sorted(own):
        child = products.get(child_id) or {}
        parent_id = int(child.get("parent_product_id") or 0)
        parent = products.get(parent_id)
        if (
            parent is None
            or own[child_id] <= 0
            or str(child.get("active", 1)) == "0"
            or int(parent.get("parent_product_id") or 0)
        ):
            continue
        factor = 1.0
        child_unit = int(child.get("qu_id_stock") or 0)
        parent_unit = int(parent.get("qu_id_stock") or 0)
        if child_unit != parent_unit:
            conversions = await client.get_objects(
                "quantity_unit_conversions_resolved", f"product_id={child_id}"
            )
            found = next(
                (
                    float(c.get("factor") or 0)
                    for c in conversions
                    if c.get("product_id") in (None, child_id)
                    and int(c.get("from_qu_id") or 0) == child_unit
                    and int(c.get("to_qu_id") or 0) == parent_unit
                ),
                0.0,
            )
            if found > 0:
                factor = found
            else:
                unconverted.add(child_id)
        children.setdefault(parent_id, []).append((child_id, factor))
    return StockPool(own, children, unconverted)


def share_stock(
    pool: StockPool,
    products: dict[int, dict],
    needs: dict[int, Need],
    earlier_needs: dict[int, Need],
) -> dict[int, Share]:
    """Share the stock out to the meals before the window first, then to the window's needs.

    A parent needed before the window takes the stock its children's needs in the window want
    only when nothing else is left: the meals before come first, but may use any child.
    """
    shares = {product_id: Share() for product_id in needs}
    window = {product_id: need.amount + need.some for product_id, need in needs.items()}
    for product_id in _draw_order(products, earlier_needs):
        short = pool.draw(product_id, earlier_needs[product_id].amount, window)
        if product_id in shares:
            shares[product_id].earlier_short = short
    for product_id in _draw_order(products, needs):
        need = needs[product_id]
        if need.amount + need.some > pool.own.get(product_id, 0.0):
            shares[product_id].unconverted = [
                child
                for child, _ in pool.children.get(product_id, [])
                if child in pool.unconverted and pool.own.get(child, 0.0) > 0
            ]
        shares[product_id].available = pool.total(product_id)
        shares[product_id].short = pool.draw(product_id, needs[product_id].amount)
    for product_id, share in shares.items():
        share.left = pool.total(product_id)
    return shares


def _unit(units: dict[int, dict], product: dict, amount: float) -> str:
    unit = units.get(int(product.get("qu_id_stock") or 0)) or {}
    if amount != 1 and unit.get("name_plural"):
        return str(unit["name_plural"])
    return str(unit.get("name") or "")


def _day_before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


async def require_shopping_list(client: GrocyClient, list_id: int) -> None:
    """Refuse a shopping list ID that Grocy does not have."""
    lists = {int(row["id"]) for row in await client.get_objects("shopping_lists")}
    if list_id not in lists:
        raise GrocyValidationError(f"There is no shopping list with ID {list_id}.")


async def shopping_actions(
    client: GrocyClient,
    result: dict,
    needs: dict[int, Need],
    earlier_needs: dict[int, Need],
    products: dict[int, dict],
    list_id: int,
    count_lists: bool = True,
) -> None:
    """Net `needs` once against stock and the shopping lists, into `result`'s actions.

    Stock and list lines that `earlier_needs` will use do not count. The stock is shared out
    once, also between a parent product and its child products (see `StockPool`); list lines
    count for their own product only. Each product gets an entry in `result["products"]` saying
    how its amount came about; one to buy gets an action that adds it to list `list_id`, or
    raises its open line there. Without `count_lists` what the lists hold is not netted, as for
    a recipe set in Grocy not to check against the shopping list.
    """
    rows = await client.get_stock()
    stock = {
        int(row["product_id"]): tidy_amount(row.get("amount_aggregated", row.get("amount"))) or 0.0
        for row in rows
    }
    pool = await stock_pool(client, products, rows)
    shares = share_stock(pool, products, needs, earlier_needs)
    shopping = await client.get_objects("shopping_list")
    on_lists: dict[int, float] = {}
    ticked: dict[int, float] = {}
    open_lines: dict[int, dict] = {}
    for line in shopping:
        if not line.get("product_id"):
            continue
        product_id = int(line["product_id"])
        # a ticked line is bought but not yet booked into stock: it still covers the need, as
        # Grocy counts it, but is not raised, so what is added stays to be bought
        line_amount = tidy_amount(line.get("amount")) or 0.0
        on_lists[product_id] = tidy_amount(on_lists.get(product_id, 0.0) + line_amount) or 0.0
        if int(line.get("done") or 0):
            ticked[product_id] = ticked.get(product_id, 0.0) + line_amount
        elif int(line.get("shopping_list_id") or 0) == list_id:
            open_lines.setdefault(product_id, line)

    for parent_id, child_id in sorted(
        (parent_id, child_id)
        for parent_id, share in shares.items()
        for child_id in share.unconverted
    ):
        child = products.get(child_id) or {}
        parent = products.get(parent_id) or {}
        result["warnings"].append(
            f"'{child.get('name')}' is in another unit than its parent '{parent.get('name')}' "
            "and no unit conversion applies to it: its stock counts for the parent as it is, as "
            "Grocy counts it. Check the amounts."
        )

    units = {int(row["id"]): row for row in await client.get_objects("quantity_units")}
    for product_id, need in sorted(needs.items(), key=lambda item: item[1].name):
        held = earlier_needs[product_id].amount if product_id in earlier_needs else 0.0
        in_stock = stock.get(product_id, 0.0)
        share = shares[product_id]

        def beyond(on_list: float, need: Need = need, share: Share = share) -> float:
            """What is to buy when the lists hold `on_list`; 0 or less is nothing."""
            # what the earlier meals need beyond stock is what the lines on a list are for first
            listed = max(0.0, on_list - share.earlier_short) if count_lists else 0.0
            amount = share.short - listed
            if need.some and round(share.left + max(0.0, listed - share.short), 6) <= 0:
                amount = max(amount, 0.0) + need.some
            return round(amount, 2)  # as Grocy rounds what it puts on a list

        amount = beyond(on_lists.get(product_id, 0.0))
        product = products.get(product_id) or {}
        unit = _unit(units, product, max(amount, 0.0))
        result["products"].append(
            {
                "product_id": product_id,
                "product_name": need.name,
                "needed": round(need.amount, 6),
                "needs_some": round(need.some, 6),
                "in_stock": in_stock,
                "held_back": round(held, 6),
                "available": round(share.available, 6),
                "on_lists": on_lists.get(product_id, 0.0),
                "to_buy": max(amount, 0.0),
                "unit": unit,
            }
        )
        # a ticked line is named only where it keeps something from being ordered
        if product_id in ticked and max(amount, 0.0) < beyond(
            on_lists.get(product_id, 0.0) - ticked[product_id]
        ):
            result["warnings"].append(
                f"{format_amount(ticked[product_id])} "
                f"{_unit(units, product, ticked[product_id])} of '{need.name}' on a list are ticked "
                "off and count as bought; if they are booked into stock already, clear them from "
                "the list and work it out again."
            )
        if amount <= 0:
            continue
        open_line = open_lines.get(product_id)
        if open_line is not None:
            previous = tidy_amount(open_line.get("amount")) or 0.0
            result["actions"].append(
                {
                    "action": "raise",
                    "product_id": product_id,
                    "product_name": need.name,
                    "list_id": list_id,
                    "amount": amount,
                    "shopping_item_id": int(open_line["id"]),
                    "previous_amount": previous,
                    # not rounded to 2 decimals: the line rises by the whole amount
                    "new_amount": tidy_amount(previous + amount),
                }
            )
        else:
            action = {
                "action": "add",
                "product_id": product_id,
                "product_name": need.name,
                "list_id": list_id,
                "amount": amount,
            }
            if product.get("qu_id_purchase"):
                action["qu_id"] = int(product["qu_id_purchase"])
            result["actions"].append(action)


async def workflow_meal_plan_shopping_preview_data(
    client: GrocyClient,
    start_date: str | None = None,
    end_date: str | None = None,
    list_id: int = 1,
) -> dict:
    """Work out what the planned meals need beyond stock and the lists; write nothing.

    The needs of every meal from `start_date` to `end_date` that is not done yet are added up
    per product, at each meal's servings, and netted once against stock and against what all
    shopping lists hold, so meals that share a product do not each count on the same stock and
    a second run adds nothing. Stock and list lines that the meals planned from today up to the
    day before the window will use do not count. Days before today are left out: a past meal
    not marked done was most likely eaten. Grocy's own "put missing products on shopping list"
    checks each ingredient against the whole stock instead (its issue "Cumulative missing
    amounts (from multiple recipes) on shopping list").

    Ingredients set not to be checked for stock are left out. One that only needs some in
    stock is never deducted by Grocy, so it is ordered, in its recipe amount as Grocy orders
    it, only when nothing is left once the amounts are used. The stock of a parent product and
    its child products is shared out once: a child's need draws on its own stock, the parent's
    on its own and what the children leave. A recipe's "do not check against the
    shopping list" setting does not apply: the lists are always netted once.

    Returns:
        `actions` to pass to `workflow_meal_plan_shopping_apply_data` as they are, `products`
        with how each product's amount came about, `not_counted` with the ingredients of each
        recipe whose amounts Grocy cannot work out, and `warnings`.
    """
    require_dates(start_date=start_date or None, end_date=end_date or None)
    today = (await client.get_local_time()).date().isoformat()
    if start_date and end_date and end_date < start_date:
        raise GrocyValidationError(f"end_date {end_date} is before start_date {start_date}.")
    await require_shopping_list(client, list_id)
    first = max(start_date or today, today)
    result: dict = {
        "start_date": first,
        "end_date": end_date,
        "list_id": list_id,
        "actions": [],
        "products": [],
        "not_counted": [],
        "warnings": [],
    }
    if start_date and start_date < today:
        result["warnings"].append(
            f"Days before today ({today}) are left out: their meals are cooked or past."
        )

    entries = await client.get_objects("meal_plan")
    meals = _meals(entries, first, end_date)
    if not meals:
        return result
    earlier = _meals(entries, today, _day_before(first)) if today < first else []

    recipes = {int(row["id"]): row for row in await client.get_objects("recipes")}
    products = {int(row["id"]): row for row in await client.get_objects("products")}
    household = Household(client, recipes, products)
    needs: dict[int, Need] = {}
    await household.add_needs(needs, meals)
    earlier_needs: dict[int, Need] = {}
    await household.add_needs(earlier_needs, earlier)
    household.report_not_counted(result)

    for meal in meals:
        recipe = recipes.get(int(meal.get("recipe_id") or 0))
        base = float((recipe or {}).get("base_servings") or 1)
        if recipe and float(meal.get("recipe_servings") or 1) == 1 and base > 1:
            result["warnings"].append(
                f"'{recipe.get('name')}' on {str(meal.get('day'))[:10]} (entry {meal.get('id')}) "
                f"is planned at 1 serving, the recipe at {format_amount(base)}: check the servings."
            )

    await shopping_actions(client, result, needs, earlier_needs, products, list_id)
    return result


RERUN = "Run it again: it counts what the lists hold now."


async def workflow_meal_plan_shopping_apply_data(
    client: GrocyClient, actions: list[dict] | object, *, rerun: str | None = None
) -> dict:
    """Write the actions of a meal-plan shopping preview, exactly as they stand.

    Nothing is worked out again. An action whose line changed since the preview is refused:
    a raised line must still be open and hold `previous_amount`, and an added product must
    still have no open line on its list. The actions run in order and stop at the first that
    fails; the error names those already applied, which must not be sent again.

    A one-step command, which works the actions out and writes them at once, passes `rerun`,
    what to do after a failure. Its caller saw no preview and sends no actions: the error says
    the line changed while the amounts were being written, names what was already added, and
    ends with `rerun`.
    """
    parsed = _parse_model_list(actions, MealPlanShoppingAction, "actions")
    applied: list[str] = []
    changed = "while the amounts were being written" if rerun else "since the preview"
    # a one-step command's advice is added once, after what it already added
    again = "" if rerun else " Preview again."
    for index, action in enumerate(parsed):
        raised = tidy_amount((action.previous_amount or 0.0) + action.amount) or 0.0
        described = (
            f"raise shopping item {action.shopping_item_id} to {format_amount(raised)}"
            if action.action == "raise"
            else f"add {format_amount(action.amount)} of product {action.product_id} to list "
            f"{action.list_id}"
        )
        try:
            if action.action == "raise":
                line = await client.get_object("shopping_list", int(action.shopping_item_id or 0))
                current = tidy_amount(line.get("amount")) or 0.0
                if (
                    int(line.get("product_id") or 0) != action.product_id
                    or int(line.get("shopping_list_id") or 0) != action.list_id
                    or int(line.get("done") or 0)
                    or current != tidy_amount(action.previous_amount)
                ):
                    raise GrocyValidationError(
                        f"Shopping item {action.shopping_item_id} changed {changed} "
                        f"(it holds {format_amount(current)}).{again}"
                    )
                await client.update_shopping_list_item(
                    int(action.shopping_item_id or 0), {"amount": raised}
                )
            else:
                lines = await client.get_shopping_list(action.list_id)
                if any(
                    int(line.get("product_id") or 0) == action.product_id
                    and not int(line.get("done") or 0)
                    for line in lines
                ):
                    raise GrocyValidationError(
                        f"Product {action.product_id} got an open line on list {action.list_id} "
                        f"{changed}.{again}"
                    )
                await client.add_shopping_list_item(
                    action.product_id, action.amount, action.list_id, qu_id=action.qu_id
                )
        except GrocyError as error:
            if rerun is None:
                raise _stopped_at(error, index, described, applied, len(parsed)) from error
            raise _one_step_stopped(error, described, applied, rerun) from error
        applied.append(f"item {index} ({described})" if rerun is None else described)
    return {
        "applied_count": len(parsed),
        "applied_actions": [action.model_dump(exclude_none=True) for action in parsed],
    }


def _one_step_stopped(error: GrocyError, failed: str, applied: list[str], rerun: str) -> GrocyError:
    """The error of a one-step command that stopped at `failed`, saying what it already added.

    It keeps the original error's type, attributes and text, so a failure that may still have
    reached Grocy keeps saying so.
    """
    text = str(error)
    if applied:
        text = f"Stopped at {failed}: {text} Already added: {'; '.join(applied)}."
    if applied or isinstance(error, GrocyValidationError):
        text = f"{text} {rerun}"
    if text == str(error):
        return error
    stopped = type(error)(text)
    stopped.__dict__.update(error.__dict__)  # e.g. the status code of an auth error
    return stopped


def _window(preview: dict) -> str:
    return (
        f"the meals from {preview['start_date']} to {preview['end_date'] or 'the end of the plan'}"
    )


def nothing_known(what: str) -> str:
    """The first line of a preview without actions that had to leave ingredients out."""
    return f"Nothing to put on a shopping list for {what}, as far as the amounts are known."


def workflow_meal_plan_shopping_preview_text(preview: dict) -> str:
    """The preview for people to read."""
    actions = preview["actions"]
    if not actions:
        if preview["not_counted"]:
            head = nothing_known(_window(preview))
        elif preview["products"]:
            head = (
                f"Nothing to put on a shopping list for {_window(preview)}: stock and the lists "
                "cover it."
            )
        else:
            head = f"No meals planned that are not done yet, for {_window(preview)}."
        return "\n".join([head, *preview["warnings"]])
    units = {item["product_id"]: item["unit"] for item in preview["products"]}
    lines = [f"Would put on shopping list {preview['list_id']} for {_window(preview)}:"]
    for action in actions:
        unit = units.get(action["product_id"], "")
        lines.append(
            f"  {action['product_name']}: {format_amount(action['amount'])} {unit}".rstrip()
        )
    return "\n".join([*lines, *preview["warnings"]])


async def meal_plan_add_to_shopping_list(
    client: GrocyClient,
    start_date: str | None = None,
    end_date: str | None = None,
    list_id: int = 1,
) -> str:
    """Work out what the planned meals need and put it on a shopping list in one step.

    The same as `workflow_meal_plan_shopping_preview_data` followed by
    `workflow_meal_plan_shopping_apply_data` with all of its actions; see there.
    """
    preview = await workflow_meal_plan_shopping_preview_data(client, start_date, end_date, list_id)
    if not preview["actions"]:
        return workflow_meal_plan_shopping_preview_text(preview)
    await workflow_meal_plan_shopping_apply_data(client, preview["actions"], rerun=RERUN)
    text = workflow_meal_plan_shopping_preview_text(preview)
    return text.replace("Would put on shopping list", "Put on shopping list", 1)


async def meal_plan_summary_data(
    client: GrocyClient,
    start_date: str | None = None,
    end_date: str | None = None,
    section_id: int | None = None,
) -> dict:
    """Return a structured meal-plan summary with recipe, product and section names."""
    require_dates(start_date=start_date or None, end_date=end_date or None)
    entries = await client.get_objects("meal_plan")

    if start_date:
        entries = [entry for entry in entries if entry.get("day", "") >= start_date]
    if end_date:
        entries = [entry for entry in entries if entry.get("day", "") <= end_date]
    if section_id is not None:
        entries = [entry for entry in entries if _meal_plan_section_id(entry) == section_id]

    entries = await with_meal_names(client, entries)
    sections = await client.get_objects("meal_plan_sections")
    section_map = {
        section["id"]: section.get("name", f"Section {section['id']}") for section in sections
    }

    result_entries = []
    for entry in sorted(entries, key=lambda item: (item.get("day", ""), item.get("id", 0))):
        current_section_id = _meal_plan_section_id(entry)
        result_entries.append(
            {
                **entry,
                "section_name": section_map.get(current_section_id),
            }
        )

    return {
        "window": {"from": start_date, "to": end_date},
        "section_id": section_id,
        "entries": result_entries,
    }


async def meal_plan_summary(
    client: GrocyClient,
    start_date: str | None = None,
    end_date: str | None = None,
    section_id: int | None = None,
) -> str:
    """Return a human-readable meal-plan summary."""
    data = await meal_plan_summary_data(client, start_date, end_date, section_id)
    entries = data["entries"]
    if not entries:
        return "No meal plan entries found for the selected window."

    lines = ["Meal plan summary:"]
    if start_date or end_date:
        lines.append(f"  window: {start_date or 'open'} -> {end_date or 'open'}")
    if section_id is not None:
        lines.append(f"  section_id: {section_id}")
    for entry in entries:
        label = (
            entry.get("recipe_name")
            or entry.get("product_name")
            or entry.get("note")
            or entry.get("type")
            or "entry"
        )
        section_name = entry.get("section_name")
        section_suffix = f" [{section_name}]" if section_name else ""
        lines.append(f"  [{entry.get('id')}] {entry.get('day')} — {label}{section_suffix}")
    return "\n".join(lines)
