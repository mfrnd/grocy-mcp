"""Product reads, including userfields and one product's details, and product creation."""

from __future__ import annotations

import asyncio
import difflib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote_plus

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.descriptions import DescriptionFormat, description_from_grocy, with_description
from grocy_mcp.core.locks import keyed_lock, new_registry
from grocy_mcp.core.resolve import resolve_product
from grocy_mcp.core.utils import format_amount, format_due_date, tidy_amount
from grocy_mcp.exceptions import GrocyError, GrocyServerError, GrocyValidationError

_USERFIELDS_PREFIX = "userfields."

_create_locks = new_registry()


def is_empty_value(value: Any) -> bool:
    """Return True for values Grocy treats as an unset userfield."""
    return value is None or (isinstance(value, str) and not value.strip())


def is_truthy_value(value: Any) -> bool:
    """Return True for checkbox-style userfield values such as 1, "1" or "true"."""
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return bool(value)


def userfield_tokens(value: Any) -> list[str]:
    """Split a comma-separated userfield value into trimmed, lower-cased tokens."""
    # Only None is "no value": a numeric 0 (or False) is a real userfield value
    return [
        t.strip().lower() for t in ("" if value is None else str(value)).split(",") if t.strip()
    ]


def userfield_contains(value: Any, needle: str) -> bool:
    """Case-insensitive substring match, also against the URL-decoded value (query=hakket%20...)."""
    if value is None:
        return False
    # Decode before lowercasing: %C3%98 decodes to "Ø", which only lowercases once it is decoded.
    raw = str(value)
    needle = needle.strip().lower()
    return bool(needle) and (needle in raw.lower() or needle in unquote_plus(raw).lower())


def _select_fields(product: dict, fields: list[str]) -> dict:
    selected: dict[str, Any] = {}
    userfields = product.get("userfields") or {}
    for field in fields:
        if field == "userfields":
            selected["userfields"] = userfields
        elif field.startswith(_USERFIELDS_PREFIX):
            key = field[len(_USERFIELDS_PREFIX) :]
            selected.setdefault("userfields", {})[key] = userfields.get(key)
        elif field in product:
            selected[field] = product[field]
    return selected


async def product_list_data(
    client: GrocyClient,
    fields: list[str] | None = None,
    userfields_set: list[str] | None = None,
    userfields_match: dict[str, str] | None = None,
    userfields_contains: dict[str, str] | None = None,
) -> list[dict]:
    """Return every product as full JSON with its ``userfields`` object.

    Uses a single bulk request: Grocy attaches the userfield values to each object returned
    by ``GET /objects/products``.

    Args:
        client: Grocy client.
        fields: Keys to keep, e.g. ``["id", "name", "userfields.bilkatogo_ids"]``. All keys when
            omitted.
        userfields_set: Userfield names that must be non-empty for a product to be included.
        userfields_match: ``{"bilkatogo_ids": "19753"}``; the value must equal one of the
            comma-separated tokens of the userfield (whitespace trimmed, case-insensitive), so
            ``19753`` does not match ``119753``.
        userfields_contains: ``{"ai_notes": "hakket"}``; case-insensitive substring match, also
            against the URL-decoded value.
    """
    if fields is not None and not all(isinstance(f, str) and f for f in fields):
        raise GrocyValidationError("fields must be a list of non-empty strings.")
    if userfields_set is not None and not all(isinstance(f, str) and f for f in userfields_set):
        raise GrocyValidationError("userfields_set must be a list of userfield names.")

    for label, mapping in (
        ("userfields_match", userfields_match),
        ("userfields_contains", userfields_contains),
    ):
        if mapping is not None and not (
            isinstance(mapping, dict)
            and all(
                isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
                for k, v in mapping.items()
            )
        ):
            raise GrocyValidationError(
                f"{label} must map non-blank userfield names to non-empty text."
            )

    products = await client.get_objects("products")
    result = []
    for product in products:
        product = {**product, "userfields": product.get("userfields") or {}}
        if userfields_set and any(
            is_empty_value(product["userfields"].get(name)) for name in userfields_set
        ):
            continue
        userfields = product["userfields"]
        if userfields_match and not all(
            needle.strip().lower() in userfield_tokens(userfields.get(name))
            for name, needle in userfields_match.items()
        ):
            continue
        if userfields_contains and not all(
            userfield_contains(userfields.get(name), needle)
            for name, needle in userfields_contains.items()
        ):
            continue
        result.append(_select_fields(product, fields) if fields else product)
    return result


_WORD_MIN_RATIO = 0.75  # every word must resemble its counterpart at least this much
_WORDS_MEAN_RATIO = 0.87  # and the words must resemble their counterparts this much on average


def _nfc(text: str) -> str:
    """Canonical composed form: 'Pa\u0302te\u0301' and 'Pâté' are the same name."""
    return unicodedata.normalize("NFC", text)


def _words(name: str) -> list[str]:
    return re.findall(r"\w+", _nfc(name).casefold())


def _name_key(name: str) -> str:
    """Case-insensitive name with the words sorted, so word order and punctuation do not matter."""
    return " ".join(sorted(_words(name)))


_MAX_MATCHED_WORDS = 16  # bitmask states grow as 2**words; longer names use greedy pairing


def _word_ratio(x: str, y: str) -> float:
    """Symmetric word similarity: ``SequenceMatcher`` scores a transposition differently
    depending on argument order (``ppeper``/``pepper`` is 0.67 one way and 0.83 the other)."""
    return max(
        difflib.SequenceMatcher(None, x, y).ratio(),
        difflib.SequenceMatcher(None, y, x).ratio(),
    )


def _words_similar(a: list[str], b: list[str]) -> bool:
    """True when both names have the same number of words and each word has a close match.

    The words are paired one-to-one so that every pair meets the per-word minimum and the
    pairs meet the mean, whatever the word order: a typo is found wherever it sorts ("Minced
    veef" vs "Minced beef") and a reordered typo too ("Pepper, while whole" vs "Pepper, whole
    white"). The best pairing is found with a dynamic programme over the set of already used
    words of ``b`` (no factorial enumeration), and a word without any plausible counterpart
    ends the comparison at once, so unrelated names are cheap.
    """
    if len(a) != len(b) or not a:
        return False
    n = len(a)
    allowed: list[list[tuple[int, float]]] = []
    for word in a:
        row = []
        for j, other in enumerate(b):
            ratio = _word_ratio(word, other)
            if ratio >= _WORD_MIN_RATIO:
                row.append((j, ratio))
        if not row:
            return False
        allowed.append(row)

    if n > _MAX_MATCHED_WORDS:
        unused = set(range(n))
        total = 0.0
        for row in allowed:
            candidates = [(j, r) for j, r in row if j in unused]
            if not candidates:
                return False
            j, r = max(candidates, key=lambda pair: pair[1])
            unused.remove(j)
            total += r
        return total / n >= _WORDS_MEAN_RATIO

    best = {0: 0.0}  # used-word mask of b -> best score sum so far
    for row in allowed:
        following: dict[int, float] = {}
        for mask, total in best.items():
            for j, ratio in row:
                bit = 1 << j
                if not mask & bit and total + ratio > following.get(mask | bit, -1.0):
                    following[mask | bit] = total + ratio
        if not following:
            return False
        best = following
    return max(best.values()) / n >= _WORDS_MEAN_RATIO


def _plain_name(name: str) -> str:
    """Case-folded name with whitespace collapsed; unlike the word key it keeps every character,
    so names made only of symbols or emoji can still be compared."""
    return " ".join(_nfc(name).casefold().split())


def find_near_duplicates(name: str, products: list[dict]) -> list[dict]:
    """Return existing products whose name is the same, or nearly the same, as ``name``."""
    plain = _plain_name(name)
    key = _name_key(name)
    words = _words(name)
    found = []
    for product in products:
        other_name = product.get("name") or ""
        if not other_name.strip():
            continue
        if _plain_name(other_name) == plain or (key and _name_key(other_name) == key):
            reason = "same name (ignoring case and word order)"
        elif key and _words_similar(words, _words(other_name)):
            reason = "very similar name"
        else:
            continue
        found.append({"product_id": product["id"], "name": product.get("name"), "reason": reason})
    return found


def _resolve_known(items: list[dict], value: str | int, label: str) -> dict:
    """Find an item by ID or exact (case-insensitive) name; the error lists the valid values.

    IDs are searched first, like ``core/resolve.py``: an item that happens to be *named* "4"
    must not shadow the item whose ID is 4 (a stock unit cannot be changed once stock exists).
    """
    text = str(value).strip()
    for item in items:
        if str(item["id"]) == text:
            return item
    for item in items:
        if (item.get("name") or "").casefold() == text.casefold():
            return item
    valid = ", ".join(f"{i.get('name')} ({i['id']})" for i in items) or "none defined"
    raise GrocyValidationError(f"Unknown {label} '{text}'. Valid values: {valid}.")


async def product_create_data(
    client: GrocyClient,
    name: str,
    stock_unit: str | int,
    location: str | int,
    product_group: str | int | None = None,
    default_best_before_days: int | None = None,
    min_stock_amount: float | None = None,
    userfields: dict[str, Any] | None = None,
    force: bool = False,
) -> dict:
    """Create a complete product in one call, after validating and checking for duplicates.

    The stock unit cannot be changed once a product has had stock, so unit and location are
    required and must exist. Unless ``force`` is set, nothing is created when the same or a
    near-duplicate name already exists; the candidates are returned instead.
    """
    name = _nfc(" ".join((name or "").split()))
    if not name:
        raise GrocyValidationError("name must not be blank.")
    if default_best_before_days is not None and (
        not isinstance(default_best_before_days, int) or default_best_before_days < -1
    ):
        raise GrocyValidationError("default_best_before_days must be a whole number, or -1.")
    if min_stock_amount is not None and not (
        math.isfinite(min_stock_amount) and min_stock_amount >= 0
    ):
        raise GrocyValidationError("min_stock_amount must be a finite number, not negative.")
    if userfields is not None:
        if not (isinstance(userfields, dict) and all(isinstance(k, str) and k for k in userfields)):
            raise GrocyValidationError("userfields must map userfield names to values.")
        for field, value in userfields.items():
            if not (
                value is None
                or isinstance(value, (str, bool, int))
                or (isinstance(value, float) and math.isfinite(value))
            ):
                raise GrocyValidationError(
                    f"userfield '{field}' must be text, a boolean or a finite number."
                )

    unit = _resolve_known(await client.get_objects("quantity_units"), stock_unit, "stock unit")
    place = _resolve_known(await client.get_objects("locations"), location, "location")
    group = None
    if product_group is not None:
        group = _resolve_known(
            await client.get_objects("product_groups"), product_group, "product group"
        )

    data: dict[str, Any] = {
        "name": name,
        "location_id": place["id"],
        "qu_id_stock": unit["id"],
        "qu_id_purchase": unit["id"],
        "qu_id_consume": unit["id"],
        "qu_id_price": unit["id"],
    }
    if group is not None:
        data["product_group_id"] = group["id"]
    if default_best_before_days is not None:
        data["default_best_before_days"] = default_best_before_days
    if min_stock_amount is not None:
        data["min_stock_amount"] = min_stock_amount

    # Look-up and creation must not interleave with another creation on the same Grocy: each MCP
    # call has its own client, so the lock is shared per Grocy instance, not per client. It covers
    # this server process only; two server processes (or the Grocy UI) can still race.
    async with keyed_lock(_create_locks, str(getattr(client, "instance", ""))):
        if not force:
            duplicates = find_near_duplicates(name, await client.get_objects("products"))
            if duplicates:
                return {
                    "created": False,
                    "reason": "A product with the same or a very similar name already exists. "
                    "Use it, or pass force=true to create anyway.",
                    "duplicates": duplicates,
                }

        product_id = int(await client.create_object("products", data))

    result: dict[str, Any] = {
        "created": True,
        "product_id": product_id,
        "name": name,
        "stock_unit": unit["name"],
        "location": place["name"],
        "product_group": group["name"] if group else None,
    }
    # None means "not known": there is nothing to set (or to unset) on a new product
    to_set = {k: v for k, v in (userfields or {}).items() if v is not None}
    if to_set:
        try:
            await client.update_userfields("products", product_id, to_set)
            result["userfields_set"] = sorted(to_set)
        except GrocyError as error:
            result["warning"] = (
                f"Product {product_id} was created, but the userfields could not be saved or "
                f"confirmed ({error}). Check them with product_list and set them with "
                "entity_set_userfields."
            )
    return result


async def product_copy_data(client: GrocyClient, product: str, name: str | None = None) -> dict:
    """Copy a product's definition, optionally under a new name. Needs Grocy 4.7.1 or newer.

    Grocy copies the product's settings and its product-specific unit conversions and names the
    copy "Copy of <name>" in its own language; stock, barcodes and userfields are not copied.
    Copy and rename are two requests. `name` in the result is the one Grocy saved, or None when it
    could not be read again.

    Raises:
        GrocyValidationError: The name is blank, or the copy exists but could not be renamed; the
            message then gives its ID, so that it is renamed rather than copied a second time.
    """
    if name is not None:
        name = _nfc(" ".join(name.split()))
        if not name:
            raise GrocyValidationError("name must not be blank.")
    await client.require_version("4.7.1", "Copying a product")
    source_id = await resolve_product(client, product)
    copy_id = await client.copy_product(source_id)
    failed: GrocyError | None = None
    if name is not None:
        try:
            await client.update_object("products", copy_id, {"name": name})
        except GrocyError as error:
            failed = error
    # Also tells whether a rename without an answer was saved
    try:
        saved = (await client.get_object("products", copy_id)).get("name")
    except GrocyError:
        saved = None
    if failed is not None and saved != name:
        title = f"'{saved}' (ID {copy_id})" if saved is not None else f"ID {copy_id}"
        raise GrocyValidationError(
            f"Product {source_id} was copied to product {title}, but renaming it to '{name}' "
            f"failed or could not be confirmed: {failed} Rename it with entity_update; do not "
            "copy it again."
        ) from failed
    return {
        "copied": True,
        "source_id": source_id,
        "product_id": copy_id,
        "name": saved,
        "not_copied": "stock, barcodes and userfields",
    }


def is_reference_set(item_id: Any) -> bool:
    """Whether a reference field of Grocy's names an item: unset is null, or 0 in old rows."""
    return item_id not in (None, "", 0, "0")


def other_unit_note(unit: str) -> str:
    """The note on a parent's total when one of its child products has another stock unit.

    Args:
        unit: The parent product's stock unit.
    """
    return (
        f"  A child product in another unit counts in the total in {unit} only where a unit "
        "conversion applies to the child (the parent's own do not); without one, Grocy adds "
        "its amount as it is."
    )


def split_amounts(info: dict, with_children: bool = False) -> tuple[float, float, float]:
    """Return (total, opened, unopened) amounts from a stock product details response.

    The product's own stock, which is what consuming, opening and inventory change; with
    `with_children`, a parent product's stock together with that of its child products.
    """
    suffix = "_aggregated" if with_children else ""
    total = float(info.get(f"stock_amount{suffix}") or 0)
    opened = float(info.get(f"stock_amount_opened{suffix}") or 0)
    return total, opened, max(total - opened, 0.0)


@dataclass
class ChildStock:
    """The stock of a parent's active child products: a line each, due dates, units, value."""

    lines: list[str]
    due: list[str]
    other_unit: bool
    value: float = 0.0


async def child_stock(
    client: GrocyClient, parent: dict, children: list[dict] | None = None
) -> ChildStock:
    """The stock of each active child product of a parent, their due dates, units and value.

    Grocy gives a parent only the due date, the value and the stock locations of its own
    stock, so each child is read on its own, in its own stock unit. Inactive children are left
    out, as Grocy leaves them out of the parent's total (and refuses to give their stock).

    Args:
        client: Grocy client.
        parent: Grocy's stock details of the parent product.
        children: The parent's child product rows, when already read.
    """
    parent_unit = (parent.get("product") or {}).get("qu_id_stock")
    lines: list[str] = []
    due: list[str] = []
    other_unit, value = False, 0.0
    parent_id = (parent.get("product") or {}).get("id")
    if children is None:
        children = await client.get_objects("products", f"parent_product_id={parent_id}")
    active = [child for child in children if str(child.get("active", 1)) != "0"]
    infos = await asyncio.gather(*(client.get_stock_product(int(child["id"])) for child in active))
    for child, info in zip(active, infos, strict=True):
        if str(child.get("qu_id_stock")) != str(parent_unit):
            other_unit = True
        total, opened, _ = split_amounts(info)
        value += float(info.get("stock_value") or 0)
        unit = (info.get("quantity_unit_stock") or {}).get("name", "")
        text = f"{format_amount(total)} {unit}".rstrip()
        if opened:
            text += f" ({format_amount(opened)} opened)"
        if total and info.get("next_due_date"):
            due.append(str(info["next_due_date"])[:10])
            text += f", next best before {format_due_date(info['next_due_date'])}"
        lines.append(f"    [{child['id']}] {child.get('name', '?')}: {text}")
    return ChildStock(lines, due, other_unit, value)


def _named(names: dict[str, str], item_id: Any) -> dict | None:
    """``{"id", "name"}`` of a referenced item, None when nothing is referenced.

    The name is None when the item is not found, so a dangling reference still shows its ID.
    """
    if not is_reference_set(item_id):
        return None
    return {"id": item_id, "name": names.get(str(item_id))}


def _names(items: list[dict]) -> dict[str, str]:
    return {str(item["id"]): item.get("name") or "" for item in items if "id" in item}


async def _no_items() -> list[dict]:
    return []


_FLAGS = (
    "no_own_stock",
    "treat_opened_as_out_of_stock",
    "should_not_be_frozen",
    "cumulate_min_stock_amount_of_sub_products",
)
_BEST_BEFORE_DAYS = (
    "default_best_before_days",
    "default_best_before_days_after_open",
    "default_best_before_days_after_freezing",
    "default_best_before_days_after_thawing",
)
_STOCK_KEYS = (
    "stock_amount",
    "stock_amount_opened",
    "stock_value",
    "next_due_date",
    "last_purchased",
    "last_used",
)


def _stock_data(info: dict, children: ChildStock | None) -> dict:
    """The stock part of a product's details, from Grocy's stock details of the product.

    For a parent, `children` is the stock of its active child products: the amounts Grocy
    sums for the parent, and the due date and value that it gives of the parent's own stock
    only, are given with the children as well, under ``_aggregated``.
    """
    stock: dict[str, Any] = {key: info.get(key) for key in _STOCK_KEYS}
    stock["stock_value"] = tidy_amount(info.get("stock_value"))
    if children is not None:
        stock["stock_amount_aggregated"] = info.get("stock_amount_aggregated")
        stock["stock_amount_opened_aggregated"] = info.get("stock_amount_opened_aggregated")
        own_due = [str(info["next_due_date"])[:10]] if info.get("next_due_date") else []
        stock["next_due_date_aggregated"] = min(own_due + children.due, default=None)
        own_value = float(info.get("stock_value") or 0)
        stock["stock_value_aggregated"] = tidy_amount(own_value + children.value)
    factor = tidy_amount(info.get("qu_conversion_factor_price_to_stock"))
    for key in ("last_price", "avg_price"):
        price = tidy_amount(info.get(key))
        stock[key] = price
        stock[f"{key}_per_price_unit"] = (
            tidy_amount(price * factor) if price is not None and factor else None
        )
    return stock


async def product_details_data(
    client: GrocyClient, product: str, description_format: DescriptionFormat | None = None
) -> dict:
    """Return one product's settings, barcodes, unit conversions and stock.

    Each item the product refers to is given as ``{"id", "name"}``; the other settings keep
    Grocy's field names and values. ``stock`` holds the stock amounts, value, dates and
    prices, and is None for an inactive product, whose stock Grocy does not give. Grocy keeps
    prices per stock unit; the price per price unit is derived from them. The description is
    in `description_format`, Grocy's HTML without one.

    Args:
        client: Grocy client.
        product: Product name or ID.
        description_format: How the description is given: "plain", "markdown" or "html".
    """
    product_id = await resolve_product(client, product)
    record, units_list, barcodes, conversions, children = await asyncio.gather(
        client.get_object("products", product_id),
        client.get_objects("quantity_units"),
        client.get_objects("product_barcodes", f"product_id={product_id}"),
        client.get_objects("quantity_unit_conversions", f"product_id={product_id}"),
        client.get_objects("products", f"parent_product_id={product_id}"),
    )
    units = _names(units_list)
    active = is_truthy_value(record.get("active", 1))
    store_ids = [record.get("shopping_location_id")]
    store_ids += [barcode.get("shopping_location_id") for barcode in barcodes]
    parent_id = record.get("parent_product_id")

    async def stock_or_none() -> dict | None:
        return await client.get_stock_product(product_id) if active else None

    # An active product's stock details name its locations; an inactive one has none.
    info, location_list, store_list, group_list, parent_list = await asyncio.gather(
        stock_or_none(),
        _no_items() if active else client.get_objects("locations"),
        client.get_objects("shopping_locations")
        if any(map(is_reference_set, store_ids))
        else _no_items(),
        client.get_objects("product_groups")
        if is_reference_set(record.get("product_group_id"))
        else _no_items(),
        client.get_objects("products", f"id={parent_id}")
        if is_reference_set(parent_id)
        else _no_items(),
    )
    if info is not None:
        location_list = [
            item for item in (info.get("location"), info.get("default_consume_location")) if item
        ]
    locations, stores = _names(location_list), _names(store_list)

    data: dict[str, Any] = {
        "id": record.get("id", product_id),
        "name": record.get("name"),
        "active": active,
        "description": record.get("description"),
        "product_group": _named(_names(group_list), record.get("product_group_id")),
        "location": _named(locations, record.get("location_id")),
        "default_consume_location": _named(locations, record.get("default_consume_location_id")),
        "store": _named(stores, record.get("shopping_location_id")),
        "parent_product": _named(_names(parent_list), parent_id),
        "child_products": [
            {
                "id": child["id"],
                "name": child.get("name"),
                "active": is_truthy_value(child.get("active", 1)),
                "stock_unit": _named(units, child.get("qu_id_stock")),
                "due_type": child.get("due_type"),
            }
            for child in children
            if "id" in child
        ],
        "stock_unit": _named(units, record.get("qu_id_stock")),
        "purchase_unit": _named(units, record.get("qu_id_purchase")),
        "consume_unit": _named(units, record.get("qu_id_consume")),
        "price_unit": _named(units, record.get("qu_id_price")),
        "min_stock_amount": record.get("min_stock_amount"),
        "due_type": record.get("due_type"),
        **{key: record.get(key) for key in _BEST_BEFORE_DAYS},
        **{key: is_truthy_value(record.get(key)) for key in _FLAGS},
        "barcodes": [
            {
                "id": barcode.get("id"),
                "barcode": barcode.get("barcode"),
                "unit": _named(units, barcode.get("qu_id")),
                "amount": barcode.get("amount"),
                "store": _named(stores, barcode.get("shopping_location_id")),
                "note": barcode.get("note"),
            }
            for barcode in barcodes
        ],
        "unit_conversions": [
            {
                "id": conversion.get("id"),
                "from_unit": _named(units, conversion.get("from_qu_id")),
                "to_unit": _named(units, conversion.get("to_qu_id")),
                "factor": conversion.get("factor"),
            }
            for conversion in conversions
        ],
        "stock": None,
    }
    if info is not None:
        kids = None
        if is_truthy_value(info.get("has_childs")):
            kids = await child_stock(client, info, children)
        data["stock"] = _stock_data(info, kids)
    return with_description(data, description_format)


def _ref(ref: dict | None, empty: str = "none") -> str:
    """An item a product refers to, as ``[id] name``."""
    if ref is None:
        return empty
    return f"[{ref['id']}] {ref['name'] if ref.get('name') else '(not found)'}"


def _unit_name(ref: dict | None) -> str:
    if ref is None:
        return "none"
    return ref.get("name") or f"unit {ref['id']}"


_DUE_TODAY = "stock added without a date is due today"


def _days(value: Any, kind: str) -> str:
    """Default due days of `kind` as Grocy's API applies them.

    Stock added without a date is due after the base days, today with 0, never with -1; added
    straight into a freezer, after the freezing days instead (today with 0, never with -1).
    Opening and thawing change the due date only by a positive number of days, opening never
    to a later date than the stock had, and moving stock into a freezer by a positive number
    or -1.

    Args:
        value: The number of days Grocy keeps.
        kind: "base", "open", "freezing" or "thawing".
    """
    days = tidy_amount(value)
    if days is None:
        return "unknown"
    if days > 0 and kind == "open":
        # opening never moves the due date past the one the stock had
        return f"{format_amount(days)} days (never later than the date it had)"
    if days > 0:
        return f"{format_amount(days)} days"
    if kind == "base":
        return "never" if days == -1 else f"0 days ({_DUE_TODAY})"
    if kind == "freezing" and days == -1:
        return "never"
    if kind == "freezing" and days == 0:
        return (
            "unchanged on moving to a freezer; stock added straight into a freezer without a "
            "date is due today"
        )
    return "unchanged"


def _price(data: dict, key: str) -> str:
    stock = data["stock"]
    per_stock = stock.get(key)
    if per_stock is None:
        return "unknown"
    text = f"{format_amount(per_stock)} per {_unit_name(data['stock_unit'])}"
    per_price = stock.get(f"{key}_per_price_unit")
    price_unit = data.get("price_unit")
    if per_price is not None and price_unit and price_unit != data.get("stock_unit"):
        text = f"{format_amount(per_price)} per {_unit_name(price_unit)} ({text})"
    return text


def _amount(value: Any) -> str:
    return format_amount(tidy_amount(value) or 0)


def _barcode_line(barcode: dict) -> str:
    parts = []
    amount = tidy_amount(barcode.get("amount"))
    if amount is not None:
        parts.append(f"{format_amount(amount)} {_unit_name(barcode.get('unit'))}")
    elif barcode.get("unit"):
        parts.append(f"unit {_unit_name(barcode.get('unit'))}")
    if barcode.get("store"):
        parts.append(f"store {_ref(barcode['store'])}")
    if barcode.get("note"):
        parts.append(f"note: {barcode['note']}")
    details = f": {', '.join(parts)}" if parts else ""
    return f"    {barcode.get('barcode')}{details}"


def _conversion_line(conversion: dict) -> str:
    factor = tidy_amount(conversion.get("factor"))
    shown = format_amount(factor) if factor is not None else "?"
    return (
        f"    1 {_unit_name(conversion.get('from_unit'))} = {shown} "
        f"{_unit_name(conversion.get('to_unit'))}"
    )


_FLAG_TEXT = {
    "no_own_stock": "no stock of its own (only its child products hold stock)",
    "treat_opened_as_out_of_stock": "opened stock counts as out of stock for the minimum",
    "should_not_be_frozen": "should not be frozen",
    "cumulate_min_stock_amount_of_sub_products": (
        "its child products' min stock amounts count towards its own"
    ),
}


def _stock_lines(data: dict) -> list[str]:
    stock, unit = data["stock"], _unit_name(data["stock_unit"])
    due = "expiration" if str(data.get("due_type")) == "2" else "best before"
    if "stock_amount_aggregated" in stock:
        in_stock = (
            f"{_amount(stock['stock_amount_aggregated'])} {unit} with its child products "
            f"({_amount(stock['stock_amount'])} of its own)"
        )
        opened = _amount(stock["stock_amount_opened_aggregated"])
    else:
        in_stock = f"{_amount(stock['stock_amount'])} {unit}"
        opened = _amount(stock["stock_amount_opened"])
    lines = [f"  In stock: {in_stock}", f"  Opened: {opened}"]
    parent_unit = data["stock_unit"]
    if any(
        child["active"] and child["stock_unit"] != parent_unit for child in data["child_products"]
    ):
        lines.append(other_unit_note(unit))
    if "stock_amount_aggregated" in stock:
        # a child's date may be of the other due type than the parent's
        if any(
            child["active"] and str(child.get("due_type")) != str(data.get("due_type"))
            for child in data["child_products"]
        ):
            due = "due date"
        next_due = str(stock.get("next_due_date_aggregated") or "")[:10]
        value = (
            f"{_amount(stock['stock_value_aggregated'])} with its child products "
            f"({_amount(stock['stock_value'])} of its own)"
        )
    else:
        next_due = str(stock.get("next_due_date") or "")[:10]
        value = _amount(stock["stock_value"])
    lines += [
        f"  Next {due}: {format_due_date(next_due) if next_due else 'none'}",
        f"  Stock value: {value}",
        f"  Last price: {_price(data, 'last_price')}",
        f"  Average price: {_price(data, 'avg_price')}",
        f"  Last purchased: {str(stock['last_purchased'] or 'never')[:10]}",
        f"  Last used: {str(stock['last_used'] or 'never')[:10]}",
    ]
    return lines


async def product_details(
    client: GrocyClient, product: str, description_format: DescriptionFormat = "plain"
) -> str:
    """Return one product's settings, barcodes, unit conversions and stock as text.

    The description comes last, unindented and in `description_format`.

    Args:
        client: Grocy client.
        product: Product name or ID.
        description_format: How the description is shown: "plain", "markdown" or "html".
    """
    data = await product_details_data(client, product)
    stock_unit = _unit_name(data["stock_unit"])
    due = "expiration" if str(data.get("due_type")) == "2" else "best-before"
    flags = [text for key, text in _FLAG_TEXT.items() if data[key]]
    lines = [
        f"Product: {_ref(data)}",
        f"  Active: {'yes' if data['active'] else 'no'}",
        f"  Product group: {_ref(data['product_group'])}",
        f"  Default location: {_ref(data['location'])}",
        f"  Default consume location: {_ref(data['default_consume_location'])}",
        f"  Default store: {_ref(data['store'])}",
    ]
    if data["parent_product"]:
        lines.append(f"  Parent product: {_ref(data['parent_product'])}")
    lines += [
        (
            f"  Units: stock {stock_unit}, purchase {_unit_name(data['purchase_unit'])}, "
            f"consume {_unit_name(data['consume_unit'])}, "
            f"price {_unit_name(data['price_unit'])}"
        ),
        f"  Min stock amount: {_amount(data['min_stock_amount'])} {stock_unit}",
        f"  Default {due} days: {_days(data['default_best_before_days'], 'base')}",
        (
            f"  Default {due} days after opening: "
            f"{_days(data['default_best_before_days_after_open'], 'open')}"
        ),
        (
            f"  Default {due} days after freezing: "
            f"{_days(data['default_best_before_days_after_freezing'], 'freezing')}"
        ),
        (
            f"  Default {due} days after thawing: "
            f"{_days(data['default_best_before_days_after_thawing'], 'thawing')}"
        ),
        f"  Settings for stock, minimums and freezing: {'; '.join(flags) if flags else 'none'}",
    ]
    if data["stock"] is None:
        lines.append("  Stock, prices and dates: not given by Grocy for an inactive product")
    else:
        lines += _stock_lines(data)
    if data["barcodes"]:
        lines += ["  Barcodes:", *map(_barcode_line, data["barcodes"])]
    else:
        lines.append("  Barcodes: none")
    if data["unit_conversions"]:
        lines += [
            "  Unit conversions of this product:",
            *map(_conversion_line, data["unit_conversions"]),
        ]
    if data["child_products"]:
        lines.append("  Child products:")
        for child in data["child_products"]:
            state = "" if child["active"] else " (inactive)"
            lines.append(f"    {_ref(child)}{state}")
    description = description_from_grocy(data["description"], description_format)
    if description:
        lines += ["  Description:", description]
    return "\n".join(lines)


_LOOKUP_KEYS = (
    "name",
    "location_id",
    "qu_id_purchase",
    "qu_id_stock",
    "__qu_factor_purchase_to_stock",
    "__barcode",
    "__image_url",
)

_PRESET_PLUGINS = ("OpenFoodFactsBarcodeLookupPlugin", "DemoBarcodeLookupPlugin")
"""The plugins Grocy ships, which set the location and units from Grocy's presets."""


def _grocy_message(error: GrocyError) -> str:
    """Grocy's `error_message` out of an error for a 400, or the error's text."""
    body = str(error).removeprefix("Validation error: ")
    try:
        message = json.loads(body).get("error_message")
    except (ValueError, AttributeError):
        return body
    return message if isinstance(message, str) else body


async def product_barcode_lookup_data(client: GrocyClient, barcode: str) -> dict:
    """Ask Grocy's external barcode lookup plugin what it knows about a barcode.

    Grocy makes the request to the plugin's source on the internet, always with `add=false`, so
    no product is created. The plugin sets `location_id`, `qu_id_purchase` and `qu_id_stock`;
    they are returned under `set_by_plugin`, with their names. The plugins Grocy ships take them
    from the presets for new products in the user settings, or else the first location and
    quantity unit, which `grocy_presets` marks; a plugin of the user's own may take them from the
    item. Other product fields a plugin returns are kept in `fields`. Grocy does not look at its
    own products' barcodes for this.

    Raises:
        GrocyValidationError: The barcode is blank, holds "/" or is "." or "..", which Grocy's
            route cannot take, or Grocy has no lookup plugin configured, or none of that name.
        GrocyServerError: The plugin failed, for example as its site could not be reached.
    """
    if not barcode.strip():
        raise GrocyValidationError("barcode must not be blank.")
    if "/" in barcode or barcode in (".", ".."):
        raise GrocyValidationError(
            f"Barcode '{barcode}' cannot be looked up: Grocy's barcode lookup takes no '/' and "
            "no barcode '.' or '..'."
        )
    plugin = (await client.get_system_config()).get("STOCK_BARCODE_LOOKUP_PLUGIN")
    if plugin == "":
        raise GrocyValidationError(
            "Grocy has no barcode lookup plugin configured: set STOCK_BARCODE_LOOKUP_PLUGIN in "
            "Grocy's config.php, e.g. to OpenFoodFactsBarcodeLookupPlugin."
        )
    try:
        found = await client.get_external_barcode_lookup(barcode)
    except GrocyValidationError as e:
        message = _grocy_message(e)
        if re.fullmatch(r"Plugin .* was not found", message):
            raise GrocyValidationError(
                f"The barcode lookup plugin {plugin} set as STOCK_BARCODE_LOOKUP_PLUGIN in "
                "Grocy's config.php does not exist in Grocy: it is neither one of Grocy's "
                "plugins nor in its data/plugins folder."
            ) from e
        # Grocy answers 400 to any other exception of the plugin's, and the request itself was
        # fine
        name = f" {plugin}" if plugin else ""
        raise GrocyServerError(f"Grocy's barcode lookup plugin{name} failed: {message}") from e
    result: dict[str, Any] = {"barcode": barcode, "plugin": plugin or None, "found": bool(found)}
    if not found:
        return result
    locations = {loc["id"]: loc.get("name") for loc in await client.get_objects("locations")}
    units = {u["id"]: u.get("name") for u in await client.get_objects("quantity_units")}
    result["name"] = found.get("name")
    result["image_url"] = found.get("__image_url") or None
    if found.get("__barcode") not in (None, barcode):
        result["plugin_barcode"] = found["__barcode"]
    result["set_by_plugin"] = {
        "location_id": found.get("location_id"),
        "location": locations.get(found.get("location_id")),
        "qu_id_purchase": found.get("qu_id_purchase"),
        "qu_purchase": units.get(found.get("qu_id_purchase")),
        "qu_id_stock": found.get("qu_id_stock"),
        "qu_stock": units.get(found.get("qu_id_stock")),
        "qu_factor_purchase_to_stock": found.get("__qu_factor_purchase_to_stock"),
    }
    result["grocy_presets"] = plugin in _PRESET_PLUGINS
    result["fields"] = {k: v for k, v in found.items() if k not in _LOOKUP_KEYS}
    return result


def _lookup_ref(name: Any, item_id: Any) -> str:
    """An item the plugin set, as `[id] name` like the other product tools write it."""
    return f"[{item_id}] {name}" if name is not None else f"[{item_id}] (not found)"


async def product_barcode_lookup(client: GrocyClient, barcode: str) -> str:
    """Report what Grocy's external barcode lookup plugin knows about a barcode, as text."""
    data = await product_barcode_lookup_data(client, barcode)
    by = f"the lookup plugin {data['plugin']}" if data["plugin"] else "the lookup plugin"
    if not data["found"]:
        return f"Barcode {barcode}: nothing found by {by}. Nothing was created."
    values = data["set_by_plugin"]
    lines = [f"Barcode {barcode}: {by} names it '{data['name']}'."]
    if "plugin_barcode" in data:
        lines.append(f"  Barcode as the plugin gives it: {data['plugin_barcode']}")
    lines.append(f"  Image: {data['image_url'] or 'none'}")
    presets = (
        " (Grocy's presets for a new product, not data of the item)"
        if data["grocy_presets"]
        else ""
    )
    lines.append(
        f"  Set by the plugin{presets}: location "
        f"{_lookup_ref(values['location'], values['location_id'])}, purchase unit "
        f"{_lookup_ref(values['qu_purchase'], values['qu_id_purchase'])}, stock unit "
        f"{_lookup_ref(values['qu_stock'], values['qu_id_stock'])}, purchase to stock factor "
        f"{values['qu_factor_purchase_to_stock']}."
    )
    for key, value in data["fields"].items():
        lines.append(f"  {key}: {value}")
    lines.append("Nothing was created.")
    return "\n".join(lines)
