"""Workflow-oriented preview/apply helpers for chat and vision driven clients."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Literal, cast

from pydantic import BaseModel, TypeAdapter, ValidationError

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.resolve import name_key
from grocy_mcp.core.utils import format_amount, tidy_amount
from grocy_mcp.exceptions import GrocyError, GrocyValidationError
from grocy_mcp.workflow_models import (
    StockAction,
    WorkflowApplyItem,
    WorkflowMatchPreviewItem,
    WorkflowNormalizedInputItem,
    WorkflowPreviewCandidate,
    WorkflowShoppingReconcileApplyAction,
    WorkflowShoppingReconcilePreviewAction,
    WorkflowShoppingReconcilePreviewItem,
)


def _validation_message(label: str, error: ValidationError) -> str:
    """Convert a Pydantic validation error into a compact user-facing message."""
    details = []
    for item in error.errors(include_url=False):
        loc = ".".join(str(part) for part in item["loc"])
        details.append(f"{loc}: {item['msg']}")
    joined = "; ".join(details)
    return f"Invalid {label}: {joined}"


def _parse_model_list[T: BaseModel](
    items: list[dict] | object, model_cls: type[T], label: str
) -> list[T]:
    """Validate a JSON array payload into a list of typed models."""
    if not isinstance(items, list):
        raise GrocyValidationError(f"Invalid {label}: expected a JSON array")

    parsed: list[T] = []
    for index, item in enumerate(items):
        try:
            parsed.append(model_cls.model_validate(item))
        except ValidationError as error:
            raise GrocyValidationError(_validation_message(f"{label}[{index}]", error)) from error
    return parsed


def _stopped_at(
    error: GrocyError, index: int, failed: str, applied: list[str], total: int
) -> GrocyError:
    """The error of a batch that stopped at item `index`, saying what was already applied.

    It keeps the original error's type, attributes and text, so a failure that may still have
    reached Grocy keeps saying so. With nothing applied yet the original error is enough.
    """
    if not applied:
        return error
    rest = range(index + 1, total)
    not_attempted = (
        "none"
        if not rest
        else f"item {rest[0]}"
        if len(rest) == 1
        else f"items {rest[0]} to {rest[-1]}"
    )
    stopped = type(error)(
        f"Stopped at item {index} ({failed}): {error} Already applied, do not send again: "
        f"{'; '.join(applied)}. Not attempted: {not_attempted}."
    )
    stopped.__dict__.update(error.__dict__)  # e.g. the status code of an auth error
    return stopped


def _dedupe_products(products: list[dict]) -> list[dict]:
    """Return unique products by ID while preserving order."""
    seen_ids: set[int] = set()
    unique: list[dict] = []
    for product in products:
        product_id = int(product["id"])
        if product_id in seen_ids:
            continue
        seen_ids.add(product_id)
        unique.append(product)
    return unique


def _candidate_payload(products: list[dict]) -> list[dict]:
    """Return preview candidate payloads for a list of product objects."""
    return [
        WorkflowPreviewCandidate(
            product_id=int(product["id"]), name=product.get("name", "?")
        ).model_dump()
        for product in products
    ]


async def _product_catalog(
    client: GrocyClient,
) -> tuple[list[dict], dict[str, list[dict]], dict[str, list[dict]]]:
    """Load product records plus exact barcode/name indexes."""
    products = await client.get_objects("products")
    product_by_id = {int(product["id"]): product for product in products}

    barcode_map: dict[str, list[dict]] = defaultdict(list)
    for barcode in await client.get_objects("product_barcodes"):
        code = barcode.get("barcode")
        product = product_by_id.get(int(barcode.get("product_id", 0)))
        if code and product is not None:
            barcode_map[code].append(product)

    normalized_name_map: dict[str, list[dict]] = defaultdict(list)
    for product in products:
        normalized_name_map[name_key(product.get("name", ""))].append(product)

    return products, barcode_map, normalized_name_map


async def workflow_match_products_preview_data(
    client: GrocyClient, items: list[dict] | object
) -> list[dict]:
    """Preview product matches for normalized external items."""
    parsed_items = _parse_model_list(items, WorkflowNormalizedInputItem, "items")
    products, barcode_map, normalized_name_map = await _product_catalog(client)

    preview_items: list[dict] = []
    for index, item in enumerate(parsed_items):
        matched_products: list[dict] = []

        if item.barcode:
            matched_products = _dedupe_products(barcode_map.get(item.barcode, []))

        if not matched_products:
            exact_name_matches = _dedupe_products(normalized_name_map.get(name_key(item.label), []))
            if exact_name_matches:
                matched_products = exact_name_matches

        if not matched_products:
            substring_matches = [
                product
                for product in products
                if name_key(item.label) in name_key(product.get("name", ""))
            ]
            matched_products = _dedupe_products(substring_matches)

        status: Literal["matched", "ambiguous", "unmatched"] = "unmatched"
        matched_product_id: int | None = None
        matched_product_name: str | None = None
        if len(matched_products) == 1:
            status = "matched"
            matched_product_id = int(matched_products[0]["id"])
            matched_product_name = matched_products[0].get("name", "?")
        elif len(matched_products) > 1:
            status = "ambiguous"

        preview_items.append(
            WorkflowMatchPreviewItem(
                input_index=index,
                label=item.label,
                status=status,
                matched_product_id=matched_product_id,
                matched_product_name=matched_product_name,
                candidates=[
                    WorkflowPreviewCandidate(
                        product_id=int(product["id"]), name=product.get("name", "?")
                    )
                    for product in matched_products
                ],
                suggested_amount=item.quantity,
                unit_text=item.unit_text,
            ).model_dump(exclude_none=True)
        )

    return preview_items


async def workflow_match_products_preview(client: GrocyClient, items: list[dict] | object) -> str:
    """Return a human-readable product matching preview."""
    preview_items = await workflow_match_products_preview_data(client, items)
    lines = ["Workflow product match preview:"]
    for item in preview_items:
        amount = format_amount(item["suggested_amount"])
        unit_suffix = f" {item['unit_text']}" if item.get("unit_text") else ""
        if item["status"] == "matched":
            lines.append(
                f"  [{item['input_index']}] {item['label']}: matched to "
                f"{item['matched_product_name']} (ID {item['matched_product_id']}) - {amount}{unit_suffix}"
            )
        elif item["status"] == "ambiguous":
            candidates = ", ".join(
                f"{candidate['name']} (ID {candidate['product_id']})"
                for candidate in item.get("candidates", [])
            )
            lines.append(f"  [{item['input_index']}] {item['label']}: ambiguous - {candidates}")
        else:
            lines.append(f"  [{item['input_index']}] {item['label']}: unmatched")
    return "\n".join(lines)


async def workflow_stock_intake_preview_data(
    client: GrocyClient, items: list[dict] | object
) -> list[dict]:
    """Return a stock-intake preview using the batch product matching contract."""
    return await workflow_match_products_preview_data(client, items)


async def workflow_stock_intake_preview(client: GrocyClient, items: list[dict] | object) -> str:
    """Return a human-readable stock-intake preview."""
    preview_items = await workflow_stock_intake_preview_data(client, items)
    lines = ["Workflow stock intake preview:"]
    for item in preview_items:
        amount = format_amount(item["suggested_amount"])
        if item["status"] == "matched":
            lines.append(
                f"  [{item['input_index']}] {item['label']}: add {amount} to "
                f"{item['matched_product_name']} (ID {item['matched_product_id']})"
            )
        elif item["status"] == "ambiguous":
            candidates = ", ".join(
                f"{candidate['name']} (ID {candidate['product_id']})"
                for candidate in item.get("candidates", [])
            )
            lines.append(
                f"  [{item['input_index']}] {item['label']}: confirm product match - {candidates}"
            )
        else:
            lines.append(f"  [{item['input_index']}] {item['label']}: no Grocy product match")
    return "\n".join(lines)


async def workflow_stock_intake_apply_data(client: GrocyClient, items: list[dict] | object) -> dict:
    """Apply confirmed stock additions using explicit product IDs."""
    from grocy_mcp.core.stock import add_stock_net, check_booking_ids

    parsed_items = _parse_model_list(items, WorkflowApplyItem, "items")

    # Check every location and store once, before anything is written
    for location_id in sorted({i.location_id for i in parsed_items if i.location_id is not None}):
        await check_booking_ids(client, location_id, None)
    for store_id in sorted(
        {i.shopping_location_id for i in parsed_items if i.shopping_location_id is not None}
    ):
        await check_booking_ids(client, None, store_id)

    applied: list[str] = []
    for index, item in enumerate(parsed_items):
        options = item.model_dump(
            include={
                "price",
                "best_before_date",
                "location_id",
                "purchased_date",
                "shopping_location_id",
                "note",
            },
        )
        described = f"product {item.product_id}, amount {format_amount(item.amount)}"
        try:
            # net amount, under the same per-product lock as inventory and consume
            await add_stock_net(client, item.product_id, item.amount, **options)
        except GrocyError as error:
            raise _stopped_at(error, index, described, applied, len(parsed_items)) from error
        applied.append(f"item {index} ({described})")

    return {
        "applied_count": len(parsed_items),
        "applied_items": [item.model_dump(exclude_none=True) for item in parsed_items],
    }


async def workflow_stock_intake_apply(client: GrocyClient, items: list[dict] | object) -> str:
    """Return a human-readable summary for confirmed stock additions."""
    result = await workflow_stock_intake_apply_data(client, items)
    lines = [f"Workflow stock intake applied for {result['applied_count']} item(s)."]
    for item in result["applied_items"]:
        note_suffix = f" ({item['note']})" if item.get("note") else ""
        price_suffix = f" at price {item['price']}" if "price" in item else ""
        lines.append(
            f"  Product ID {item['product_id']}: added {format_amount(item['amount'])}"
            f"{price_suffix}{note_suffix}"
        )
    return "\n".join(lines)


async def workflow_shopping_reconcile_preview_data(
    client: GrocyClient, items: list[dict] | object, list_id: int = 1
) -> list[dict]:
    """Preview shopping-list removals and amount adjustments after a purchase."""
    parsed_items = _parse_model_list(items, WorkflowApplyItem, "items")
    shopping_items = await client.get_shopping_list(list_id)

    state_by_product: dict[int, list[dict]] = defaultdict(list)
    for shopping_item in shopping_items:
        product_id = shopping_item.get("product_id")
        if product_id is None:
            continue
        state_by_product[int(product_id)].append(
            {
                "shopping_item_id": int(shopping_item["id"]),
                "remaining_amount": float(shopping_item.get("amount", 0)),
            }
        )

    preview_items: list[dict] = []
    for index, item in enumerate(parsed_items):
        remaining_purchase = item.amount
        actions: list[WorkflowShoppingReconcilePreviewAction] = []
        for state in state_by_product.get(item.product_id, []):
            if remaining_purchase <= 0:
                break
            previous_amount = float(state["remaining_amount"])
            if previous_amount <= 0:
                continue

            # Compared rounded, as 0.3 - 0.1 - 0.2 is not 0 in floats, and carried on exact, as the
            # rounding of several steps would add up.
            left = previous_amount - remaining_purchase
            if not (tidied := tidy_amount(left)) or tidied < 0:
                actions.append(
                    WorkflowShoppingReconcilePreviewAction(
                        shopping_item_id=state["shopping_item_id"],
                        action="remove",
                        previous_amount=previous_amount,
                    )
                )
                remaining_purchase = -left if tidied else 0.0
                state["remaining_amount"] = 0
            else:
                actions.append(
                    WorkflowShoppingReconcilePreviewAction(
                        shopping_item_id=state["shopping_item_id"],
                        action="set_amount",
                        previous_amount=previous_amount,
                        new_amount=tidied,
                    )
                )
                state["remaining_amount"] = left
                remaining_purchase = 0

        status: Literal["matched", "partial", "unmatched"] = "unmatched"
        if actions and remaining_purchase == 0:
            status = "matched"
        elif actions:
            status = "partial"

        preview_items.append(
            WorkflowShoppingReconcilePreviewItem(
                input_index=index,
                product_id=item.product_id,
                purchased_amount=item.amount,
                status=status,
                actions=actions,
                unapplied_amount=tidy_amount(remaining_purchase) or 0.0,
            ).model_dump(exclude_none=True)
        )

    return preview_items


async def workflow_shopping_reconcile_preview(
    client: GrocyClient, items: list[dict] | object, list_id: int = 1
) -> str:
    """Return a human-readable shopping reconciliation preview."""
    preview_items = await workflow_shopping_reconcile_preview_data(client, items, list_id)
    lines = [f"Workflow shopping reconcile preview for list #{list_id}:"]
    for item in preview_items:
        if item["status"] == "unmatched":
            lines.append(
                f"  [{item['input_index']}] Product ID {item['product_id']}: no shopping-list match"
            )
            continue

        status_suffix = (
            f" (unapplied amount {format_amount(item['unapplied_amount'])})"
            if item["unapplied_amount"]
            else ""
        )
        lines.append(
            f"  [{item['input_index']}] Product ID {item['product_id']}: {item['status']}{status_suffix}"
        )
        for action in item["actions"]:
            if action["action"] == "remove":
                lines.append(f"    - remove shopping item {action['shopping_item_id']}")
            else:
                lines.append(
                    f"    - set shopping item {action['shopping_item_id']} amount to "
                    f"{format_amount(action['new_amount'])}"
                )
    return "\n".join(lines)


async def workflow_shopping_reconcile_apply_data(
    client: GrocyClient, actions: list[dict] | object
) -> dict:
    """Apply explicit shopping-list reconciliation actions."""
    parsed_actions = _parse_model_list(actions, WorkflowShoppingReconcileApplyAction, "actions")

    applied: list[str] = []
    for index, action in enumerate(parsed_actions):
        try:
            if action.action == "remove":
                described = f"remove shopping item {action.shopping_item_id}"
                await client.remove_shopping_list_item(action.shopping_item_id)
            else:
                new_amount = cast(float, action.new_amount)  # the model requires it here
                described = (
                    f"set shopping item {action.shopping_item_id} to {format_amount(new_amount)}"
                )
                await client.update_shopping_list_item(
                    action.shopping_item_id, {"amount": new_amount}
                )
        except GrocyError as error:
            raise _stopped_at(error, index, described, applied, len(parsed_actions)) from error
        applied.append(f"item {index} ({described})")

    return {
        "applied_count": len(parsed_actions),
        "applied_actions": [action.model_dump(exclude_none=True) for action in parsed_actions],
    }


async def workflow_shopping_reconcile_apply(
    client: GrocyClient, actions: list[dict] | object
) -> str:
    """Return a human-readable shopping reconciliation apply summary."""
    result = await workflow_shopping_reconcile_apply_data(client, actions)
    lines = [f"Workflow shopping reconciliation applied for {result['applied_count']} action(s)."]
    for action in result["applied_actions"]:
        if action["action"] == "remove":
            lines.append(f"  Shopping item {action['shopping_item_id']}: removed")
        else:
            lines.append(
                f"  Shopping item {action['shopping_item_id']}: amount set to "
                f"{format_amount(action['new_amount'])}"
            )
    return "\n".join(lines)


_MAX_STOCK_ACTIONS = 100
_STOCK_ACTIONS = ("consume", "open", "inventory", "transfer")
_GROCY_ERROR = '{"error_message":'


def _short_error(error: Exception) -> str:
    """Strip Grocy's JSON wrapper so a failed action reads as plain text.

    What this package says around Grocy's message stays: it can tell what was written.
    """
    text = str(error)
    start = text.find(_GROCY_ERROR)
    if start < 0:
        return text
    try:
        body, end = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError:
        return text
    before = text[:start].removesuffix("Validation error: ")
    return f"{before}{body['error_message']}{text[end:]}"


_stock_action_adapter: TypeAdapter = TypeAdapter(StockAction)


async def workflow_stock_apply_data(client: GrocyClient, actions: list[dict] | object) -> dict:
    """Apply mixed stock actions (consume, open, inventory, transfer) one by one.

    Unlike the intake and shopping-reconcile applies, which stop at the first failure and say
    what was already applied, a failing action does not abort the others: every action gets its
    own result, and the reply says exactly which were applied. Actions run in the order given, so
    several actions on the same product see each other's effects.
    """
    from grocy_mcp.core.stock import (
        stock_consume,
        stock_inventory_outcome,
        stock_open_outcome,
        stock_transfer,
    )

    if not isinstance(actions, list):
        raise GrocyValidationError("Invalid actions: expected a JSON array")
    if len(actions) > _MAX_STOCK_ACTIONS:
        raise GrocyValidationError(f"Too many actions: at most {_MAX_STOCK_ACTIONS} per call.")

    results = []
    for index, raw in enumerate(actions):
        entry: dict = {
            "index": index,
            "action": raw.get("action") if isinstance(raw, dict) else None,
        }
        if isinstance(raw, dict) and raw.get("action") not in _STOCK_ACTIONS:
            entry.update(
                ok=False,
                error=(
                    f"actions[{index}]: unknown action {raw.get('action')!r}; "
                    f"expected one of {', '.join(_STOCK_ACTIONS)}"
                ),
            )
            results.append(entry)
            continue
        try:
            act = _stock_action_adapter.validate_python(raw)
        except ValidationError as error:
            entry.update(ok=False, error=_validation_message(f"actions[{index}]", error))
            results.append(entry)
            continue
        entry["product"] = act.product
        try:
            if act.action == "consume":
                message = await stock_consume(
                    client, act.product, act.amount, act.from_location, act.spoiled
                )
                entry.update(ok=True, message=message)
            elif act.action == "transfer":
                message = await stock_transfer(
                    client, act.product, act.amount, act.to_location, act.from_location
                )
                entry.update(ok=True, message=message)
            else:
                # open and inventory report whether the request was carried out, not just text
                if act.action == "open":
                    outcome = await stock_open_outcome(client, act.product, act.amount)
                else:
                    outcome = await stock_inventory_outcome(
                        client,
                        act.product,
                        act.new_amount,
                        act.opened_amount,
                        price=act.price,
                        best_before_date=act.best_before_date,
                        location_id=act.location_id,
                        location=act.location,
                        purchased_date=act.purchased_date,
                        shopping_location_id=act.shopping_location_id,
                        shopping_location=act.shopping_location,
                        note=act.note,
                    )
                if outcome.ok:
                    entry.update(ok=True, message=outcome.message)
                else:
                    entry.update(ok=False, error=outcome.message)
                    if outcome.partial:
                        entry["partial"] = True
        except GrocyError as error:
            entry.update(ok=False, error=_short_error(error))
        except Exception as error:  # noqa: BLE001 - one bad item must not discard the others
            entry.update(ok=False, error=f"Unexpected error: {type(error).__name__}: {error}")
        results.append(entry)

    applied = sum(1 for r in results if r["ok"])
    return {"applied_count": applied, "failed_count": len(results) - applied, "results": results}


async def workflow_stock_apply(client: GrocyClient, actions: list[dict] | object) -> str:
    """Return a human-readable summary of a batch of stock actions."""
    result = await workflow_stock_apply_data(client, actions)
    lines = [
        f"Workflow stock apply: {result['applied_count']} applied, {result['failed_count']} failed."
    ]
    for r in result["results"]:
        status = "ok" if r["ok"] else ("PARTIAL" if r.get("partial") else "FAILED")
        lines.append(
            f"  [{r['index']}] {r['action']} {r.get('product', '')}: {status} - "
            f"{r.get('message') or r.get('error')}"
        )
    return "\n".join(lines)
