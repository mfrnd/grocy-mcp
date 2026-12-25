"""Core stock management functions for Grocy."""

from __future__ import annotations

import asyncio
import math
from collections import defaultdict
from contextlib import AsyncExitStack
from dataclasses import dataclass

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.locks import keyed_lock, new_registry
from grocy_mcp.core.products import (
    ChildStock,
    child_stock,
    is_reference_set,
    is_truthy_value,
    other_unit_note,
    split_amounts,
    userfield_contains,
)
from grocy_mcp.core.resolve import (
    is_numeric_id,
    resolve_location,
    resolve_product,
    resolve_shopping_location,
)
from grocy_mcp.core.utils import (
    format_amount,
    format_due_date,
    is_iso_date,
    tidy_amount,
    zero_rows_note,
)
from grocy_mcp.exceptions import (
    GrocyError,
    GrocyNotFoundError,
    GrocyServerError,
    GrocyValidationError,
)


async def stock_overview(client: GrocyClient) -> str:
    """Return a formatted overview of current stock."""
    items = await client.get_stock()
    if not items:
        return "No stock found."
    lines = ["Current stock:"]
    hidden = 0
    for item in items:
        # A parent product's own amount leaves out its child products, whose stock Grocy sums
        # into amount_aggregated; its row is there when only the children hold stock
        parent = is_truthy_value(item.get("is_aggregated_amount"))
        amount = tidy_amount(item.get("amount_aggregated" if parent else "amount", 0))
        if amount == 0:
            hidden += 1
            continue
        product = item.get("product") or {}
        name = product.get("name", f"Product {item.get('product_id')}")
        shown = format_amount(amount) if amount is not None else item.get("amount")
        if parent:
            own = format_amount(tidy_amount(item.get("amount")) or 0)
            shown = f"{shown} with its child products ({own} of its own)"
        lines.append(f"  [{item.get('product_id', '?')}] {name} — {shown}")
    if hidden:
        lines.append(f"  {zero_rows_note(hidden)}")
    return "\n".join(lines)


async def stock_expiring(client: GrocyClient, days: int | None = None) -> str:
    """Return products that are due soon, overdue, expired or below their minimum stock.

    Grocy tells two kinds of past dates apart: "overdue" is a best-before date that has passed
    (usually still fine to eat), "expired" is a use-by date that has passed.

    Args:
        client: Grocy client.
        days: How many days ahead count as due soon (Grocy's default is 5).
    """
    if days is not None and days < 1:
        raise GrocyValidationError("days must be at least 1.")
    volatile = await client.get_volatile_stock(days)
    expired = volatile.get("expired_products") or []
    expired_ids = {item.get("product_id") for item in expired}
    # Grocy lists expired products as overdue as well
    overdue = [
        item
        for item in volatile.get("overdue_products") or []
        if item.get("product_id") not in expired_ids
    ]

    lines = []
    for title, items in (
        ("Expired (use-by date passed):", expired),
        ("Overdue (best-before date passed):", overdue),
        ("Due soon:", volatile.get("due_products") or []),
    ):
        if items:
            lines.append(title)
        for item in items:
            name = (item.get("product") or {}).get("name", f"Product {item.get('product_id')}")
            amount = format_amount(item.get("amount") or 0)
            due = format_due_date(item.get("best_before_date"))
            lines.append(f"  [{item.get('product_id', '?')}] {name} — {amount} in stock, due {due}")

    missing = volatile.get("missing_products") or []
    if missing:
        lines.append("Missing (below min stock):")
    for item in missing:  # this list has its own shape: id, name and amount_missing
        name = item.get("name", f"Product {item.get('id')}")
        short = format_amount(item.get("amount_missing") or 0)
        lines.append(f"  [{item.get('id', '?')}] {name} — {short} short")

    if not lines:
        return "No products due soon, overdue, expired or below minimum stock."

    return "\n".join(lines)


@dataclass(frozen=True)
class StockOutcome:
    """What a stock action did: ``ok`` is False when the request was not (fully) carried out.

    ``partial`` means something was still changed (e.g. the stock total was adjusted but the
    requested opened amount could not be reached), so the message is worth reading.
    """

    ok: bool
    message: str
    partial: bool = False


_AMOUNT_EPSILON = 1e-9  # tolerance for float residue in the stock balance

_product_locks = new_registry()


def _product_lock(product_id: int) -> asyncio.Lock:
    """One lock per product for every action that reads then rewrites its stock entries.

    Inventory, consume, transfer and entry edits all read the state and write back a result
    derived from it, so an overlapping pair could otherwise undo each other (an edit that
    restores a unit a consume just took). It covers the tools of this server process only;
    recipe consumption (Grocy chooses the products), the Grocy UI and other clients are not
    coordinated, which is why the entry edit also re-checks the entry just before writing.
    """
    return keyed_lock(_product_locks, product_id)


def tare_weight(info: dict) -> float | None:
    """The tare weight of a product with tare weight handling, else None.

    For such a product Grocy reads the amount of an add, of a consume without ``exact_amount``
    and of an inventory as a gross weight, container included, while every read reports net.

    Args:
        info: A `GrocyClient.get_stock_product` result.
    """
    product = info.get("product") or {}
    if not is_truthy_value(product.get("enable_tare_weight_handling")):
        return None
    return float(product.get("tare_weight") or 0)


async def add_stock_net(client: GrocyClient, product_id: int, amount: float, **options) -> None:
    """Add a net amount of stock, also for a product with tare weight handling.

    Grocy's add takes a gross weight for such a product, the new total with its container,
    and has no net option, so the product's own stock and tare weight are read and added to
    the amount under the per-product lock. A booking made from outside this server between
    that read and the add can shift the result by its amount.

    Args:
        client: Grocy client.
        product_id: Product ID.
        amount: Net quantity to add, greater than 0.
        **options: Further fields of Grocy's add request; a None value is left out.

    Raises:
        GrocyValidationError: ``amount`` is not a finite number greater than 0.
    """
    if not (math.isfinite(amount) and amount > 0):
        raise GrocyValidationError("amount must be a finite number greater than 0.")
    # Adding changes the stock an inventory or consume is reading, so it takes the same lock.
    async with _product_lock(product_id):
        info = await client.get_stock_product(product_id)
        require_own_stock(info.get("product") or {})
        tare = tare_weight(info)
        booked = amount if tare is None else float(info.get("stock_amount") or 0) + tare + amount
        await client.add_stock(
            product_id, booked, **{k: v for k, v in options.items() if v is not None}
        )


def require_own_stock(product: dict) -> None:
    """Refuse a product set in Grocy to have no stock of its own, before stock is added to it.

    Grocy writes the booking to the journal first and refuses the stock entry after it, so each
    try would leave a booking of stock that never came to be.
    """
    if is_truthy_value(product.get("no_own_stock")):
        raise GrocyValidationError(
            f"'{product.get('name')}' is set in Grocy to have no stock of its own, so none can be "
            "added to it. Nothing was booked; use one of its child products."
        )


def _children_lines(children: ChildStock, unit: str) -> list[str]:
    """The child products' lines of a parent's stock answer, with a note on mixed units."""
    lines = ["  Child products:", *children.lines]
    if children.other_unit:
        lines.append(other_unit_note(unit))
    return lines


async def stock_info(client: GrocyClient, product: str) -> str:
    """Return detailed stock information for a specific product."""
    product_id = await resolve_product(client, product)
    info = await client.get_stock_product(product_id)

    product_data = info.get("product") or {}
    name = product_data.get("name", f"Product {product_id}")
    parent = is_truthy_value(info.get("has_childs"))
    total, opened, unopened = split_amounts(info, with_children=parent)
    unit = (info.get("quantity_unit_stock") or {}).get("name", "unknown")
    default_location = (info.get("location") or {}).get("name", "unknown")
    where = []
    for row in await client.get_stock_locations(product_id):
        amount = tidy_amount(row.get("amount"))
        if amount:
            where.append(f"{row.get('location_name', '?')} {format_amount(amount)}")
    in_stock = f"{format_amount(total)} {unit}"
    children = None
    due = [str(info["next_due_date"])[:10]] if info.get("next_due_date") else []
    if parent:
        own = format_amount(split_amounts(info)[0])
        in_stock += f" with its child products ({own} of its own)"
        children = await child_stock(client, info)
        due += children.due
    if not total:
        best_before = "nothing in stock"
    else:
        best_before = format_due_date(min(due)) if due else "unknown"
    locations = "Stock locations of its own" if parent else "Stock locations"

    lines = [f"Product: [{product_data.get('id', product_id)}] {name}"]
    parent_id = product_data.get("parent_product_id")
    if is_reference_set(parent_id):
        found = await client.get_objects("products", f"id={parent_id}")
        parent_name = found[0].get("name", "?") if found else "(not found)"
        lines.append(f"  Parent product: [{parent_id}] {parent_name}")
    lines += [
        f"  In stock: {in_stock}",
        f"  Unopened: {format_amount(unopened)}",
        f"  Opened: {format_amount(opened)}",
        f"  {locations}: {', '.join(where) if where else 'none'}",
        (
            "  Default location (where new stock goes, not necessarily where it is): "
            f"{default_location}"
        ),
        f"  Next best before: {best_before}",
    ]
    if children and children.lines:
        lines += _children_lines(children, unit)
    return "\n".join(lines)


# How the reply names an inventory's booking details that it did not use
_DETAIL_NAMES = {
    "price": "price",
    "best_before_date": "best-before date",
    "location_id": "location",
    "purchased_date": "purchase date",
    "shopping_location_id": "store",
    "note": "note",
}


def _check_booking_details(
    price: float | None,
    location: str | None,
    location_id: int | None,
    shopping_location: str | None,
    shopping_location_id: int | None,
    **dates: str | None,
) -> None:
    """Refuse a bad price, date, location or store choice of new stock before any request."""
    if price is not None and not (math.isfinite(price) and price >= 0):
        raise GrocyValidationError("price must be a finite number that is not negative.")
    for field, value in dates.items():
        if value is not None and not is_iso_date(value):
            raise GrocyValidationError(f"{field} must be formatted as YYYY-MM-DD.")
    if location is not None and location_id is not None:
        raise GrocyValidationError("Pass either location or location_id, not both.")
    if shopping_location is not None and shopping_location_id is not None:
        raise GrocyValidationError(
            "Pass either shopping_location or shopping_location_id, not both."
        )


async def check_booking_ids(
    client: GrocyClient, location_id: int | None, shopping_location_id: int | None
) -> None:
    """Make sure the location and store that new stock is booked with exist.

    Grocy checks the location only when no best-before date is given and never checks the
    store, so an unknown ID would be stored as a reference to nothing.

    Args:
        client: Grocy client.
        location_id: Location ID given for the new stock, or None.
        shopping_location_id: Store (shopping location) ID given for the new stock, or None.

    Raises:
        GrocyNotFoundError: An ID given does not exist.
    """
    for entity, obj_id, what, listed_by in (
        ("locations", location_id, "Location", "location_list"),
        (
            "shopping_locations",
            shopping_location_id,
            "Store (shopping location)",
            "entity_list with shopping_locations",
        ),
    ):
        if obj_id is None:
            continue
        try:
            await client.get_object(entity, obj_id)
        except GrocyNotFoundError:
            raise GrocyNotFoundError(
                f"{what} {obj_id} does not exist; {listed_by} lists them."
            ) from None


async def _booking_ids(
    client: GrocyClient,
    location: str | None,
    location_id: int | None,
    shopping_location: str | None,
    shopping_location_id: int | None,
) -> tuple[int | None, int | None]:
    """The location and store IDs to book new stock with, each given by name or by ID.

    A name is resolved against the list of locations or stores, which shows it exists; an ID,
    also one given as digits in place of a name, is looked up by `check_booking_ids`.
    """
    if location is not None:
        location_id = await resolve_location(client, location)
    if shopping_location is not None:
        shopping_location_id = await resolve_shopping_location(client, shopping_location)
    await check_booking_ids(
        client,
        location_id if location is None or is_numeric_id(location.strip()) else None,
        shopping_location_id
        if shopping_location is None or is_numeric_id(shopping_location.strip())
        else None,
    )
    return location_id, shopping_location_id


async def stock_add(
    client: GrocyClient,
    product: str,
    amount: float,
    price: float | None = None,
    best_before_date: str | None = None,
    location_id: int | None = None,
    location: str | None = None,
    purchased_date: str | None = None,
    shopping_location_id: int | None = None,
    note: str | None = None,
    shopping_location: str | None = None,
    **kwargs,
) -> str:
    """Add stock for a product, optionally with price, dates, location, store and a note.

    The amount is net, also for a product with tare weight handling; see `add_stock_net`.

    Args:
        client: Grocy client.
        product: Product name or numeric ID.
        amount: Quantity to add, greater than 0.
        price: Price per stock unit.
        best_before_date: Best-before date as YYYY-MM-DD.
        location_id: Location ID to add the stock to, when not the product's default.
        location: Location name or numeric ID, as an alternative to ``location_id``.
        purchased_date: Purchase date as YYYY-MM-DD.
        shopping_location_id: Store (shopping location) ID.
        note: Note stored on the new stock entry; a blank one is left out.
        shopping_location: Store name or numeric ID, as an alternative to
            ``shopping_location_id``.
    """
    _check_booking_details(
        price,
        location,
        location_id,
        shopping_location,
        shopping_location_id,
        best_before_date=best_before_date,
        purchased_date=purchased_date,
    )
    product_id = await resolve_product(client, product)
    location_id, shopping_location_id = await _booking_ids(
        client, location, location_id, shopping_location, shopping_location_id
    )
    options = {
        "price": price,
        "best_before_date": best_before_date,
        "location_id": location_id,
        "purchased_date": purchased_date,
        "shopping_location_id": shopping_location_id,
        "note": (note or "").strip() or None,
        **kwargs,
    }
    await add_stock_net(client, product_id, amount, **options)
    suffix = f" at price {price:g}" if price is not None else ""
    return f"Added {amount} of '{product}' to stock{suffix}."


async def stock_consume(
    client: GrocyClient,
    product: str,
    amount: float,
    from_location: str | None = None,
    spoiled: bool = False,
    **kwargs,
) -> str:
    """Consume stock for a product, optionally from one location and/or as spoiled.

    With ``from_location`` the stock is taken from that location only. If it holds less than
    ``amount``, nothing is consumed and the error lists where the stock is.

    A parent product gives only its own stock: Grocy checks the amount against the stock with
    the child products but takes none of theirs, so a request for more than the parent's own
    stock would be cut short without an error. It is refused before anything is consumed.

    The amount is net, also for a product with tare weight handling: ``exact_amount`` tells
    Grocy so, and it changes nothing for other products.
    """
    product_id = await resolve_product(client, product)
    async with _product_lock(product_id):
        options = {**kwargs, "exact_amount": True}
        where = ""
        if from_location is not None:
            location_id = await resolve_location(client, from_location)
            # Keep every raw balance for the check: rounding is for display only, so a request for
            # exactly what is held is never refused and a shortfall is never rounded away.
            held = {
                row.get("location_id"): (
                    row.get("location_name", "?"),
                    float(row.get("amount") or 0),
                )
                for row in await client.get_stock_locations(product_id)
            }
            have = held.get(location_id, (from_location, 0.0))[1]
            if have < amount - _AMOUNT_EPSILON:
                elsewhere = (
                    ", ".join(f"{n} {format_amount(a)}" for n, a in held.values() if tidy_amount(a))
                    or "none"
                )
                raise GrocyValidationError(
                    f"Cannot consume {format_amount(amount)} of '{product}' from '{from_location}': "
                    f"it holds {format_amount(have)}. Stock is at: {elsewhere}."
                )
            options["location_id"] = location_id
            where = f" from '{from_location}'"
        else:
            info = await client.get_stock_product(product_id)
            own = split_amounts(info)[0]
            # Compared as Grocy compares, so that a float residue in the stock refuses nothing
            if is_truthy_value(info.get("has_childs")) and round(amount, 2) > round(own, 2):
                raise GrocyValidationError(
                    f"Cannot consume {format_amount(amount)} of '{product}': it holds "
                    f"{format_amount(own)} of its own, and Grocy does not take the stock of its "
                    "child products for it. Nothing was consumed; consume a child product by its "
                    "own name or ID, as stock_info lists them."
                )
        if spoiled:
            options["spoiled"] = True
        await client.consume_stock(product_id, amount, **options)
        kind = "Marked as spoiled" if spoiled else "Consumed"
        return f"{kind} {amount} of '{product}'{where}."


async def _check_own_stock_split(
    client: GrocyClient,
    product_id: int,
    amount: float,
    held: float | None,
    location_id: int | None = None,
) -> None:
    """Refuse to split a stock entry of a product set to have no stock of its own.

    Grocy moves whole entries, but for a part of one it reduces the source and is then refused the
    new entry, which loses the stock. `held` is the amount of the entry to move from; None is for
    the entries at a location, which Grocy takes in the order it lists them.
    """
    product = (await client.get_stock_product(product_id)).get("product") or {}
    if not is_truthy_value(product.get("no_own_stock")):
        return
    if held is None:
        entries = await client.get_stock_entries(product_id)
        amounts = [float(e.get("amount") or 0) for e in entries if e["location_id"] == location_id]
    else:
        amounts = [held]
    left = amount
    for entry_amount in amounts:
        if left <= _AMOUNT_EPSILON:
            return
        if left < entry_amount - _AMOUNT_EPSILON:
            raise GrocyValidationError(
                f"'{product.get('name')}' is set in Grocy to have no stock of its own, and Grocy "
                "would lose stock when moving a part of a stock entry. Nothing was moved; move "
                f"all {format_amount(sum(amounts))}, or whole entries (see stock_entries)."
            )
        left -= entry_amount


async def stock_transfer(
    client: GrocyClient,
    product: str,
    amount: float,
    to_location: str,
    from_location: str | None = None,
    entry_id: int | None = None,
) -> str:
    """Transfer stock to a different location.

    Grocy needs the source location. When ``from_location`` is omitted it is taken from the
    single location that holds stock of the product; if stock is spread over several locations
    (or there is none) an error asks for ``from_location``.

    With ``entry_id``, an ID from `stock_entries_data`, the stock is taken from that entry only,
    and its location is the source. Grocy names the entry by its string ``stock_id``, which is
    looked up from the entries read under the product's lock; when another entry in the same
    location shares that ``stock_id``, Grocy would take from both, so that is refused.
    """
    product_id = await resolve_product(client, product)
    async with _product_lock(product_id):
        to_location_id = await resolve_location(client, to_location)
        if entry_id is not None:
            entries = await client.get_stock_entries(product_id)
            entry = next((e for e in entries if int(e.get("id") or 0) == entry_id), None)
            if entry is None:
                raise GrocyValidationError(
                    f"Stock entry {entry_id} is not stock of '{product}' any more: entry IDs "
                    "change with every booking. List them again with stock_entries."
                )
            from_location_id = int(entry["location_id"])
            if from_location is not None and (
                await resolve_location(client, from_location) != from_location_id
            ):
                raise GrocyValidationError(
                    f"Stock entry {entry_id} is not in location '{from_location}'; leave "
                    "from_location out to take the entry's own."
                )
            # Grocy names an entry by its stock_id in a transfer, and a moved part or an undo keeps
            # the stock_id: entries that share it in one location are taken from together
            together = sorted(
                int(e["id"])
                for e in entries
                if e.get("stock_id") == entry.get("stock_id")
                and int(e.get("location_id") or 0) == from_location_id
            )
            if len(together) > 1:
                raise GrocyValidationError(
                    f"Grocy cannot move stock entry {entry_id} alone: entries "
                    f"{', '.join(map(str, together))} share its stock_id and are taken from "
                    "together. Move them by from_location instead."
                )
            held = float(entry.get("amount") or 0)
            if amount > held:
                raise GrocyValidationError(
                    f"Stock entry {entry_id} holds {format_amount(held)}, less than "
                    f"{format_amount(amount)}."
                )
            await _check_own_stock_split(client, product_id, amount, held)
            await client.transfer_stock(
                product_id, amount, to_location_id, from_location_id, str(entry["stock_id"])
            )
            return (
                f"Transferred {amount} of '{product}' (stock entry {entry_id}) to location "
                f"'{to_location}'."
            )
        if from_location is not None:
            from_location_id = await resolve_location(client, from_location)
        else:
            locations = [
                loc
                for loc in await client.get_stock_locations(product_id)
                if loc.get("amount", 0) > 0
            ]
            if not locations:
                raise GrocyValidationError(f"'{product}' has no stock to transfer.")
            if len(locations) > 1:
                where = ", ".join(
                    f"{loc['location_name']} ({loc['amount']:g})" for loc in locations
                )
                raise GrocyValidationError(
                    f"'{product}' has stock in several locations: {where}. "
                    "Pass from_location to choose the source."
                )
            from_location_id = locations[0]["location_id"]
        await _check_own_stock_split(client, product_id, amount, None, from_location_id)
        await client.transfer_stock(product_id, amount, to_location_id, from_location_id)
        return f"Transferred {amount} of '{product}' to location '{to_location}'."


async def _stock_by_location_id(
    client: GrocyClient, product_id: int
) -> dict[object, tuple[str, float]]:
    """Where a product's stock sits now: location id -> (name, amount), noise rows left out.

    Keyed by id, not name: the name is only for display, and a location renamed between two
    snapshots must not look like one location emptied and another filled.
    """
    where: dict[object, tuple[str, float]] = {}
    for row in await client.get_stock_locations(product_id):
        if tidy_amount(row.get("amount")):
            key = row.get("location_id", row.get("location_name"))
            name, total = where.get(key, (str(row.get("location_name") or key or "?"), 0.0))
            where[key] = (name, total + float(row["amount"]))
    return where


def _removed_from(
    before: dict[object, tuple[str, float]], after: dict[object, tuple[str, float]]
) -> str:
    """Sentence naming the locations an inventory decrease took stock from (may be empty)."""
    lost = []
    for key, (name, amount) in before.items():
        taken = amount - after.get(key, (name, 0.0))[1]
        if taken > _AMOUNT_EPSILON and tidy_amount(taken):
            lost.append(f"{name} {format_amount(taken)}")
    if not lost:
        return ""
    text = " Stock removed from: " + ", ".join(lost) + "."
    if len(before) > 1:
        text += (
            " Grocy chose these units itself (those at the product's default consume location "
            "first, if it has one, then opened ones, then the earliest best-before date, then the "
            "earliest purchase date); to take stock from a specific location use stock_consume "
            "with from_location."
        )
    return text


async def stock_inventory_outcome(
    client: GrocyClient,
    product: str,
    new_amount: float,
    opened_amount: float | None = None,
    price: float | None = None,
    best_before_date: str | None = None,
    location_id: int | None = None,
    location: str | None = None,
    purchased_date: str | None = None,
    shopping_location_id: int | None = None,
    shopping_location: str | None = None,
    note: str | None = None,
) -> StockOutcome:
    """Set the stock amount via inventory and report the opened/unopened split.

    When the amount goes down Grocy decides which units go: those at the product's default
    consume location first, if it has one, then opened ones, then the earliest best-before
    date, then the earliest purchase date; the result names the locations that lost stock.
    With ``opened_amount`` the missing units are opened afterwards so the result matches the
    physical count. Grocy cannot un-open units. ``ok`` is False (and ``partial`` True, since
    the total was still adjusted) when the requested ``opened_amount`` could not be reached.

    The booking details apply only to the stock Grocy adds when the amount goes up; when it
    goes down or stays the same they are not used, and the result says so.

    The amounts are net, also for a product with tare weight handling: Grocy is sent
    ``new_amount`` plus the tare weight, which it reads as gross. Grocy cannot open such a
    product, so an ``opened_amount`` above 0 is refused for it before anything is written.

    Args:
        client: Grocy client.
        product: Product name or numeric ID.
        new_amount: The corrected total stock quantity.
        opened_amount: Number of units that should be opened, from 0 to ``new_amount``.
        price: Price per stock unit of the stock the inventory adds.
        best_before_date: Best-before date of the stock the inventory adds, as YYYY-MM-DD.
        location_id: Location ID for the stock the inventory adds.
        location: Location name or numeric ID, as an alternative to ``location_id``.
        purchased_date: Purchase date of the stock the inventory adds, as YYYY-MM-DD.
        shopping_location_id: Store (shopping location) ID of the stock the inventory adds.
        shopping_location: Store name or numeric ID, as an alternative to
            ``shopping_location_id``.
        note: Note stored on the stock entry the inventory adds; a blank one is left out.
    """
    if not (math.isfinite(new_amount) and new_amount >= 0):
        raise GrocyValidationError("new_amount must be a finite number that is not negative.")
    if opened_amount is not None and not (
        math.isfinite(opened_amount) and 0 <= opened_amount <= new_amount
    ):
        raise GrocyValidationError("opened_amount must be between 0 and new_amount.")
    _check_booking_details(
        price,
        location,
        location_id,
        shopping_location,
        shopping_location_id,
        best_before_date=best_before_date,
        purchased_date=purchased_date,
    )

    product_id = await resolve_product(client, product)
    location_id, shopping_location_id = await _booking_ids(
        client, location, location_id, shopping_location, shopping_location_id
    )
    details = {
        k: v
        for k, v in (
            ("price", price),
            ("best_before_date", best_before_date),
            ("location_id", location_id),
            ("purchased_date", purchased_date),
            ("shopping_location_id", shopping_location_id),
            ("note", (note or "").strip() or None),
        )
        if v is not None
    }
    # Serialise the read/adjust/open sequence per product, so overlapping calls in this server
    # cannot both read the same opened count and each open the missing units.
    async with _product_lock(product_id):
        done: list[str] = []  # writes that really happened, so a later failure can say so
        try:
            info = await client.get_stock_product(product_id)
            tare = tare_weight(info)
            if tare is not None and opened_amount:
                raise GrocyValidationError(
                    f"Grocy cannot open products with tare weight handling, so '{product}' "
                    "takes no opened_amount above 0."
                )
            total, _, _ = split_amounts(info)
            if new_amount > total + _AMOUNT_EPSILON:
                require_own_stock(info.get("product") or {})
            removed = ""
            unused = ""
            if details and new_amount < total + _AMOUNT_EPSILON:
                # Grocy books a decrease as a consume, which keeps each unit's own details
                names = [_DETAIL_NAMES[k] for k in details]
                listed = (
                    names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
                )
                unused = (
                    f" The {listed} given {'was' if len(names) == 1 else 'were'} not used: "
                    f"{'it applies' if len(names) == 1 else 'they apply'} only to stock an "
                    "inventory adds."
                )
            if abs(total - new_amount) > _AMOUNT_EPSILON:
                # Where the stock sits before a decrease, to report afterwards what was taken
                before = (
                    await _stock_by_location_id(client, product_id) if new_amount < total else {}
                )
                # Grocy rejects an inventory that equals the current amount, so skip it then
                # Grocy reads the amount of a product with tare weight handling as gross
                await client.inventory_stock(product_id, new_amount + (tare or 0), **details)
                done.append(f"stock set to {format_amount(new_amount)}")
                if before:
                    removed = _removed_from(before, await _stock_by_location_id(client, product_id))
            total, opened, unopened = split_amounts(await client.get_stock_product(product_id))

            shortfall = ""
            if opened_amount is not None and opened < opened_amount - _AMOUNT_EPSILON:
                missing = format_amount(opened_amount - opened)
                opened_before = opened
                failure = ""
                failed_with: type[GrocyError] = GrocyError
                try:
                    await client.open_stock(product_id, opened_amount - opened)
                    done.append(f"{missing} opened")
                except (GrocyValidationError, GrocyServerError) as error:
                    failure = f"Grocy failed: {error}"
                    failed_with = type(error)
                    shortfall = (
                        f" The inventory was applied, but opening {missing} more to reach "
                        f"{format_amount(opened_amount)} opened failed: {error}"
                        if done
                        else f" Opening {missing} more to reach "
                        f"{format_amount(opened_amount)} opened failed: {error}"
                    )
                try:
                    total, opened, unopened = split_amounts(
                        await client.get_stock_product(product_id)
                    )
                except GrocyError as error:
                    if not failure:
                        raise
                    raise failed_with(
                        f"{failure} Whether it opened some of the {missing} all the same could not "
                        "be checked; see stock_info before trying again."
                    ) from error
                if shortfall and opened > opened_before + _AMOUNT_EPSILON:
                    # Grocy opened these before it failed
                    more = format_amount(opened - opened_before)
                    done.append(f"{more} opened")
                    shortfall = f" Of the {missing} to open, {more} were opened before {failure}"
            if opened_amount is not None and opened > opened_amount + _AMOUNT_EPSILON:
                shortfall += (
                    f" {format_amount(opened)} are open but {format_amount(opened_amount)} were "
                    "requested; Grocy cannot un-open units."
                )
            elif (
                opened_amount is not None
                and opened < opened_amount - _AMOUNT_EPSILON
                and not shortfall
            ):
                shortfall = (
                    f" Only {format_amount(opened)} of the requested "
                    f"{format_amount(opened_amount)} are opened."
                )
        except GrocyError as error:
            if not done:
                raise  # nothing was written, or the error itself says that it may have been
            return StockOutcome(
                ok=False,
                message=(
                    f"Inventory for '{product}' was only partly applied: {', '.join(done)}, but "
                    f"a later step failed ({error}). Check the result with "
                    "stock_info."
                ),
                partial=True,
            )

    adjusted = any(item.startswith("stock set") for item in done)
    return StockOutcome(
        ok=not shortfall,
        message=(
            f"{'Inventory updated' if adjusted else 'No inventory change needed'}: "
            f"'{product}' at {new_amount} "
            f"(unopened {format_amount(unopened)}, opened {format_amount(opened)})."
            f"{removed}{unused}{shortfall}"
        ),
        # partial: something was really written even though the request was not met in full
        partial=bool(shortfall) and bool(done),
    )


async def stock_inventory(
    client: GrocyClient,
    product: str,
    new_amount: float,
    opened_amount: float | None = None,
    price: float | None = None,
    best_before_date: str | None = None,
    location_id: int | None = None,
    location: str | None = None,
    purchased_date: str | None = None,
    shopping_location_id: int | None = None,
    shopping_location: str | None = None,
    note: str | None = None,
) -> str:
    """Set the stock amount for a product via inventory and report the opened/unopened split.

    Takes the arguments of ``stock_inventory_outcome`` and returns its message.

    Raises:
        GrocyValidationError: The inventory was refused, or only partly carried out: the
            requested ``opened_amount`` was not reached or a step after the first write failed.
            The message then says what was written.
    """
    outcome = await stock_inventory_outcome(
        client,
        product,
        new_amount,
        opened_amount,
        price=price,
        best_before_date=best_before_date,
        location_id=location_id,
        location=location,
        purchased_date=purchased_date,
        shopping_location_id=shopping_location_id,
        shopping_location=shopping_location,
        note=note,
    )
    if not outcome.ok:
        raise GrocyValidationError(outcome.message)
    return outcome.message


async def stock_open_outcome(
    client: GrocyClient, product: str, amount: float = 1.0
) -> StockOutcome:
    """Mark stock as opened; ``ok`` is False when there is not enough unopened stock.

    ``ok`` is also False, with nothing sent to Grocy, for a product with tare weight handling,
    which Grocy cannot open.
    """
    product_id = await resolve_product(client, product)
    # Opening rewrites entries, so it shares the per-product lock with consume, transfer,
    # inventory and entry edits.
    async with _product_lock(product_id):
        info = await client.get_stock_product(product_id)
        name = (info.get("product") or {}).get("name", f"Product {product_id}")
        _, opened, unopened = split_amounts(info)

        if tare_weight(info) is not None:
            return StockOutcome(
                False,
                f"Cannot open '{name}': Grocy cannot open products with tare weight handling. "
                "stock_edit_entry with open marks a stock entry opened.",
            )

        if unopened < amount - _AMOUNT_EPSILON:
            return StockOutcome(
                False,
                f"Cannot open {format_amount(amount)} of '{name}': unopened amount is "
                f"{format_amount(unopened)} (already opened: {format_amount(opened)}). "
                "Add stock first, or consume the opened amount.",
            )

        try:
            await client.open_stock(product_id, amount)
        except (GrocyValidationError, GrocyServerError) as error:
            # Grocy saves the opening before it moves the units to the default consume location
            # (`move_on_open`), and entry by entry, so an error does not mean nothing was opened
            try:
                now = split_amounts(await client.get_stock_product(product_id))[1]
            except GrocyError:
                raise type(error)(
                    f"{error} Whether Grocy opened some of '{name}' all the same could not be "
                    "checked; see stock_info before trying again."
                ) from error
            if now > opened + _AMOUNT_EPSILON:
                return StockOutcome(
                    False,
                    f"Opened {format_amount(now - opened)} of '{name}', but Grocy then failed: "
                    f"{error} Do not open that amount again; stock_info shows the stock.",
                    partial=True,
                )
            if isinstance(error, GrocyServerError):
                raise
            return StockOutcome(
                False,
                f"Grocy refused to open {format_amount(amount)} of '{name}' "
                f"(unopened: {format_amount(unopened)}, opened: {format_amount(opened)}): {error}",
            )
        return StockOutcome(True, f"Opened {amount} of '{product}'.")


async def stock_open(client: GrocyClient, product: str, amount: float = 1.0) -> str:
    """Mark stock as opened for a product.

    Raises:
        GrocyValidationError: There is not enough unopened stock, the product has tare weight
            handling (Grocy is not asked then), or Grocy failed; the message then says what was
            opened all the same.
    """
    outcome = await stock_open_outcome(client, product, amount)
    if not outcome.ok:
        raise GrocyValidationError(outcome.message)
    return outcome.message


async def stock_levels_data(
    client: GrocyClient,
    product_group: str | None = None,
    high_churn: bool | None = None,
    location: str | None = None,
) -> list[dict]:
    """Return every active product with its stock amount, including products at 0 stock.

    ``amount`` is the product's own stock; ``amount_aggregated`` also counts child products, so a
    parent whose children are in stock is not mistaken for out of stock.

    Args:
        client: Grocy client.
        product_group: Product group name or numeric ID to filter on.
        high_churn: When set, keep only products whose ``high_churn`` userfield matches.
        location: Location name or ID; keeps only products with stock there and adds
            ``amount_in_location``.
    """
    in_location: dict[int, float] | None = None
    if location is not None:
        location_id = await _existing_location_id(client, location)
        in_location = {}
        for row in await client.get_objects("stock_current_locations"):
            if row.get("location_id") == location_id:
                in_location[row["product_id"]] = in_location.get(row["product_id"], 0.0) + float(
                    row.get("amount") or 0
                )
        in_location = {pid: amt for pid, amt in in_location.items() if tidy_amount(amt)}
    products = await client.get_objects("products")
    stock = await client.get_stock()
    units = {u["id"]: u.get("name") for u in await client.get_objects("quantity_units")}
    locations = {loc["id"]: loc.get("name") for loc in await client.get_objects("locations")}

    amounts: dict[int, float] = {}
    aggregated: dict[int, float] = {}
    for row in stock:
        pid = row["product_id"]
        amount = float(row.get("amount") or 0)
        amounts[pid] = amounts.get(pid, 0.0) + amount
        aggregated[pid] = aggregated.get(pid, 0.0) + float(row.get("amount_aggregated") or amount)

    group_id: int | None = None
    if product_group is not None:
        if is_numeric_id(product_group):
            group_id = int(product_group)
        else:
            groups = await client.get_objects("product_groups")
            wanted = product_group.strip().lower()
            matches = [g for g in groups if (g.get("name") or "").strip().lower() == wanted]
            if not matches:
                names = ", ".join(g.get("name", "?") for g in groups)
                raise GrocyValidationError(
                    f"No product group named '{product_group}'. Available: {names}"
                )
            group_id = matches[0]["id"]

    result = []
    for product in products:
        if str(product.get("active", 1)) == "0":
            continue
        if group_id is not None and product.get("product_group_id") != group_id:
            continue
        if in_location is not None and product["id"] not in in_location:
            continue
        churn = is_truthy_value((product.get("userfields") or {}).get("high_churn"))
        if high_churn is not None and churn != high_churn:
            continue
        row = {
            "product_id": product["id"],
            "name": product.get("name"),
            "amount": tidy_amount(amounts.get(product["id"], 0.0)),
            "amount_aggregated": tidy_amount(aggregated.get(product["id"], 0.0)),
            "stock_unit": units.get(product.get("qu_id_stock")),
            "default_location": locations.get(product.get("location_id")),
            "product_group_id": product.get("product_group_id"),
            "high_churn": churn,
        }
        if in_location is not None:
            row["amount_in_location"] = tidy_amount(in_location[product["id"]])
        result.append(row)
    return result


async def _existing_location_id(client: GrocyClient, location: str) -> int:
    """Resolve a location name or ID and make sure it exists (IDs are not checked by resolve)."""
    location_id = await resolve_location(client, location)
    known = await client.get_objects("locations")
    if not any(loc.get("id") == location_id for loc in known):
        available = ", ".join(f"{loc.get('name')} ({loc.get('id')})" for loc in known) or "none"
        raise GrocyValidationError(f"Unknown location '{location}'. Available: {available}.")
    return location_id


async def stock_by_location_data(
    client: GrocyClient,
    location: str | None = None,
    freezer_only: bool = False,
) -> list[dict]:
    """Return the stock held at each location, with product names.

    Unlike the product's default location, this is where the stock actually is. Rows that round
    to zero (float residue) are left out.

    Args:
        client: Grocy client.
        location: Location name or numeric ID; all locations when omitted.
        freezer_only: Keep only freezer locations.
    """
    location_id = await _existing_location_id(client, location) if location is not None else None
    rows = await client.get_objects("stock_current_locations")
    products = {p["id"]: p for p in await client.get_objects("products")}
    units = {u["id"]: u.get("name") for u in await client.get_objects("quantity_units")}

    result = []
    for row in rows:
        amount = tidy_amount(row.get("amount"))
        if not amount:
            continue
        if location_id is not None and row.get("location_id") != location_id:
            continue
        is_freezer = bool(int(row.get("location_is_freezer") or 0))
        if freezer_only and not is_freezer:
            continue
        product = products.get(row.get("product_id"), {})
        result.append(
            {
                "product_id": row.get("product_id"),
                "name": product.get("name", f"Product {row.get('product_id')}"),
                "amount": amount,
                "stock_unit": units.get(product.get("qu_id_stock")),
                "location": row.get("location_name"),
                "is_freezer": is_freezer,
            }
        )
    result.sort(key=lambda r: ((r["location"] or ""), (r["name"] or "").lower()))
    return result


async def stock_search_data(
    client: GrocyClient, query: str, include_userfields: bool = False
) -> list[dict]:
    """Products whose name or barcode holds the query, ignoring case, as Grocy stores them.

    With `include_userfields`, also the products whose userfield text holds it; every product
    whose userfields match lists them in `matched_userfields`.
    """
    products = await client.get_objects("products")
    query_lower = query.lower()
    matches = [p for p in products if query_lower in p.get("name", "").lower()]
    matched_ids = {p["id"] for p in matches}  # constant-time membership, however many match

    barcodes = await client.get_objects("product_barcodes")
    barcode_ids = {b["product_id"] for b in barcodes if query_lower in b.get("barcode", "").lower()}
    for p in products:
        if p["id"] in barcode_ids and p["id"] not in matched_ids:
            matches.append(p)
            matched_ids.add(p["id"])

    via: dict[int, list[str]] = {}
    if include_userfields:
        for p in products:
            fields = [
                name
                for name, value in (p.get("userfields") or {}).items()
                if userfield_contains(value, query)
            ]
            if fields:
                via[p["id"]] = fields
                if p["id"] not in matched_ids:
                    matches.append(p)
                    matched_ids.add(p["id"])

    return [{**p, "matched_userfields": via[p["id"]]} if p["id"] in via else p for p in matches]


async def stock_search(client: GrocyClient, query: str, include_userfields: bool = False) -> str:
    """Search for products by name or barcode, optionally also in their userfield text."""
    matches = await stock_search_data(client, query, include_userfields)
    if not matches:
        return f"No products found matching '{query}'."

    lines = [f"Products matching '{query}':"]
    for p in matches:
        fields = p.get("matched_userfields")
        suffix = f" (userfield: {', '.join(fields)})" if fields else ""
        lines.append(f"  [{p['id']}] {p.get('name', '?')}{suffix}")
    return "\n".join(lines)


async def stock_barcode(client: GrocyClient, barcode: str) -> str:
    """Look up stock information by barcode."""
    info = await client.get_stock_by_barcode(barcode)
    product = info.get("product") or {}
    name = product.get("name", f"Barcode {barcode}")
    if not is_truthy_value(info.get("has_childs")) or "id" not in product:
        amount = info.get("stock_amount", 0)
        return f"Barcode {barcode}: {name} — {amount} in stock."
    total = format_amount(split_amounts(info, with_children=True)[0])
    own = format_amount(split_amounts(info)[0])
    unit = (info.get("quantity_unit_stock") or {}).get("name", "")
    children = await child_stock(client, info)
    amount = f"{total} {unit}".rstrip()
    lines = [
        f"Barcode {barcode}: {name} — {amount} in stock with its child products ({own} of its own)."
    ]
    if children.lines:
        lines += _children_lines(children, unit)
    return "\n".join(lines)


async def stock_entries_data(
    client: GrocyClient, product: str, location: str | None = None
) -> list[dict]:
    """Return a product's individual stock entries, with the entry IDs the edit tool needs."""
    product_id = await resolve_product(client, product)
    location_id = await _existing_location_id(client, location) if location is not None else None
    names = {loc["id"]: loc.get("name") for loc in await client.get_objects("locations")}
    result = []
    for entry in await client.get_stock_entries(product_id):
        if location_id is not None and entry.get("location_id") != location_id:
            continue
        result.append(
            {
                "entry_id": entry.get("id"),
                "amount": tidy_amount(entry.get("amount")),
                "opened": bool(int(entry.get("open") or 0)),
                "best_before_date": entry.get("best_before_date"),
                "purchased_date": entry.get("purchased_date"),
                "price": entry.get("price"),
                "location": names.get(entry.get("location_id")),
                "shopping_location_id": entry.get("shopping_location_id"),
                "note": entry.get("note") or None,
            }
        )
    return result


async def stock_edit_entry(
    client: GrocyClient,
    entry_id: int,
    amount: float | None = None,
    best_before_date: str | None = None,
    price: float | None = None,
    purchased_date: str | None = None,
    location: str | None = None,
    open: bool | None = None,
) -> str:
    """Correct one stock entry (this rewrites history; confirm with the user first).

    Only the fields given are changed. Grocy requires the full entry, so the current values are
    read first and sent back with the changes applied.
    """
    if (
        all(v is None for v in (amount, best_before_date, price, purchased_date, location, open))
        or entry_id is None
    ):
        raise GrocyValidationError("Give at least one field to change.")
    if amount is not None and not (math.isfinite(amount) and amount > 0):
        raise GrocyValidationError(
            "amount must be greater than 0 (use stock_consume to remove stock)."
        )
    if price is not None and not (math.isfinite(price) and price >= 0):
        raise GrocyValidationError("price must be a finite number that is not negative.")
    for field, value in (
        ("best_before_date", best_before_date),
        ("purchased_date", purchased_date),
    ):
        if value is not None and not is_iso_date(value):
            raise GrocyValidationError(f"{field} must be formatted as YYYY-MM-DD.")

    # Hold the product lock across read, merge and write (and re-read under it): each PUT carries
    # values from its own read, so an overlapping edit or consume would otherwise be undone.
    product_id = (await client.get_stock_entry(entry_id))["product_id"]
    async with _product_lock(product_id):
        current = await client.get_stock_entry(entry_id)
        changes = {
            "amount": amount,
            "best_before_date": best_before_date,
            "price": price,
            "purchased_date": purchased_date,
            "open": None if open is None else int(open),
        }
        if location is not None:
            changes["location_id"] = await _existing_location_id(client, location)
        changes = {k: v for k, v in changes.items() if v is not None}

        # Grocy writes back every field it is sent and clears the ones it is not, so everything
        # the entry has (including its note) is sent again.
        keep = (
            "amount",
            "best_before_date",
            "purchased_date",
            "price",
            "location_id",
            "open",
            "note",
            "shopping_location_id",
        )
        payload = {k: current[k] for k in keep if current.get(k) is not None}
        payload.update(changes)
        # The product lock only coordinates the tools of this server. Something else (a recipe
        # consumption, the Grocy UI, another client) may still have changed the entry since it
        # was read, and the PUT would write the stale values back; check just before writing.
        if await client.get_stock_entry(entry_id) != current:
            raise GrocyValidationError(
                f"Stock entry {entry_id} changed while it was being edited (by another tool or "
                "in Grocy), so nothing was written. List the entries again with "
                "stock_entries and repeat the edit."
            )
        await client.update_stock_entry(entry_id, payload)

    def show(value: object) -> str:
        return format_amount(value) if isinstance(value, float) else str(value)

    diffs = [
        f"{k} {show(current.get(k))} -> {show(v)}"
        for k, v in changes.items()
        if current.get(k) != v
    ]
    detail = "; ".join(diffs) if diffs else "no change"
    return f"Updated stock entry {entry_id}: {detail}."


# Why the undo of an add can remove another amount than was booked, and what to do about it
_WHOLE_ENTRY_UNDONE = (
    "it keeps stock added with the same details as one entry, and the undo removes what is left "
    "of that entry (opening a part makes the rest an entry of its own). Compare stock_info with "
    "what is really there, and correct the amount with stock_inventory."
)


def _adds_stock(booking: dict) -> bool:
    """Whether the undo of this `stock_log` row deletes a stock entry."""
    kind, amount = booking.get("transaction_type"), float(booking.get("amount") or 0)
    return kind in ("purchase", "inventory-correction") and amount > 0


# The bookings whose undo puts stock back at a location, or opened stock back as unopened
_PLACED = ("transfer_from", "transfer_to", "product-opened")


def _place(entry: dict) -> tuple[int, bool]:
    """The location ID of this `stock` row, and whether it is opened."""
    return entry["location_id"], is_truthy_value(entry.get("open"))


def _by_place(entries: list[dict]) -> defaultdict[tuple[int, bool], float]:
    """The amount in these `stock` rows by location ID and whether it is opened."""
    amounts: defaultdict[tuple[int, bool], float] = defaultdict(float)
    for entry in entries:
        amounts[_place(entry)] += float(entry["amount"])
    return amounts


def _should_be(before: list[dict], undone: list[dict]) -> defaultdict[tuple[int, bool], float]:
    """What the stock rows `before` hold, by place, once these bookings of theirs are undone."""
    amounts = _by_place(before)
    taken: dict[bool, float] = {}  # by the undo of the last row, by opened state
    for row in sorted(undone, key=lambda row: row["id"], reverse=True):
        location, left = row["location_id"], float(row["amount"])
        if row["transaction_type"] == "transfer_from":  # comes right after its transfer_to
            for opened, amount in taken.items():
                amounts[location, opened] += amount
            continue
        # Since the booking a part can be consumed, and what was moved can be opened. Grocy also
        # leaves an opened date on what it put back unopened.
        opening = row["transaction_type"] == "product-opened"
        was_opened = bool(row.get("opened_date"))
        for opened in (True,) if opening else (was_opened, not was_opened):
            taken[opened] = min(left, max(amounts[location, opened], 0.0))
            amounts[location, opened] -= taken[opened]
            left -= taken[opened]
        if opening:
            amounts[location, False] += taken[True]
    return amounts


async def _after_undo(client: GrocyClient, undone: list[dict], before: list[dict]) -> list[str]:
    """What the undo of these `stock_log` rows did not bring back as it was.

    Grocy undoes the transfer of a whole stock entry by making a new one, without the location,
    which its database then puts at the product's default location, and without the opened state.
    It looks for the entry to change by its `stock_id`, which parts of one entry share, so it can
    also take an opened part for an unopened one. So the entries are compared with what the
    bookings make of `before`, the `stock` rows of the products before the undo.

    To be called under the locks of the products. The undo is done by then, so a read that fails
    is no error.
    """
    try:
        if len(undone) == 1 and undone[0].get("transaction_type") in _PLACED[:2]:
            # Grocy undid the other booking of the transfer together with it
            pair = f"correlation_id={undone[0].get('correlation_id')}"
            undone = await client.get_objects("stock_log", pair)
        groups: dict[str, list[dict]] = {}
        for row in undone:
            if row.get("transaction_type") in _PLACED:
                groups.setdefault(row["stock_id"], []).append(row)
        if not groups:
            return []
        entries = []
        for product_id in {row["product_id"] for rows in groups.values() for row in rows}:
            entries += await client.get_objects("stock", f"product_id={product_id}")
        names = {loc["id"]: loc["name"] for loc in await client.get_objects("locations")}
    except GrocyError as error:
        return [
            (
                f"Where the stock is now could not be checked ({error}). Grocy can bring it back "
                "at another location or leave it opened: compare stock_entries with the location "
                "of the booking in stock_journal."
            )
        ]

    def stock_at(amount: float, place: tuple[int, bool]) -> str:
        location, opened = place
        return (
            f"{format_amount(amount)} {'opened' if opened else 'unopened'} at "
            f"'{names.get(location, '?')}' (ID {location})"
        )

    notes = []
    for stock_id, bookings in groups.items():
        now = [entry for entry in entries if entry["stock_id"] == stock_id]
        should_be = _should_be([row for row in before if row["stock_id"] == stock_id], bookings)
        actual = _by_place(now)
        wrong = any(
            abs(should_be[place] - actual[place]) > _AMOUNT_EPSILON
            for place in {*should_be, *actual}
        )
        if not wrong:
            continue
        there_is = (
            ", ".join(
                f"stock entry {entry['id']} with " + stock_at(float(entry["amount"]), _place(entry))
                for entry in now
            )
            or "nothing left of it"
        )
        wanted = ", ".join(
            stock_at(amount, place)
            for place, amount in should_be.items()
            if abs(amount) > _AMOUNT_EPSILON
        )
        note = (
            "Grocy did not bring all back as it was. By the bookings undone there should be "
            f"{wanted or 'nothing'}, but there is {there_is}. stock_edit_entry sets the amount, "
            "location and opened state of an entry."
        )
        if any(float(entry["amount"]) < -_AMOUNT_EPSILON for entry in now):
            note += (
                " An amount is negative usually because stock was taken or opened there since the "
                "transfer; the total of the product is right."
            )
        notes.append(note)
    return notes


async def _undo_transaction(client: GrocyClient, booking: dict) -> str:
    """Undo every booking of the transaction that `booking`, a `stock_log` row, belongs to.

    Grocy undoes them newest first and one by one, and stops at the first it cannot undo, so after
    an error the bookings are read again to say which were undone. A transaction can hold several
    products; their locks are taken in the order of the IDs, so that two calls cannot each wait
    for the other.
    """
    booking_id = booking["id"]
    if not booking.get("transaction_id"):
        raise GrocyValidationError(
            f"Nothing was undone: Grocy recorded no transaction for booking {booking_id}. Undo it "
            "without whole_transaction (--whole-transaction in the CLI)."
        )
    transaction = ("stock_log", f"transaction_id={booking['transaction_id']}")
    names = {p["id"]: p.get("name") for p in await client.get_objects("products")}
    products = {row["product_id"] for row in await client.get_objects(*transaction)}

    async with AsyncExitStack() as locks:
        for product_id in sorted(products):
            await locks.enter_async_context(_product_lock(product_id))
        rows = sorted(await client.get_objects(*transaction), key=lambda r: r["id"], reverse=True)
        before = [row for row in rows if is_truthy_value(row.get("undone"))]
        todo = [row for row in rows if row not in before]
        if not todo:
            raise GrocyValidationError(
                f"Nothing was undone: all bookings of the transaction of booking {booking_id} "
                "are undone already."
            )
        stock: list[dict] = []
        for product_id in {
            row["product_id"]
            for row in todo
            if _adds_stock(row) or row.get("transaction_type") in _PLACED
        }:
            stock += await client.get_objects("stock", f"product_id={product_id}")
        in_entry: dict[str, float] = {}
        for entry in stock:
            left = in_entry.get(entry["stock_id"], 0)
            in_entry[entry["stock_id"]] = left + float(entry.get("amount") or 0)
        failure: GrocyValidationError | GrocyServerError | None = None
        undone = todo
        try:
            await client.undo_transaction(booking["transaction_id"])
        except (GrocyValidationError, GrocyServerError) as error:
            failure = error
            try:
                now = await client.get_objects(*transaction)
            except GrocyError:
                ids = ", ".join(str(row["id"]) for row in todo)
                raise type(error)(
                    f"{error} Which of the bookings {ids} were undone all the same could not be "
                    "checked; see stock_journal before trying again."
                ) from error
            done = {row["id"] for row in now if is_truthy_value(row.get("undone"))}
            undone = [row for row in todo if row["id"] in done]
        left_wrong = await _after_undo(client, undone, stock)

    def line(row: dict) -> str:
        name = names.get(row["product_id"]) or f"Product {row['product_id']}"
        amount = format_amount(float(row.get("amount") or 0))
        return f"  [{row['id']}] {name} — {row.get('transaction_type')} {amount}"

    listed, other_amount = [], False
    for row in undone:
        text = line(row)
        if _adds_stock(row):
            removed = in_entry.pop(row["stock_id"], 0)  # gone with the first undo of the entry
            if abs(removed - float(row["amount"])) > _AMOUNT_EPSILON:
                other_amount = True
                text += f" (Grocy removed {format_amount(removed)} from stock)"
        listed.append(text)
    notes = []
    if before:
        ids = ", ".join(str(row["id"]) for row in before)
        notes.append(f"Undone already before this: {ids}.")
    if other_amount:
        notes.append(f"Grocy removed another amount than booked where noted: {_WHOLE_ENTRY_UNDONE}")
    if any(row.get("recipe_id") for row in undone):
        notes.append(
            "If the recipe produces a product, its booking stands: Grocy books that apart and "
            "cannot undo it. Take the product out with stock_consume."
        )
    notes += left_wrong
    if failure is None:
        return "\n".join([f"Undid the transaction of booking {booking_id}:", *listed, *notes])

    missing = [row for row in todo if row not in undone]
    unsure = isinstance(failure, GrocyServerError)
    if not missing:
        lines = [f"All bookings of the transaction are undone, but Grocy failed: {failure}"]
        lines += ["Undone:", *listed]
    else:
        part = "only a part" if undone else "nothing"
        so_far = " so far" if unsure else ""
        lines = [f"Undid {part} of the transaction of booking {booking_id}{so_far}: {failure}"]
        if undone:
            lines += ["Undone:", *listed]
        lines += ["Not undone:", *map(line, missing)]
        if unsure:
            notes.append(
                "Grocy may still be undoing the rest; see stock_journal before trying again."
            )
        else:
            notes.append(
                f"Grocy stopped at booking {missing[0]['id']}. Once that can be undone, trying "
                "again undoes only the bookings not undone yet."
            )
    raise type(failure)("\n".join([*lines, *notes])) from failure


async def stock_undo(client: GrocyClient, booking_id: int, whole_transaction: bool = False) -> str:
    """Reverse a stock booking (a stock journal entry). This rewrites history.

    The booking's product is looked up first so the undo runs under the same per-product lock as
    consume, transfer, inventory, opening and entry edits; otherwise it could race with them.

    Grocy adds stock alike in every detail to the entry it has, under one `stock_id`, and the undo
    of either booking deletes that whole entry, or what is left of it. The answer says so when
    that is another amount than the booking's, and also when Grocy did not bring a transferred or
    opened entry back as it was.

    With `whole_transaction`, every booking that Grocy made in the same transaction is undone.
    """
    try:
        booking = await client.get_object("stock_log", booking_id)
    except GrocyNotFoundError as e:
        raise GrocyValidationError(
            f"Could not undo booking {booking_id}: it does not exist. "
            "Booking IDs are the numbers in brackets in stock_journal."
        ) from e
    if whole_transaction:
        return await _undo_transaction(client, booking)
    amount = float(booking.get("amount") or 0)
    adds = _adds_stock(booking)
    removed = amount
    before: list[dict] = []
    async with _product_lock(booking["product_id"]):
        if adds:
            entries = await client.get_objects("stock", f"stock_id={booking['stock_id']}")
            removed = sum(float(entry.get("amount") or 0) for entry in entries)
        elif booking.get("transaction_type") in _PLACED:
            before = await client.get_objects("stock", f"product_id={booking['product_id']}")
        try:
            await client.undo_booking(booking_id)
        except GrocyValidationError as e:
            raise GrocyValidationError(
                f"Could not undo booking {booking_id}: it may already be undone ({e})."
            ) from e
        left_wrong = await _after_undo(client, [booking], before)
    text = f"Undid booking {booking_id}."
    if abs(removed - amount) > _AMOUNT_EPSILON:
        text += (
            f" Grocy removed {format_amount(removed)} from stock, not the {format_amount(amount)} "
            f"of this booking: {_WHOLE_ENTRY_UNDONE}"
        )
    return "\n".join([text, *left_wrong])
