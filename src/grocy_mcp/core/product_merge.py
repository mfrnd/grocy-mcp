"""Merging a duplicate product into another, which nothing can undo.

Grocy moves the records of the product to remove to the product to keep, just as they are, and
deletes the product. What that breaks it mostly does not check, so `_checked_records` does. The
preview and the merge both go through it: a merge without a preview is refused in the same cases.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.descriptions import description_excerpt
from grocy_mcp.core.products import is_empty_value, is_reference_set, is_truthy_value
from grocy_mcp.core.resolve import resolve_product
from grocy_mcp.core.stock import _product_lock
from grocy_mcp.core.utils import format_amount, tidy_amount
from grocy_mcp.exceptions import (
    GrocyError,
    GrocyNotFoundError,
    GrocyServerError,
    GrocyValidationError,
)

# The product fields that name another record, with its entity
_REFERENCES = {
    "product_group_id": "product_groups",
    "location_id": "locations",
    "default_consume_location_id": "locations",
    "shopping_location_id": "shopping_locations",
    "parent_product_id": "products",
    "qu_id_purchase": "quantity_units",
    "qu_id_consume": "quantity_units",
    "qu_id_price": "quantity_units",
}
_NOT_SETTINGS = {"id", "name", "active", "qu_id_stock", "row_created_timestamp", "userfields"}


@dataclass(frozen=True)
class _Records:
    """Two products to merge and every record that names the one to remove or bears on it."""

    kept: dict
    removed: dict
    children: list[dict]
    stock: list[dict]
    kept_stock: list[dict]
    bookings: list[dict]
    barcodes: list[dict]
    conversions: list[dict]
    kept_conversions: list[dict]
    ingredients: list[dict]
    kept_ingredients: list[dict]
    recipes: list[dict]
    meals: list[dict]
    items: list[dict]
    kept_items: list[dict]
    lists: list[dict]
    chores: list[dict]
    units: list[dict]

    def unit(self, unit_id: Any) -> str:
        """The name of a quantity unit."""
        names = (unit.get("name") for unit in self.units if _is(unit.get("id"), unit_id))
        return str(next(names, None) or f"unit {unit_id}")

    def sizes(self, conversions: list[dict]) -> str:
        """Unit conversions as "1 Pack = 500 Gram", of each and its inverse the larger one."""
        found: dict[frozenset[str], str] = {}
        for pair, factor in sorted(_factors(conversions).items(), key=lambda item: -item[1]):
            size = f"1 {self.unit(pair[0])} = {format_amount(factor)} {self.unit(pair[1])}"
            found.setdefault(frozenset(pair), size)
        return ", ".join(found.values()) or "none"

    @property
    def producing(self) -> list[int]:
        """The IDs of the recipes that produce the product to remove."""
        return [r["id"] for r in self.recipes if _is(r.get("product_id"), self.removed["id"])]


def _ref(record: dict) -> str:
    return f"[{record.get('id')}] {record.get('name') or '(no name)'}"


def _refs(ids: Iterable[Any], records: list[dict]) -> str:
    """The records with these IDs by ID and name, in order; "none" without any."""
    by_id = {record.get("id"): record for record in records}
    return ", ".join(_ref(by_id.get(i, {"id": i})) for i in sorted(ids)) or "none"


def _is(value: Any, record_id: Any) -> bool:
    return str(value) == str(record_id)


def _pair(conversion: dict) -> tuple[str, str]:
    return str(conversion["from_qu_id"]), str(conversion["to_qu_id"])


def _factors(conversions: list[dict]) -> dict[tuple[str, str], float]:
    return {_pair(c): float(c.get("factor") or 0) for c in conversions}


def _same(a: float | None, b: float | None) -> bool:
    return a == b or bool(a and b and math.isclose(a, b, rel_tol=1e-6))


async def _product(client: GrocyClient, product_id: int) -> dict:
    try:
        return await client.get_object("products", product_id)
    except GrocyNotFoundError:
        raise GrocyNotFoundError(
            f"Product {product_id} does not exist; it may have been merged or deleted. "
            "product_list lists the products."
        ) from None


async def _merge_ids(
    client: GrocyClient, product_to_keep: str, product_to_remove: str
) -> tuple[int, int]:
    """The IDs of both products, each given by ID or exact name, also with `--best-match`.

    A repeat of a merge that names the removed product, which is gone by then, must not take
    the next best product for it.
    """
    keep_id = await resolve_product(client, product_to_keep, exact_only=True)
    remove_id = await resolve_product(client, product_to_remove, exact_only=True)
    if keep_id == remove_id:
        raise GrocyValidationError(
            f"'{product_to_keep}' and '{product_to_remove}' are the same product, {keep_id}; "
            "a merge needs two."
        )
    return keep_id, remove_id


async def _records(client: GrocyClient, keep_id: int, remove_id: int) -> _Records:
    kept, removed = await asyncio.gather(_product(client, keep_id), _product(client, remove_id))
    of_kept, of_removed = f"product_id={keep_id}", f"product_id={remove_id}"
    reads = {
        "children": client.get_objects("products", f"parent_product_id={remove_id}"),
        "stock": client.get_objects("stock", of_removed),
        "kept_stock": client.get_objects("stock", of_kept),
        "bookings": client.get_objects("stock_log", of_removed),
        "barcodes": client.get_objects("product_barcodes", of_removed),
        "conversions": client.get_objects("quantity_unit_conversions", of_removed),
        "kept_conversions": client.get_objects("quantity_unit_conversions", of_kept),
        "ingredients": client.get_objects("recipes_pos", of_removed),
        "kept_ingredients": client.get_objects("recipes_pos", of_kept),
        "recipes": client.get_recipes(),
        "meals": client.get_objects("meal_plan", of_removed),
        "items": client.get_objects("shopping_list", of_removed),
        "kept_items": client.get_objects("shopping_list", of_kept),
        "lists": client.get_objects("shopping_lists"),
        "chores": client.get_objects("chores", of_removed),
        "units": client.get_objects("quantity_units"),
    }
    found = await asyncio.gather(*reads.values())
    return _Records(kept=kept, removed=removed, **dict(zip(reads, found, strict=True)))


def _product_problems(r: _Records) -> list[str]:
    """What the state and the relations of the two products do not allow."""
    kept, removed, keep_id = _ref(r.kept), _ref(r.removed), r.kept["id"]
    problems = [
        f"{_ref(product)} is inactive, and Grocy merges only active products. Set its active to 1 "
        "with entity_update first."
        for product in (r.kept, r.removed)
        if not is_truthy_value(product.get("active", 1))
    ]
    if r.children:
        if any(_is(child["id"], keep_id) for child in r.children):
            target = f"to null for {kept}"
            if len(r.children) > 1:
                target += " and to another product or null for the others"
        elif is_reference_set(r.kept.get("parent_product_id")):
            target = f"to another product or null (as a child product, {kept} cannot have any)"
        else:
            target = f"to {keep_id}"
        problems.append(
            f"{removed} has child products, which would lose their parent: "
            f"{_refs([c['id'] for c in r.children], r.children)}. Set their parent_product_id "
            f"{target} with entity_update first."
        )
    if is_truthy_value(r.kept.get("no_own_stock")) and (r.stock or r.producing):
        problems.append(
            f"{kept} is set to have no stock of its own, but {removed} has stock or a recipe that "
            "produces it. Merge it into a child product, or change no_own_stock."
        )
    consuming = [
        c["id"] for c in r.chores if is_truthy_value(c.get("consume_product_on_execution"))
    ]
    if consuming:
        problems.append(
            f"Chores consume {removed}, and Grocy does not move them: "
            f"{_refs(consuming, r.chores)}. Set their product_id to {keep_id} with entity_update "
            "first."
        )
    return problems


def _stock_unit_problem(r: _Records) -> str:
    """Why products with different stock units are not merged.

    With a unit conversion of the product to remove Grocy converts the amounts but no price, and
    without one, also when only the product to keep has it, it takes 500 grams for 500 packs. A
    change of the stock unit converts both, but not everything, and an amount too many: that of an
    ingredient that only checks for a single unit in stock, which is not in the stock unit.
    """
    removed, new = _ref(r.removed), r.unit(r.kept["qu_id_stock"])
    left = "its min_stock_amount"
    if r.producing:
        left += (
            " or the servings of the recipes that produce it, each of which adds one "
            f"{new} from then on: {_refs(r.producing, r.recipes)}"
        )
    single = ", ".join(
        f"{i['id']} ({format_amount(i['amount'])} in {_refs([i['recipe_id']], r.recipes)})"
        for i in r.ingredients
        if is_truthy_value(i.get("only_check_single_unit_in_stock"))
    )
    problem = (
        f"{removed} is kept in {r.unit(r.removed['qu_id_stock'])} and {_ref(r.kept)} in {new}. "
        "Grocy would leave the prices per unit as they are, and the amounts too where it finds no "
        f"unit conversion. Give {removed} a unit conversion between the two if it has none, then "
        f"set its qu_id_stock to {r.kept['qu_id_stock']} with entity_update. That converts its "
        f"amounts and prices, but not {left}."
    )
    if single:
        problem += (
            " It also converts ingredients that only check for a single unit in stock, which is "
            f"wrong: set their amounts back with entity_update on recipes_pos: {single}."
        )
    return problem


def _meal_plan_units(r: _Records) -> str:
    """The meal plan entries that are in another unit than the stock unit, and how to change it."""
    stock_unit = r.removed["qu_id_stock"]
    found = [
        f"{meal['id']} ({str(meal['day'])[:10]}, {r.unit(meal['product_qu_id'])})"
        for meal in r.meals
        if is_reference_set(meal.get("product_qu_id"))
        and not _is(meal["product_qu_id"], stock_unit)
    ]
    if not found:
        return ""
    return f"set product_qu_id to {stock_unit} with entity_update on meal_plan {', '.join(found)}"


async def _unit_problems(client: GrocyClient, r: _Records) -> list[str]:
    """What a merge would change in the units and barcodes of two products with one stock unit.

    Of a product, Grocy derives its units from the stock unit and its own conversions alone, next
    to the general ones. The merged product thus has the units of the one to keep if the other has
    no conversions, and those of the one to remove if only that one has some. So it is enough to
    compare what Grocy says of the two now. Where both have some, only a calculation could tell.

    Barcodes come first and alone: what they stand for is unknown once a conversion is deleted.
    """
    stock_unit = str(r.kept["qu_id_stock"])
    if not r.conversions and all(_is(b.get("qu_id"), stock_unit) for b in r.barcodes):
        return []  # Grocy works the units out for all products at once, which can take a while
    kept_units, removed_units = [
        await client.get_objects("quantity_unit_conversions_resolved", f"product_id={p['id']}")
        for p in (r.kept, r.removed)
    ]
    kept, removed = _factors(kept_units), _factors(removed_units)
    changed = [c for c in kept_units if not _same(kept[_pair(c)], removed.get(_pair(c)))]
    clash = (r.kept_conversions or changed) if r.conversions else []

    after = removed if r.conversions else kept
    if clash:  # the conversions have to go, and maybe any unit but the stock unit with them
        after = {(stock_unit, stock_unit): 1.0}
    problems = []
    for barcode in r.barcodes:
        amount, unit = tidy_amount(barcode.get("amount")), barcode.get("qu_id")
        size, then = (factors.get((str(unit), stock_unit)) for factors in (removed, after))
        if not amount or (size and _same(size, then)):
            continue
        stock, name = r.unit(stock_unit), r.unit(unit) if unit else "without a unit"
        is_now = f"is {format_amount(amount * size)} {stock}" if size else "has no known size"
        problems.append(
            f"Barcode {barcode.get('barcode')} of {_ref(r.removed)} stands for "
            f"{format_amount(amount)} {name}, which {is_now} now and can be another amount "
            f"after a merge. Give it in {stock} first: entity_update on product_barcodes "
            f"{barcode['id']} with qu_id {stock_unit}, the right amount, and last_price null, as "
            "that is for the unit it has now."
        )
    missing = [c for c in removed_units if stock_unit in _pair(c) and _pair(c) not in kept]
    return problems or ([_conversion_problem(r, clash, missing)] if clash else [])


def _conversion_problem(r: _Records, clash: list[dict], missing: list[dict]) -> str:
    """Why the unit conversions of the product to remove cannot move, and what to do instead.

    The meal plan comes before the deletion: Grocy writes a whole week again for each entry, and
    refuses to change or delete any of a week with two in a unit that has no conversion any more.
    """
    meals = _meal_plan_units(r)
    steps = [meals] if meals else []
    if missing:  # only those to the stock unit: another could change a unit that is known already
        steps.append(
            f"give {_ref(r.kept)} {r.sizes(missing)}, with entity_create on "
            "quantity_unit_conversions"
        )
    # An inverse is deleted along
    own = {frozenset(_pair(c)): c["id"] for c in reversed(r.conversions)}
    steps.append(
        f"delete those of {_ref(r.removed)}, with entity_delete on quantity_unit_conversions "
        f"{', '.join(map(str, sorted(own.values())))}"
    )
    return (
        f"{_ref(r.removed)} has unit conversions of its own ({r.sizes(r.conversions)}), which "
        f"would or could change those that apply to {_ref(r.kept)} ({r.sizes(clash)}). Do this in "
        f"order: {'; '.join(steps)}."
    )


def _moved(r: _Records) -> list[str]:
    """A line for each kind of record that a merge moves."""

    def amount(rows: list[dict]) -> str:
        total = sum(float(row.get("amount") or 0) for row in rows)
        return f"{format_amount(total)} {r.unit(r.kept['qu_id_stock'])}"

    stock = "none"
    if r.stock:
        stock = f"{amount(r.stock)}, which makes {amount(r.stock + r.kept_stock)} in all"
    days = sorted(str(meal["day"])[:10] for meal in r.meals)
    planned = "none"
    if days:
        planned = f"{len(days)} entr{'y' if len(days) == 1 else 'ies'}, {days[0]}"
        planned += f" to {days[-1]}" if days[-1] != days[0] else ""
    # Grocy also keeps recipes for the days and weeks of the meal plan, which nobody made
    recipe_ids = {recipe["id"] for recipe in r.recipes}
    used_in = {p["recipe_id"] for p in r.ingredients} & recipe_ids
    items = [f"{amount([i])} on {_refs([i['shopping_list_id']], r.lists)}" for i in r.items]
    lines = [
        f"Stock: {stock}",
        f"Stock journal: {len(r.bookings)} booking{'' if len(r.bookings) == 1 else 's'}",
        f"Barcodes: {', '.join(str(b.get('barcode')) for b in r.barcodes) or 'none'}",
        f"Unit conversions of its own: {r.sizes(r.conversions)}",
        f"Ingredient of recipes: {_refs(used_in, r.recipes)}",
        f"Produced by recipes: {_refs(r.producing, r.recipes)}",
        f"Meal plan: {planned}",
        f"Shopping lists: {', '.join(items) or 'none'}",
    ]
    if twice := used_in & {p["recipe_id"] for p in r.kept_ingredients}:
        lines.append(
            f"Both products are ingredients of {_refs(twice, r.recipes)}: {_ref(r.kept)} is then "
            "in it twice, and Grocy checks each of the two against the whole stock"
        )
    kept_on = {item["shopping_list_id"] for item in r.kept_items}
    if both_on := kept_on & {item["shopping_list_id"] for item in r.items}:
        lines.append(f"Both products are on {_refs(both_on, r.lists)}, as two entries")
    return lines


async def _checked_records(client: GrocyClient, keep_id: int, remove_id: int) -> _Records:
    """The records of a merge that is safe to do, or a refusal that says what to change first.

    Raises:
        GrocyNotFoundError: One of the products does not exist.
        GrocyValidationError: Grocy would refuse the merge or leave something wrong behind.
    """
    r = await _records(client, keep_id, remove_id)
    if _is(r.kept["qu_id_stock"], r.removed["qu_id_stock"]):
        problems = _product_problems(r) + await _unit_problems(client, r)
    else:  # alone: a chore that is given the product to keep first would not be converted
        problems = [_stock_unit_problem(r)]
    if problems:
        heading = f"Cannot merge {_ref(r.removed)} into {_ref(r.kept)}. Nothing was changed."
        raise GrocyValidationError("\n- ".join([heading, *problems]))
    return r


async def _lost_settings(client: GrocyClient, r: _Records) -> list[str]:
    """The settings and userfields the removed product has and the kept one has otherwise.

    They go by Grocy's field names, with which `entity_update` can set them on the kept product.
    """
    kept, removed = r.kept, r.removed

    def unset(field: str, value: Any) -> bool:
        return is_empty_value(value) or (field in _REFERENCES and not is_reference_set(value))

    changed = [
        field
        for field, value in removed.items()
        if field not in _NOT_SETTINGS and not unset(field, value) and value != kept.get(field)
    ]
    entities = sorted({_REFERENCES[field] for field in changed if field in _REFERENCES})
    found = await asyncio.gather(*(client.get_objects(entity) for entity in entities))
    named = dict(zip(entities, found, strict=True))

    def show(field: str, value: Any) -> str:
        if unset(field, value):
            return "none"
        if field in _REFERENCES:
            return _refs([value], named[_REFERENCES[field]])
        if field == "description":
            return description_excerpt(str(value)) or "(a picture or an empty text)"
        return format_amount(value) if isinstance(value, float) else str(value)

    lines = [f"{f}: {show(f, removed[f])} ({show(f, kept.get(f))})" for f in changed]
    theirs = kept.get("userfields") or {}
    for name, value in (removed.get("userfields") or {}).items():
        if not is_empty_value(value) and value != theirs.get(name):
            other = "none" if is_empty_value(theirs.get(name)) else theirs[name]
            lines.append(f"userfields.{name}: {value} ({other})")
    return lines


async def product_merge_preview(
    client: GrocyClient, product_to_keep: str, product_to_remove: str
) -> str:
    """Say what a merge of two products would move and what it would delete; changes nothing.

    Args:
        client: Grocy client.
        product_to_keep: Name or ID of the product that stays.
        product_to_remove: Name or ID of the duplicate, which the merge deletes.

    Raises:
        GrocyValidationError: `product_merge` would refuse the merge; the message says why.
    """
    keep_id, remove_id = await _merge_ids(client, product_to_keep, product_to_remove)
    records = await _checked_records(client, keep_id, remove_id)
    kept, removed = _ref(records.kept), _ref(records.removed)
    lost = await _lost_settings(client, records)
    lines = [
        f"Merging {removed} into {kept} would move to {kept}:",
        *(f"  {line}" for line in _moved(records)),
        f"It would delete {removed}. Its settings that differ ({kept} in brackets):",
        *(f"  {line}" for line in lost or ["none"]),
        "Nothing was changed. A merge cannot be undone.",
    ]
    return "\n".join(lines)


async def product_merge(client: GrocyClient, product_to_keep: str, product_to_remove: str) -> str:
    """Merge a duplicate product into another and delete it. This cannot be undone.

    What is checked is read under the locks of both products, which are taken in the order of the
    IDs, so that two merges cannot wait for each other.

    Args:
        client: Grocy client.
        product_to_keep: Name or ID of the product that stays.
        product_to_remove: Name or ID of the duplicate, which is deleted.

    Raises:
        GrocyValidationError: The merge was refused, here or by Grocy, and nothing was changed.
        GrocyServerError: Grocy gave no answer; the message says whether the product to remove
            still exists.
    """
    keep_id, remove_id = await _merge_ids(client, product_to_keep, product_to_remove)
    first, second = sorted((keep_id, remove_id))
    async with _product_lock(first), _product_lock(second):
        records = await _checked_records(client, keep_id, remove_id)
        kept, removed = _ref(records.kept), _ref(records.removed)
        done = f"Merged {removed} into {kept}, and deleted it."
        try:
            await client.merge_products(keep_id, remove_id)
        except GrocyValidationError as error:  # Grocy merges in one transaction
            message = (
                f"Grocy refused to merge {removed} into {kept}, and nothing was changed: {error}"
            )
            if meals := _meal_plan_units(records):
                message += (
                    " Meal plan entries in another unit than the stock unit can cause this: "
                    f"{meals}. If Grocy refuses that too, give {removed} a conversion for that "
                    "unit first."
                )
            raise GrocyValidationError(message) from error
        except GrocyServerError as error:
            try:
                left = await client.get_objects("products", f"id={remove_id}")
            except GrocyError:
                raise GrocyServerError(
                    f"{error} Whether {removed} was merged into {kept} could not be checked; it "
                    f"was if product_details no longer finds {remove_id}."
                ) from error
            if left:
                raise GrocyServerError(
                    f"{error} {removed} still exists, so it is not merged into {kept} yet. Grocy "
                    "may still be working on it: the merge is done when product_details no longer "
                    f"finds {remove_id}. Repeat it only with the IDs {keep_id} and {remove_id}."
                ) from error
            done += f" Grocy did not confirm it ({error}), but product {remove_id} is gone."
    return "\n".join([done, f"Moved to {kept}:", *(f"  {line}" for line in _moved(records))])
