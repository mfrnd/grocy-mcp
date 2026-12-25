"""Core stock journal/history functions for Grocy."""

from __future__ import annotations

from collections import Counter

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.resolve import resolve_product
from grocy_mcp.core.utils import format_amount, tidy_amount


async def booking_place_names(
    client: GrocyClient, entries: list[dict]
) -> tuple[dict[int, str], dict[int, str]]:
    """Names of the locations and stores that journal entries refer to, by ID.

    Reads the locations and the stores once each, and only when an entry refers to one.

    Args:
        client: Grocy client.
        entries: `stock_log` rows.

    Returns:
        The location names and the store (shopping location) names, each keyed by ID.
    """
    names: list[dict[int, str]] = []
    for entity, field in (
        ("locations", "location_id"),
        ("shopping_locations", "shopping_location_id"),
    ):
        wanted = {int(e[field]) for e in entries if e.get(field) is not None}
        rows = await client.get_objects(entity) if wanted else []
        names.append({int(r["id"]): str(r["name"]) for r in rows if int(r["id"]) in wanted})
    return names[0], names[1]


def _place(entry: dict, locations: dict[int, str], stores: dict[int, str]) -> str:
    """The location, price and store of a booking, those of them Grocy recorded."""
    parts = []
    if entry.get("location_id") is not None:
        location_id = int(entry["location_id"])
        parts.append(locations.get(location_id, f"location {location_id}"))
    price = tidy_amount(entry.get("price"))
    if price is not None:
        parts.append(f"price {format_amount(price)} each")
    if entry.get("shopping_location_id") is not None:
        store_id = int(entry["shopping_location_id"])
        parts.append(f"store {stores.get(store_id, store_id)}")
    return f" — {', '.join(parts)}" if parts else ""


def newest_first(entries: list[dict]) -> list[dict]:
    """Sort journal entries newest first.

    Bookings made within the same second share a timestamp, and a reverse sort keeps equal items
    in the order Grocy returned them, so ties are broken by booking ID.

    Args:
        entries: `stock_log` rows.

    Returns:
        The rows as a new list, newest first.
    """
    return sorted(
        entries,
        key=lambda e: (e.get("row_created_timestamp") or "", int(e.get("id") or 0)),
        reverse=True,
    )


async def stock_journal(client: GrocyClient, product: str | None = None) -> str:
    """Return recent stock journal entries, optionally filtered by product."""
    entries = await client.get_objects("stock_log")
    if not entries:
        return "No stock journal entries found."

    # Build product name map
    products = await client.get_objects("products")
    product_map = {p["id"]: p.get("name", f"Product {p['id']}") for p in products}

    # Counted before the filter: the other bookings of a transaction can be of other products
    sizes = Counter(e.get("transaction_id") for e in entries)
    first: dict[str | None, int] = {}
    for entry in entries:
        key = entry.get("transaction_id")
        first[key] = min(entry["id"], first.get(key, entry["id"]))

    # Filter by product if specified
    if product is not None:
        product_id = await resolve_product(client, product)
        entries = [e for e in entries if e.get("product_id") == product_id]
        if not entries:
            return f"No stock journal entries found for '{product}'."

    # Float residue (e.g. 2.2e-16 from opening or transferring) is not a real movement
    visible = [e for e in entries if tidy_amount(e.get("amount")) != 0.0]
    hidden = len(entries) - len(visible)
    entries = newest_first(visible)[:50]
    locations, stores = await booking_place_names(client, entries)

    lines = ["Stock journal (most recent first):"]
    for entry in entries:
        prod_name = product_map.get(entry.get("product_id"), f"Product {entry.get('product_id')}")
        tidy = tidy_amount(entry.get("amount"))
        amount = format_amount(tidy) if tidy is not None else entry.get("amount", "?")
        txn_type = entry.get("transaction_type", "?")
        spoiled = " (spoiled)" if int(entry.get("spoiled") or 0) else ""
        undone = " (undone)" if int(entry.get("undone") or 0) else ""
        timestamp = entry.get("row_created_timestamp", "?")
        place = _place(entry, locations, stores)
        key = entry.get("transaction_id")
        together = (
            f" — transaction of booking {first[key]} ({sizes[key]} bookings)"
            if key and sizes[key] > 1
            else ""
        )
        lines.append(
            f"  [{entry.get('id', '?')}] {prod_name} — {txn_type} {amount}{spoiled}{undone}{place}"
            f" — {timestamp}{together}"
        )

    if hidden:
        lines.append(f"  ({hidden} zero-amount entr{'y' if hidden == 1 else 'ies'} hidden)")

    return "\n".join(lines)
