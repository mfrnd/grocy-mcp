"""Typer CLI application for Grocy MCP."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Annotated

import typer

from grocy_mcp.client import GrocyClient
from grocy_mcp.config import load_config
from grocy_mcp.core.batteries import (
    battery_charge,
    battery_create,
    battery_details,
    battery_details_data,
    battery_due,
    battery_due_data,
    battery_history,
    battery_history_data,
    battery_list,
    battery_list_data,
    battery_overdue,
    battery_overdue_data,
    battery_undo_cycle,
    battery_update,
)
from grocy_mcp.core.calendar import (
    calendar_ical,
    calendar_sharing_link,
    calendar_summary,
    calendar_summary_data,
)
from grocy_mcp.core.chores import (
    chore_create,
    chore_execute,
    chore_list,
    chore_overdue,
    chore_undo,
)
from grocy_mcp.core.descriptions import (
    LIST_DESCRIPTION_LENGTH,
    DescriptionFormat,
    DescriptionLength,
    with_description,
)
from grocy_mcp.core.equipment import (
    equipment_create,
    equipment_details,
    equipment_details_data,
    equipment_list,
    equipment_list_data,
    equipment_update,
)
from grocy_mcp.core.files import (
    file_delete,
    file_download_data,
    file_upload,
    file_upload_data,
    print_battery_label,
    print_chore_label,
    print_product_label,
    print_recipe_label,
    print_shopping_list_thermal,
    print_stock_entry_label,
)
from grocy_mcp.core.locations import location_create, location_list
from grocy_mcp.core.meal_plan import (
    meal_plan_add,
    meal_plan_add_to_shopping_list,
    meal_plan_list,
    meal_plan_remove,
    meal_plan_summary,
    meal_plan_summary_data,
    workflow_meal_plan_shopping_apply_data,
    workflow_meal_plan_shopping_preview_data,
    workflow_meal_plan_shopping_preview_text,
)
from grocy_mcp.core.products import product_copy_data, product_create_data, product_list_data
from grocy_mcp.core.recipes import (
    recipe_add_ingredient,
    recipe_add_to_shopping_list,
    recipe_consume,
    recipe_consume_preview,
    recipe_create,
    recipe_create_by_name,
    recipe_details,
    recipe_fulfillment,
    recipe_list,
    recipe_list_data,
    recipe_remove_ingredient,
    recipe_update,
)
from grocy_mcp.core.reference_data import (
    catalog_create,
    catalog_details,
    catalog_details_data,
    catalog_list,
    catalog_list_data,
    catalog_update,
    discover_candidates,
    discover_candidates_data,
    discover_describe,
    discover_describe_data,
    discover_fields,
    discover_fields_data,
)
from grocy_mcp.core.resolve import best_match, resolve_product, resolve_recipe
from grocy_mcp.core.shopping import (
    shopping_list_add,
    shopping_list_add_below_min_stock,
    shopping_list_clear,
    shopping_list_remove,
    shopping_list_set_amount,
    shopping_list_set_note,
    shopping_list_update,
    shopping_list_view,
)
from grocy_mcp.core.stock import (
    stock_add,
    stock_barcode,
    stock_by_location_data,
    stock_consume,
    stock_edit_entry,
    stock_entries_data,
    stock_expiring,
    stock_info,
    stock_inventory,
    stock_levels_data,
    stock_open,
    stock_overview,
    stock_search,
    stock_search_data,
    stock_transfer,
    stock_undo,
)
from grocy_mcp.core.stock_journal import stock_journal
from grocy_mcp.core.stock_usage import stock_usage_stats_data
from grocy_mcp.core.system import (
    entity_create,
    entity_delete,
    entity_list,
    entity_set_userfields,
    entity_update,
    system_info,
)
from grocy_mcp.core.tasks import task_complete, task_create, task_delete, task_list, task_undo
from grocy_mcp.core.utils import format_amount, parse_datetime
from grocy_mcp.core.workflows import (
    workflow_match_products_preview,
    workflow_match_products_preview_data,
    workflow_shopping_reconcile_apply,
    workflow_shopping_reconcile_apply_data,
    workflow_shopping_reconcile_preview,
    workflow_shopping_reconcile_preview_data,
    workflow_stock_apply,
    workflow_stock_apply_data,
    workflow_stock_intake_apply,
    workflow_stock_intake_apply_data,
    workflow_stock_intake_preview,
    workflow_stock_intake_preview_data,
)
from grocy_mcp.exceptions import GrocyError

app = typer.Typer(help="Grocy CLI — manage stock, shopping lists, recipes and chores.")
stock_app = typer.Typer(help="Stock management commands.")
shopping_list_app = typer.Typer(help="Shopping list commands.")
recipe_app = typer.Typer(help="Recipe commands.")
product_app = typer.Typer(help="Product commands: list, create and copy products.")
chore_app = typer.Typer(help="Chore commands.")
location_app = typer.Typer(help="Storage location commands.")
task_app = typer.Typer(help="Task management commands.")
meal_plan_app = typer.Typer(help="Meal plan commands.")
catalog_app = typer.Typer(help="First-class catalog and metadata commands.")
battery_app = typer.Typer(help="Battery management and lifecycle commands.")
equipment_app = typer.Typer(help="Equipment commands.")
calendar_app = typer.Typer(help="Calendar-oriented read models and iCal helpers.")
file_app = typer.Typer(help="Grocy file-group commands.")
print_app = typer.Typer(help="Print and label commands.")
discover_app = typer.Typer(help="Search and entity-discovery helpers.")
system_app = typer.Typer(help="System information commands.")
entity_app = typer.Typer(help="Generic entity management commands.")
workflow_app = typer.Typer(help="Workflow-oriented preview/apply commands.")

app.add_typer(stock_app, name="stock")
app.add_typer(shopping_list_app, name="shopping-list")
app.add_typer(recipe_app, name="recipe")
app.add_typer(product_app, name="product")
app.add_typer(chore_app, name="chore")
app.add_typer(location_app, name="location")
app.add_typer(task_app, name="task")
app.add_typer(meal_plan_app, name="meal-plan")
app.add_typer(catalog_app, name="catalog")
app.add_typer(battery_app, name="battery")
app.add_typer(equipment_app, name="equipment")
app.add_typer(calendar_app, name="calendar")
app.add_typer(file_app, name="file")
app.add_typer(print_app, name="print")
app.add_typer(discover_app, name="discover")
app.add_typer(system_app, name="system")
app.add_typer(entity_app, name="entity")
app.add_typer(workflow_app, name="workflow")

# Global state set by the app callback.
_cli_url: str | None = None
_cli_api_key: str | None = None
_output_json: bool = False
_best_match: bool = False


def _run(coro):
    """Run an async coroutine synchronously.

    With `--best-match`, a name with no exact match resolves to its single best candidate, said
    on stderr as it is taken, before the command acts on it.
    """
    if not _best_match:
        return asyncio.run(coro)
    with best_match(lambda pick: typer.echo(pick, err=True)):
        return asyncio.run(coro)


def _exec(coro) -> None:
    """Run the coroutine, print the result, and catch GrocyError."""
    try:
        result = _run(coro)
        typer.echo(result)
    except GrocyError as e:
        if _output_json:
            typer.echo(json.dumps({"error": str(e)}))
        else:
            typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(1)


def _run_or_exit(coro):
    """Run the coroutine and return its result; a GrocyError is reported as `_exec` does."""
    try:
        return _run(coro)
    except GrocyError as e:
        if _output_json:
            typer.echo(json.dumps({"error": str(e)}))
        else:
            typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(1) from None


def _exec_json(coro) -> None:
    """Run the coroutine and print the result as a JSON string."""
    try:
        result = _run(coro)
        typer.echo(json.dumps(result, default=str))
    except GrocyError as e:
        typer.echo(json.dumps({"error": str(e)}))
        raise typer.Exit(1)


def _client() -> GrocyClient:
    """Create a GrocyClient from the current configuration."""
    config = load_config(url=_cli_url, api_key=_cli_api_key)
    return GrocyClient(config.url, config.api_key)


def _description_length(value: str | None) -> DescriptionLength | None:
    """The value of `--description-length`: a number of characters, "full" or none given."""
    if value is None:
        return None
    if value == "full":
        return "full"
    if value.isascii() and value.isdigit():
        return int(value)
    raise typer.BadParameter(
        "a number of characters (0 or more) or full", param_hint="'--description-length'"
    )


def _parse_json(value: str, label: str) -> dict | list:
    """Parse a JSON string with a clear error on failure."""
    try:
        return json.loads(value)
    except json.JSONDecodeError as e:
        typer.echo(f"Error: invalid JSON for {label}: {e}", err=True)
        raise typer.Exit(2) from e


def _read_file_base64(path: str) -> str:
    """Read a local file and return base64 content."""
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def _write_downloaded_file(output: str, content_base64: str) -> None:
    """Write a base64 payload to disk."""
    Path(output).write_bytes(base64.b64decode(content_base64.encode("ascii")))


async def _recipe_details_json(client: GrocyClient, recipe: str) -> dict:
    """Return recipe details plus ingredient positions for JSON output."""
    recipe_id = await resolve_recipe(client, recipe)
    recipe_data = await client.get_recipe(recipe_id)
    positions = await client.get_objects("recipes_pos")
    recipe_data["ingredients"] = [p for p in positions if p.get("recipe_id") == recipe_id]
    return recipe_data


async def _chore_overdue_json(client: GrocyClient) -> list[dict]:
    """Return only overdue chores for JSON output."""
    chores = await client.get_chores()
    now = await client.get_local_time()
    return [
        entry
        for entry in chores
        if (next_exec := parse_datetime(entry.get("next_estimated_execution_time")))
        and next_exec < now
    ]


async def _stock_journal_json(client: GrocyClient, product: str | None = None) -> list[dict]:
    """Return stock journal entries sorted newest-first, optionally filtered by product."""
    entries = await client.get_objects("stock_log")
    if product is not None:
        product_id = await resolve_product(client, product)
        entries = [e for e in entries if e.get("product_id") == product_id]

    entries.sort(key=lambda e: e.get("row_created_timestamp", ""), reverse=True)
    return entries[:50]


async def _task_list_json(client: GrocyClient, show_done: bool) -> list[dict]:
    """Return raw task objects while preserving the CLI's done-filter semantics."""
    return await client.get_objects("tasks") if show_done else await client.get_tasks()


@app.callback()
def main_callback(
    url: str | None = typer.Option(None, "--url", envvar="GROCY_URL", help="Grocy instance URL."),
    api_key: str | None = typer.Option(
        None,
        "--api-key",
        help="Grocy API key. Without it, GROCY_API_KEY, GROCY_API_KEY_FILE or the config file.",
    ),
    output_json: bool = typer.Option(
        False, "--json", help="Output raw JSON instead of formatted text."
    ),
    use_best_match: bool = typer.Option(
        False,
        "--best-match",
        help="Take the single best candidate for a name that matches nothing exactly, and say "
        "which on stderr. Without it, such a name is refused with the closest candidates.",
    ),
) -> None:
    """Grocy CLI — control your Grocy instance from the command line."""
    global _cli_url, _cli_api_key, _output_json, _best_match
    _cli_url = url
    _cli_api_key = api_key
    _output_json = output_json
    _best_match = use_best_match


# ---------------------------------------------------------------------- Stock


@stock_app.command("overview", rich_help_panel="View")
def cmd_stock_overview() -> None:
    """Show all products currently in stock."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await client.get_stock()

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await stock_overview(client)

        _exec(_inner())


@stock_app.command("expiring", rich_help_panel="View")
def cmd_stock_expiring(
    days: int | None = typer.Option(None, "--days", min=1, help="Days ahead that count as due."),
) -> None:
    """Show products that are due soon, overdue, expired, or below minimum stock."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await client.get_volatile_stock(days)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await stock_expiring(client, days)

        _exec(_inner())


@stock_app.command("info", rich_help_panel="View")
def cmd_stock_info(product: str = typer.Argument(..., help="Product name or ID.")) -> None:
    """Show detailed stock information for a product."""

    async def _inner():
        async with _client() as client:
            return await stock_info(client, product)

    _exec(_inner())


@stock_app.command("add")
def cmd_stock_add(
    product: str = typer.Argument(..., help="Product name or ID."),
    amount: float = typer.Argument(..., help="Quantity to add."),
    price: float | None = typer.Option(None, "--price", help="Price per stock unit."),
    best_before_date: str | None = typer.Option(
        None, "--best-before-date", help="Best-before date, YYYY-MM-DD."
    ),
    location_id: int | None = typer.Option(None, "--location-id", help="Location ID."),
    location: str | None = typer.Option(None, "--location", help="Location name or ID."),
    purchased_date: str | None = typer.Option(
        None, "--purchased-date", help="Purchase date, YYYY-MM-DD."
    ),
    shopping_location_id: int | None = typer.Option(
        None, "--shopping-location-id", help="Store (shopping location) ID."
    ),
    note: str | None = typer.Option(None, "--note", help="Note stored on the new stock entry."),
) -> None:
    """Add stock for a product."""

    async def _inner():
        async with _client() as client:
            return await stock_add(
                client,
                product,
                amount,
                price=price,
                best_before_date=best_before_date,
                location_id=location_id,
                location=location,
                purchased_date=purchased_date,
                shopping_location_id=shopping_location_id,
                note=note,
            )

    _exec(_inner())


@stock_app.command("consume")
def cmd_stock_consume(
    product: str = typer.Argument(..., help="Product name or ID."),
    amount: float = typer.Argument(..., help="Quantity to consume."),
    from_location: str | None = typer.Option(
        None, "--from-location", help="Consume from this location (name or ID)."
    ),
    spoiled: bool = typer.Option(False, "--spoiled", help="Mark as spoiled/wasted."),
) -> None:
    """Consume stock for a product."""

    async def _inner():
        async with _client() as client:
            return await stock_consume(client, product, amount, from_location, spoiled)

    _exec(_inner())


@stock_app.command("entries", rich_help_panel="View")
def cmd_stock_entries(
    product: str = typer.Argument(..., help="Product name or ID."),
    location: str | None = typer.Option(None, "--location", help="Only this location."),
) -> None:
    """List a product's stock entries with their entry IDs.

    Entry IDs change with every booking: list them again right before using one.
    """

    async def _entries() -> list[dict]:
        async with _client() as client:
            return await stock_entries_data(client, product, location)

    if _output_json:
        _exec_json(_entries())
        return

    async def _inner() -> str:
        entries = await _entries()
        if not entries:
            return f"No stock entries for '{product}'."
        lines = []
        for entry in entries:
            details = [
                f"{format_amount(entry['amount'])} in {entry['location']}",
                *(["opened"] if entry["opened"] else []),
                *(
                    [f"best before {entry['best_before_date']}"]
                    if entry.get("best_before_date")
                    else []
                ),
                *(
                    [f"price {format_amount(float(entry['price']))}"]
                    if entry.get("price") is not None
                    else []
                ),
                *([f"note: {entry['note']}"] if entry.get("note") else []),
            ]
            lines.append(f"Entry {entry['entry_id']}: " + ", ".join(details))
        return "\n".join(lines)

    _exec(_inner())


def _amount_with_unit(amount: float, unit: str | None) -> str:
    return f"{format_amount(amount)} {unit}" if unit else format_amount(amount)


@stock_app.command("levels", rich_help_panel="View")
def cmd_stock_levels(
    product_group: str | None = typer.Option(
        None, "--product-group", help="Only this product group, name or ID."
    ),
    high_churn: bool | None = typer.Option(
        None,
        "--high-churn/--no-high-churn",
        help="Only products whose high_churn userfield is set, or only those where it is not.",
    ),
    location: str | None = typer.Option(
        None, "--location", help="Only products with stock there, and how much is there."
    ),
) -> None:
    """List every active product with its stock, those at 0 included."""

    async def _rows() -> list[dict]:
        async with _client() as client:
            return await stock_levels_data(client, product_group, high_churn, location)

    if _output_json:
        _exec_json(_rows())
        return

    async def _inner() -> str:
        rows = await _rows()
        if not rows:
            return "No products found."
        lines = []
        for row in rows:
            details = [_amount_with_unit(row["amount"], row["stock_unit"])]
            if row["amount_aggregated"] != row["amount"]:
                details.append(f"{format_amount(row['amount_aggregated'])} with child products")
            if "amount_in_location" in row:
                details.append(f"{format_amount(row['amount_in_location'])} in {location}")
            if row["default_location"]:
                details.append(f"default location {row['default_location']}")
            lines.append(f"{row['name']} (ID {row['product_id']}): " + ", ".join(details))
        return "\n".join(lines)

    _exec(_inner())


@stock_app.command("by-location", rich_help_panel="View")
def cmd_stock_by_location(
    location: str | None = typer.Option(None, "--location", help="Only this location, name or ID."),
    freezer_only: bool = typer.Option(False, "--freezer-only", help="Only freezer locations."),
) -> None:
    """List what is stored where: the stock at each location, by product."""

    async def _rows() -> list[dict]:
        async with _client() as client:
            return await stock_by_location_data(client, location, freezer_only)

    if _output_json:
        _exec_json(_rows())
        return

    async def _inner() -> str:
        rows = await _rows()
        if not rows:
            return "No stock found."
        lines: list[str] = []
        current = None
        for row in rows:
            if row["location"] != current:
                current = row["location"]
                lines.append(f"{current} (freezer):" if row["is_freezer"] else f"{current}:")
            amount = _amount_with_unit(row["amount"], row["stock_unit"])
            lines.append(f"  {row['name']} (ID {row['product_id']}): {amount}")
        return "\n".join(lines)

    _exec(_inner())


def _gaps(summary: dict) -> str:
    if summary["median_gap_days"] is None:
        return ""
    return (
        f"; median gap {format_amount(summary['median_gap_days'])} days,"
        f" last {summary['last_gap_days']}"
    )


@stock_app.command("usage-stats", rich_help_panel="View")
def cmd_stock_usage_stats(
    product: str = typer.Argument(..., help="Product name or ID."),
    days: int = typer.Option(90, "--days", min=1, max=3650, help="Window in days."),
) -> None:
    """Summarise a product's purchases, consumption and opens over a window of days."""

    async def _stats() -> dict:
        async with _client() as client:
            return await stock_usage_stats_data(client, product, days)

    if _output_json:
        _exec_json(_stats())
        return

    async def _inner() -> str:
        stats = await _stats()
        bought, used, opened = stats["purchases"], stats["consumes"], stats["opens"]
        spent = ""
        if bought["total_spent"] is not None:
            spent = f"; spent {format_amount(bought['total_spent'])}"
            if bought["unpriced_purchases"]:
                spent += f", not counting {bought['unpriced_purchases']} without a price"
            spent += f", average unit price {format_amount(bought['average_unit_price'])}"
        spoiled = (
            f"; spoiled {used['spoiled_count']} times, {format_amount(used['spoiled_amount'])}"
            if used["spoiled_count"]
            else ""
        )
        last = (
            f"last movement {stats['last_movement'][:10]},"
            f" {stats['days_since_last_movement']} days ago"
            if stats["last_movement"]
            else "no movement"
        )
        head = (
            f"{stats['product']} (ID {stats['product_id']}), last {stats['window_days']} days;"
            f" in stock: {format_amount(stats['current_stock'])}"
        )
        purchased = (
            f"Purchased: {bought['count']} times, {format_amount(bought['total_amount'])}"
            f"{spent}{_gaps(bought)}"
        )
        consumed = (
            f"Consumed: {used['count']} times, {format_amount(used['total_amount'])}"
            f"{spoiled}{_gaps(used)}"
        )
        opens = (
            f"Opened: {opened['count']} times, {format_amount(opened['total_amount'])}"
            f"{_gaps(opened)}"
        )
        daily = f"Average daily use: {format_amount(stats['average_daily_use'])}; {last}"
        return f"{head}\n{purchased}\n{consumed}\n{opens}\n{daily}"

    _exec(_inner())


@stock_app.command("edit-entry")
def cmd_stock_edit_entry(
    entry_id: int = typer.Argument(..., help="Stock entry ID, from `grocy stock entries`."),
    amount: float | None = typer.Option(None, "--amount", help="New amount, greater than 0."),
    best_before_date: str | None = typer.Option(
        None, "--best-before-date", help="New best-before date (YYYY-MM-DD)."
    ),
    price: float | None = typer.Option(None, "--price", help="New price per stock unit."),
    purchased_date: str | None = typer.Option(
        None, "--purchased-date", help="New purchase date (YYYY-MM-DD)."
    ),
    location: str | None = typer.Option(None, "--location", help="New location, name or ID."),
    open: bool | None = typer.Option(
        None, "--open/--no-open", help="Mark the entry as opened, or as unopened."
    ),
) -> None:
    """Correct one stock entry; only the options given change. This rewrites stock history.

    Entry IDs change with every booking: list them again right before the edit.
    """

    async def _inner():
        async with _client() as client:
            return await stock_edit_entry(
                client, entry_id, amount, best_before_date, price, purchased_date, location, open
            )

    _exec(_inner())


@stock_app.command("undo")
def cmd_stock_undo(
    booking_id: int = typer.Argument(
        ..., help="Booking ID, the number in brackets in `grocy stock journal`."
    ),
) -> None:
    """Reverse a stock booking, such as an add or consume made by mistake.

    This rewrites stock history. Undoing a consume brings the stock back as a new entry with a
    new entry ID.
    """

    async def _inner():
        async with _client() as client:
            return await stock_undo(client, booking_id)

    _exec(_inner())


@stock_app.command("transfer")
def cmd_stock_transfer(
    product: str = typer.Argument(..., help="Product name or ID."),
    amount: float = typer.Argument(..., help="Quantity to transfer."),
    to_location: str = typer.Argument(..., help="Destination location name or ID."),
    from_location: str | None = typer.Option(
        None, "--from-location", help="Source location name or ID (default: where stock is)."
    ),
    entry_id: int | None = typer.Option(
        None,
        "--entry-id",
        help="Stock entry to take the stock from, as `grocy stock entries` lists it.",
    ),
) -> None:
    """Transfer stock to a different location."""

    async def _inner():
        async with _client() as client:
            return await stock_transfer(
                client, product, amount, to_location, from_location, entry_id
            )

    _exec(_inner())


@stock_app.command("inventory")
def cmd_stock_inventory(
    product: str = typer.Argument(..., help="Product name or ID."),
    new_amount: float = typer.Argument(..., help="New total stock quantity."),
    opened_amount: float | None = typer.Option(
        None, "--opened-amount", help="How many of the units should be opened."
    ),
) -> None:
    """Set stock amount for a product via inventory adjustment."""

    async def _inner():
        async with _client() as client:
            return await stock_inventory(client, product, new_amount, opened_amount)

    _exec(_inner())


@stock_app.command("open")
def cmd_stock_open(
    product: str = typer.Argument(..., help="Product name or ID."),
    amount: float = typer.Argument(1.0, help="Quantity to mark as opened."),
) -> None:
    """Mark stock as opened for a product."""

    async def _inner():
        async with _client() as client:
            return await stock_open(client, product, amount)

    _exec(_inner())


@stock_app.command("search", rich_help_panel="View")
def cmd_stock_search(
    query: str = typer.Argument(..., help="Search query."),
    include_userfields: bool = typer.Option(
        False, "--include-userfields", help="Also match the query against userfield text."
    ),
) -> None:
    """Search for products by name or barcode, and with --include-userfields their userfields."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await stock_search_data(client, query, include_userfields)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await stock_search(client, query, include_userfields)

    _exec(_inner())


@stock_app.command("barcode", rich_help_panel="View")
def cmd_stock_barcode(
    barcode: str = typer.Argument(..., help="Barcode to look up."),
) -> None:
    """Look up stock information by barcode."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await client.get_stock_by_barcode(barcode)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await stock_barcode(client, barcode)

    _exec(_inner())


@stock_app.command("journal", rich_help_panel="View")
def cmd_stock_journal(
    product: str | None = typer.Argument(None, help="Optional product name or ID to filter by."),
) -> None:
    """View recent stock transaction history."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await _stock_journal_json(client, product)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await stock_journal(client, product)

    _exec(_inner())


# -------------------------------------------------------------- Shopping list


@shopping_list_app.command("view")
def cmd_shopping_list_view(
    list_id: int = typer.Option(1, "--list-id", "-l", help="Shopping list ID."),
) -> None:
    """View the shopping list."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await client.get_shopping_list(list_id)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await shopping_list_view(client, list_id)

        _exec(_inner())


@shopping_list_app.command("add")
def cmd_shopping_list_add(
    product: str | None = typer.Argument(
        None, help="Product name or ID (omit for a note-only line, with --note)."
    ),
    amount: float = typer.Option(1.0, "--amount", "-a", help="Quantity to add."),
    list_id: int = typer.Option(1, "--list-id", "-l", help="Shopping list ID."),
    note: str | None = typer.Option(None, "--note", "-n", help="Optional note."),
    skip_if_present: bool = typer.Option(
        False, "--skip-if-present", help="Do nothing if the product or note is already listed."
    ),
) -> None:
    """Add a product, or a note-only line, to the shopping list."""

    async def _inner():
        async with _client() as client:
            return await shopping_list_add(client, product, amount, list_id, note, skip_if_present)

    _exec(_inner())


@shopping_list_app.command("update")
def cmd_shopping_list_update(
    item_id: int = typer.Argument(..., help="Shopping list item ID."),
    data: str = typer.Argument(..., help="JSON fields to update, e.g. '{\"amount\": 3}'."),
) -> None:
    """Update a shopping list item."""
    parsed = _parse_json(data, "data")

    async def _inner():
        async with _client() as client:
            return await shopping_list_update(client, item_id, parsed)

    _exec(_inner())


@shopping_list_app.command("remove")
def cmd_shopping_list_remove(
    item_id: int = typer.Argument(..., help="Shopping list item ID to remove."),
) -> None:
    """Remove an item from the shopping list."""

    async def _inner():
        async with _client() as client:
            return await shopping_list_remove(client, item_id)

    _exec(_inner())


@shopping_list_app.command("clear")
def cmd_shopping_list_clear(
    list_id: int = typer.Option(1, "--list-id", "-l", help="Shopping list ID to clear."),
) -> None:
    """Clear all items from the shopping list."""

    async def _inner():
        async with _client() as client:
            return await shopping_list_clear(client, list_id)

    _exec(_inner())


@shopping_list_app.command("add-below-min-stock")
def cmd_shopping_list_add_below_min_stock(
    list_id: int = typer.Option(1, "--list-id", "-l", help="Shopping list ID."),
) -> None:
    """Add all below-minimum-stock products to the shopping list."""

    async def _inner():
        async with _client() as client:
            return await shopping_list_add_below_min_stock(client, list_id)

    _exec(_inner())


@shopping_list_app.command("set-amount")
def cmd_shopping_list_set_amount(
    item_id: int = typer.Argument(..., help="Shopping list item ID."),
    amount: float = typer.Argument(..., help="New quantity."),
) -> None:
    """Set the quantity for a shopping list item."""

    async def _inner():
        async with _client() as client:
            return await shopping_list_set_amount(client, item_id, amount)

    _exec(_inner())


@shopping_list_app.command("set-note")
def cmd_shopping_list_set_note(
    item_id: int = typer.Argument(..., help="Shopping list item ID."),
    note: str = typer.Argument(..., help="New note text."),
) -> None:
    """Set or update the note on a shopping list item."""

    async def _inner():
        async with _client() as client:
            return await shopping_list_set_note(client, item_id, note)

    _exec(_inner())


# --------------------------------------------------------------------- Recipe


@recipe_app.command("list")
def cmd_recipe_list(
    description_length: Annotated[
        str | None,
        typer.Option(
            "--description-length",
            metavar="N|full",
            help="Most characters of each description shown, as one line of plain text "
            "(0 leaves them out), or full for the whole description. Default: 100, and "
            "Grocy's records unchanged with --json.",
        ),
    ] = None,
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help="Show a whole description as plain, markdown or html (Grocy's own value). "
            "Default: plain text, and html with --json.",
        ),
    ] = None,
) -> None:
    """List all recipes, with the start of each description."""
    length = _description_length(description_length)
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await recipe_list_data(client, length, description_format)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await recipe_list(
                client,
                LIST_DESCRIPTION_LENGTH if length is None else length,
                description_format or "plain",
            )

    _exec(_inner())


@recipe_app.command("details")
def cmd_recipe_details(
    recipe: str = typer.Argument(..., help="Recipe name or ID."),
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help="Show the description as plain, markdown or html (Grocy's own value). "
            "Default: plain text, and html with --json.",
        ),
    ] = None,
) -> None:
    """Show details and ingredients for a recipe."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return with_description(
                    await _recipe_details_json(client, recipe), description_format
                )

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await recipe_details(client, recipe, description_format or "plain")

    _exec(_inner())


@recipe_app.command("fulfillment")
def cmd_recipe_fulfillment(recipe: str = typer.Argument(..., help="Recipe name or ID.")) -> None:
    """Check if a recipe can be fulfilled with current stock."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                recipe_id = await resolve_recipe(client, recipe)
                return await client.get_recipe_fulfillment(recipe_id)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await recipe_fulfillment(client, recipe)

    _exec(_inner())


@recipe_app.command("consume")
def cmd_recipe_consume(
    recipe: str = typer.Argument(..., help="Recipe name or ID."),
    allow_partial: bool = typer.Option(
        False,
        "--allow-partial",
        help="Consume what is in stock even when ingredients are short. Without it, nothing is "
        "consumed when an ingredient is short.",
    ),
) -> None:
    """Consume stock for all ingredients of a recipe."""

    async def _inner():
        async with _client() as client:
            return await recipe_consume(client, recipe, allow_partial)

    _exec(_inner())


@recipe_app.command("add-to-shopping-list")
def cmd_recipe_add_to_shopping_list(
    recipe: str = typer.Argument(..., help="Recipe name or ID."),
) -> None:
    """Add missing recipe ingredients to the shopping list."""

    async def _inner():
        async with _client() as client:
            return await recipe_add_to_shopping_list(client, recipe)

    _exec(_inner())


@recipe_app.command("create")
def cmd_recipe_create(
    name: str = typer.Argument(..., help="Recipe name."),
    description: str = typer.Option("", "--description", "-d", help="Recipe description."),
    ingredients: str = typer.Option(
        "[]",
        "--ingredients",
        "-i",
        help='JSON list of ingredients, e.g. \'[{"product_id": 1, "amount": 2}]\'.',
    ),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help="The description is given as markdown, plain (line breaks kept) or html.",
        ),
    ] = "markdown",
) -> None:
    """Create a new recipe."""
    parsed = _parse_json(ingredients, "--ingredients")

    async def _inner():
        async with _client() as client:
            return await recipe_create(
                client, name, description, parsed or None, description_format
            )

    _exec(_inner())


@recipe_app.command("create-by-name")
def cmd_recipe_create_by_name(
    name: str = typer.Argument(..., help="Recipe name."),
    description: str = typer.Option("", "--description", "-d", help="Recipe description."),
    ingredients: str = typer.Option(
        "[]",
        "--ingredients",
        "-i",
        help='JSON list of ingredients by product name or ID, e.g. \'[{"product": "Flour", '
        '"amount": 2}]\'.',
    ),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help="The description is given as markdown, plain (line breaks kept) or html.",
        ),
    ] = "markdown",
) -> None:
    """Create a recipe with its ingredients given by product name; none if a name is not found."""
    parsed = _parse_json(ingredients, "--ingredients")

    async def _inner():
        async with _client() as client:
            return await recipe_create_by_name(
                client, name, description, parsed or None, description_format
            )

    _exec(_inner())


@recipe_app.command("update")
def cmd_recipe_update(
    recipe: str = typer.Argument(..., help="Recipe name or ID."),
    name: str | None = typer.Option(None, "--name", help="New name."),
    description: str | None = typer.Option(None, "--description", "-d", help="New description."),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help="The description is given as markdown, plain (line breaks kept) or html.",
        ),
    ] = "markdown",
) -> None:
    """Update a recipe's name or description."""

    async def _inner():
        async with _client() as client:
            return await recipe_update(client, recipe, name, description, description_format)

    _exec(_inner())


@recipe_app.command("add-ingredient")
def cmd_recipe_add_ingredient(
    recipe: str = typer.Argument(..., help="Recipe name or ID."),
    product: str = typer.Argument(..., help="Product name."),
    amount: float = typer.Option(1.0, "--amount", "-a", help="Quantity."),
) -> None:
    """Add an ingredient to an existing recipe by product name."""

    async def _inner():
        async with _client() as client:
            return await recipe_add_ingredient(client, recipe, product, amount)

    _exec(_inner())


@recipe_app.command("remove-ingredient")
def cmd_recipe_remove_ingredient(
    position_id: int = typer.Argument(..., help="Recipe ingredient position ID."),
) -> None:
    """Remove an ingredient from a recipe."""

    async def _inner():
        async with _client() as client:
            return await recipe_remove_ingredient(client, position_id)

    _exec(_inner())


@recipe_app.command("consume-preview")
def cmd_recipe_consume_preview(
    recipe: str = typer.Argument(..., help="Recipe name or ID."),
) -> None:
    """Preview what stock would be consumed without actually consuming."""

    async def _inner():
        async with _client() as client:
            return await recipe_consume_preview(client, recipe)

    _exec(_inner())


# -------------------------------------------------------------------- Product


def _name_values(values: list[str] | None, label: str) -> dict[str, str] | None:
    """`NAME=VALUE` options as a mapping; the value may itself hold `=`."""
    if not values:
        return None
    mapping: dict[str, str] = {}
    for value in values:
        name, sep, text = value.partition("=")
        if not sep:
            raise typer.BadParameter("NAME=VALUE expected", param_hint=f"'{label}'")
        mapping[name] = text
    return mapping


def _field_text(record: dict, key: str) -> str | None:
    """A `--field` of a listed product as text, None when it has no value.

    `userfields.x` is read from its userfields, where an unset one is null.
    """
    holder, name = record, key
    if key.startswith("userfields."):
        holder, name = record.get("userfields") or {}, key.removeprefix("userfields.")
    value = holder.get(name)
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)


@product_app.command("list")
def cmd_product_list(
    fields: Annotated[
        list[str] | None,
        typer.Option(
            "--field",
            "-f",
            help="Key to show, repeatable, e.g. --field min_stock_amount --field userfields.notes.",
        ),
    ] = None,
    userfields_set: Annotated[
        list[str] | None,
        typer.Option(
            "--userfield-set", help="Only products with this userfield not empty; repeatable."
        ),
    ] = None,
    userfields_match: Annotated[
        list[str] | None,
        typer.Option(
            "--userfield-match",
            help="NAME=VALUE: VALUE is one of the userfield's comma-separated values; repeatable.",
        ),
    ] = None,
    userfields_contains: Annotated[
        list[str] | None,
        typer.Option(
            "--userfield-contains",
            help="NAME=TEXT: the userfield holds TEXT, ignoring case; repeatable.",
        ),
    ] = None,
) -> None:
    """List products, filtered by userfields; --json gives every key unless --field is given."""
    match = _name_values(userfields_match, "--userfield-match")
    contains = _name_values(userfields_contains, "--userfield-contains")

    async def _records(keys: list[str] | None) -> list[dict]:
        async with _client() as client:
            return await product_list_data(client, keys, userfields_set, match, contains)

    if _output_json:
        _exec_json(_records(fields))
        return

    async def _inner() -> str:
        shown = list(fields or [])
        records = await _records(["id", "name", *shown])
        if not records:
            return "No products found."
        lines = []
        for record in records:
            values = ((key, _field_text(record, key)) for key in shown)
            extra = "".join(f"; {key}: {text}" for key, text in values if text is not None)
            lines.append(f"{record.get('name')} (ID {record.get('id')}){extra}")
        return "\n".join(lines)

    _exec(_inner())


@product_app.command("create")
def cmd_product_create(
    name: str = typer.Argument(..., help='Product name, generic first, e.g. "Milk, whole".'),
    stock_unit: str = typer.Option(
        ...,
        "--stock-unit",
        help="Stock unit, name or ID; it cannot be changed once there is stock.",
    ),
    location: str = typer.Option(..., "--location", help="Default location, name or ID."),
    product_group: str | None = typer.Option(
        None, "--product-group", help="Product group, name or ID."
    ),
    default_best_before_days: int | None = typer.Option(
        None, "--default-best-before-days", help="Default best-before days; -1 never expires."
    ),
    min_stock_amount: float | None = typer.Option(
        None, "--min-stock-amount", help="Minimum stock amount."
    ),
    userfields: str | None = typer.Option(
        None, "--userfields", help='JSON object of userfields, e.g. \'{"notes": "organic"}\'.'
    ),
    force: bool = typer.Option(
        False, "--force", help="Create even if a product with a near-duplicate name exists."
    ),
) -> None:
    """Create a complete product: unit, location and group checked, duplicates refused.

    With a near-duplicate name nothing is created: the candidates are named and the command
    fails; use one of them, or pass --force.
    """
    parsed = _parse_json(userfields, "--userfields") if userfields is not None else None
    if parsed is not None and not isinstance(parsed, dict):
        raise typer.BadParameter("a JSON object expected", param_hint="'--userfields'")

    async def _inner() -> dict:
        async with _client() as client:
            return await product_create_data(
                client,
                name,
                stock_unit,
                location,
                product_group,
                default_best_before_days,
                min_stock_amount,
                parsed,
                force,
            )

    result = _run_or_exit(_inner())
    if _output_json:
        typer.echo(json.dumps(result, default=str))
    elif result["created"]:
        group = f", group {result['product_group']}" if result.get("product_group") else ""
        typer.echo(
            f"Created product '{result['name']}' (ID {result['product_id']}): unit "
            f"{result['stock_unit']}, location {result['location']}{group}."
        )
    else:
        typer.echo(
            "Not created: a product with the same or a very similar name exists. Use it, or "
            "pass --force.",
            err=True,
        )
        for item in result["duplicates"]:
            typer.echo(f"  {item['name']} (ID {item['product_id']}): {item['reason']}", err=True)
    if result.get("warning"):
        typer.echo(f"Warning: {result['warning']}", err=True)
    if not result["created"] or result.get("warning"):
        raise typer.Exit(1)


@product_app.command("copy")
def cmd_product_copy(
    product: str = typer.Argument(..., help="Product to copy, name or ID."),
    name: str | None = typer.Option(
        None, "--name", help='Name of the copy; Grocy\'s "Copy of ..." by default.'
    ),
) -> None:
    """Copy a product's definition into a new product. Requires Grocy 4.7.1 or newer.

    The settings and the product's own unit conversions are copied; stock, barcodes and
    userfields are not. If the rename fails, the copy is kept: rename it, do not copy again.
    """

    async def _inner() -> dict:
        async with _client() as client:
            return await product_copy_data(client, product, name)

    result = _run_or_exit(_inner())
    if _output_json:
        typer.echo(json.dumps(result, default=str))
    else:
        typer.echo(
            f"Copied product {result['source_id']} to '{result['name']}' (ID "
            f"{result['product_id']}); stock, barcodes and userfields are not copied."
        )
    if result.get("rename_error"):
        typer.echo(f"Error: {result['rename_error']}", err=True)
        raise typer.Exit(1)


# ---------------------------------------------------------------------- Chore


@chore_app.command("list")
def cmd_chore_list() -> None:
    """List all chores."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await client.get_chores()

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await chore_list(client)

        _exec(_inner())


@chore_app.command("overdue")
def cmd_chore_overdue() -> None:
    """Show overdue chores."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await _chore_overdue_json(client)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await chore_overdue(client)

    _exec(_inner())


@chore_app.command("execute")
def cmd_chore_execute(
    chore: str = typer.Argument(..., help="Chore name or ID."),
    done_by: int | None = typer.Option(None, "--done-by", help="User ID who completed the chore."),
    tracked_time: str | None = typer.Option(
        None,
        "--tracked-time",
        help="When it was done: a date, or a date and time in Grocy's local time or with Z or "
        "an offset; now if unset.",
    ),
) -> None:
    """Mark a chore as done."""

    async def _inner():
        async with _client() as client:
            return await chore_execute(client, chore, done_by, tracked_time)

    _exec(_inner())


@chore_app.command("undo")
def cmd_chore_undo(chore: str = typer.Argument(..., help="Chore name or ID.")) -> None:
    """Undo the most recent execution of a chore."""

    async def _inner():
        async with _client() as client:
            return await chore_undo(client, chore)

    _exec(_inner())


@chore_app.command("create")
def cmd_chore_create(
    name: str = typer.Argument(..., help="Chore name."),
    period_type: str = typer.Option(
        "manually",
        "--period-type",
        help="manually (no schedule), hourly, daily, weekly, monthly, yearly or adaptive.",
    ),
    period_interval: int = typer.Option(
        1, "--period-interval", min=1, help="Every this many hours, days, weeks, months or years."
    ),
    weekday: Annotated[
        list[str] | None,
        typer.Option("--weekday", help="Day name for weekly chores; repeat for several days."),
    ] = None,
    day_of_month: int | None = typer.Option(
        None, "--day-of-month", min=1, max=31, help="Day for monthly chores."
    ),
    start_date: str | None = typer.Option(
        None, "--start-date", help="First due date (YYYY-MM-DD); now on the Grocy server if unset."
    ),
    description: str = typer.Option("", "--description", help="Description of the chore."),
) -> None:
    """Create a new chore, optionally on a schedule."""

    async def _inner():
        async with _client() as client:
            return await chore_create(
                client,
                name,
                period_type,
                period_interval,
                weekday,
                day_of_month,
                start_date,
                description,
            )

    _exec(_inner())


# ------------------------------------------------------------------- Location


@location_app.command("list")
def cmd_location_list() -> None:
    """List all storage locations."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await client.get_objects("locations")

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await location_list(client)

        _exec(_inner())


@location_app.command("create")
def cmd_location_create(
    name: str = typer.Argument(..., help="Location name."),
    is_freezer: bool = typer.Option(False, "--is-freezer", help="Mark as a freezer location."),
    description: str = typer.Option("", "--description", "-d", help="Optional description."),
) -> None:
    """Create a new storage location."""

    async def _inner():
        async with _client() as client:
            return await location_create(client, name, is_freezer, description)

    _exec(_inner())


# ----------------------------------------------------------------------- Task


@task_app.command("list")
def cmd_task_list(
    show_done: bool = typer.Option(False, "--show-done", help="Include completed tasks."),
) -> None:
    """List tasks."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await _task_list_json(client, show_done)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await task_list(client, show_done)

        _exec(_inner())


@task_app.command("create")
def cmd_task_create(
    name: str = typer.Argument(..., help="Task name."),
    due_date: str | None = typer.Option(None, "--due-date", help="Due date (YYYY-MM-DD)."),
    assigned_to: int | None = typer.Option(None, "--assigned-to", help="User ID to assign to."),
    description: str = typer.Option("", "--description", "-d", help="Task description."),
) -> None:
    """Create a new task."""

    async def _inner():
        async with _client() as client:
            return await task_create(client, name, due_date, assigned_to, description)

    _exec(_inner())


@task_app.command("complete")
def cmd_task_complete(
    task_id: int = typer.Argument(..., help="Task ID to complete."),
    done_time: str | None = typer.Option(
        None,
        "--done-time",
        help="When it was done, in Grocy's local time or with Z or an offset; now if unset.",
    ),
) -> None:
    """Mark a task as done."""

    async def _inner():
        async with _client() as client:
            return await task_complete(client, task_id, done_time)

    _exec(_inner())


@task_app.command("undo")
def cmd_task_undo(
    task_id: int = typer.Argument(..., help="Task ID to mark as not done."),
) -> None:
    """Mark a task as not done again."""

    async def _inner():
        async with _client() as client:
            return await task_undo(client, task_id)

    _exec(_inner())


@task_app.command("delete")
def cmd_task_delete(
    task_id: int = typer.Argument(..., help="Task ID to delete."),
) -> None:
    """Delete a task."""

    async def _inner():
        async with _client() as client:
            return await task_delete(client, task_id)

    _exec(_inner())


# ------------------------------------------------------------------ Meal plan


@meal_plan_app.command("list")
def cmd_meal_plan_list() -> None:
    """List all meal plan entries."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await client.get_objects("meal_plan")

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await meal_plan_list(client)

        _exec(_inner())


@meal_plan_app.command("add")
def cmd_meal_plan_add(
    day: str = typer.Argument(..., help="Date (YYYY-MM-DD)."),
    recipe: str | None = typer.Option(None, "--recipe", "-r", help="Recipe name or ID."),
    note: str = typer.Option("", "--note", "-n", help="Free-text note."),
    type: str = typer.Option("", "--type", help="Meal type (e.g. recipe, note)."),
    servings: float | None = typer.Option(
        None, "--servings", help="Servings to plan the recipe at; its base servings by default."
    ),
) -> None:
    """Add an entry to the meal plan."""

    async def _inner():
        async with _client() as client:
            return await meal_plan_add(client, day, recipe, note, type, servings)

    _exec(_inner())


@meal_plan_app.command("remove")
def cmd_meal_plan_remove(
    entry_id: int = typer.Argument(..., help="Meal plan entry ID."),
) -> None:
    """Remove a meal plan entry."""

    async def _inner():
        async with _client() as client:
            return await meal_plan_remove(client, entry_id)

    _exec(_inner())


@meal_plan_app.command("add-to-shopping-list")
def cmd_meal_plan_add_to_shopping_list(
    start_date: str | None = typer.Option(
        None,
        "--start-date",
        help="First day (YYYY-MM-DD); today on the Grocy server, and no earlier.",
    ),
    end_date: str | None = typer.Option(
        None, "--end-date", help="Last day (YYYY-MM-DD); the end of the plan by default."
    ),
    list_id: int = typer.Option(1, "--list-id", help="Shopping list to put the amounts on."),
) -> None:
    """Put what the planned meals need beyond stock on a list, in one step.

    `grocy workflow meal-plan-shopping-preview` shows the amounts first.
    """

    async def _inner():
        async with _client() as client:
            return await meal_plan_add_to_shopping_list(client, start_date, end_date, list_id)

    _exec(_inner())


@meal_plan_app.command("summary")
def cmd_meal_plan_summary(
    start_date: str | None = typer.Option(None, "--start-date", help="Start date (YYYY-MM-DD)."),
    end_date: str | None = typer.Option(None, "--end-date", help="End date (YYYY-MM-DD)."),
    section_id: int | None = typer.Option(
        None, "--section-id", help="Optional meal-plan section ID."
    ),
) -> None:
    """Summarize meal-plan entries across a date range, optionally filtered by section."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await meal_plan_summary_data(client, start_date, end_date, section_id)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await meal_plan_summary(client, start_date, end_date, section_id)

    _exec(_inner())


# -------------------------------------------------------------------- Catalog


@catalog_app.command("list")
def cmd_catalog_list(
    entity: str = typer.Argument(
        ..., help="Catalog entity, as Grocy names it: shopping_lists, quantity_units, ..."
    ),
    query: str | None = typer.Argument(None, help="Optional query filter."),
    description_length: int = typer.Option(
        LIST_DESCRIPTION_LENGTH,
        "--description-length",
        min=0,
        help="Most characters of each description shown; 0 leaves them out.",
    ),
) -> None:
    """List supported catalog and metadata entities."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await catalog_list_data(client, entity, query)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await catalog_list(client, entity, query, description_length)

    _exec(_inner())


@catalog_app.command("details")
def cmd_catalog_details(
    entity: str = typer.Argument(..., help="Catalog entity, e.g. shopping_lists."),
    obj_id: int = typer.Argument(..., help="Object ID."),
) -> None:
    """Show details for a supported catalog entity record."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await catalog_details_data(client, entity, obj_id)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await catalog_details(client, entity, obj_id)

    _exec(_inner())


@catalog_app.command("create")
def cmd_catalog_create(
    entity: str = typer.Argument(..., help="Writable catalog entity, e.g. product_groups."),
    data: str = typer.Argument(..., help="JSON object for the new record."),
) -> None:
    """Create a supported catalog entity record."""
    parsed = _parse_json(data, "data")

    async def _inner():
        async with _client() as client:
            return await catalog_create(client, entity, parsed)

    _exec(_inner())


@catalog_app.command("update")
def cmd_catalog_update(
    entity: str = typer.Argument(..., help="Writable catalog entity, e.g. product_groups."),
    obj_id: int = typer.Argument(..., help="Object ID."),
    data: str = typer.Argument(..., help="JSON object with updated fields."),
) -> None:
    """Update a supported catalog entity record."""
    parsed = _parse_json(data, "data")

    async def _inner():
        async with _client() as client:
            return await catalog_update(client, entity, obj_id, parsed)

    _exec(_inner())


# -------------------------------------------------------------------- Battery


@battery_app.command("list")
def cmd_battery_list() -> None:
    """List batteries with next estimated charge time."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await battery_list_data(client)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await battery_list(client)

    _exec(_inner())


@battery_app.command("details")
def cmd_battery_details(battery: str = typer.Argument(..., help="Battery name or ID.")) -> None:
    """Show detailed battery information."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await battery_details_data(client, battery)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await battery_details(client, battery)

    _exec(_inner())


@battery_app.command("due")
def cmd_battery_due(
    days: int = typer.Option(7, "--days", help="Include batteries due within this many days."),
) -> None:
    """Show batteries that are due soon."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await battery_due_data(client, days)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await battery_due(client, days)

    _exec(_inner())


@battery_app.command("overdue")
def cmd_battery_overdue() -> None:
    """Show batteries that are already overdue."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await battery_overdue_data(client)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await battery_overdue(client)

    _exec(_inner())


@battery_app.command("charge")
def cmd_battery_charge(
    battery: str = typer.Argument(..., help="Battery name or ID."),
    tracked_time: str | None = typer.Option(
        None,
        "--tracked-time",
        help="When it was charged, in Grocy's local time or with Z or an offset; now if unset.",
    ),
) -> None:
    """Track a battery charge cycle."""

    async def _inner():
        async with _client() as client:
            return await battery_charge(client, battery, tracked_time)

    _exec(_inner())


@battery_app.command("history")
def cmd_battery_history(battery: str = typer.Argument(..., help="Battery name or ID.")) -> None:
    """Show charge-cycle history for a battery."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await battery_history_data(client, battery)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await battery_history(client, battery)

    _exec(_inner())


@battery_app.command("undo-cycle")
def cmd_battery_undo_cycle(
    cycle_id: int = typer.Argument(..., help="Battery charge-cycle ID."),
) -> None:
    """Undo a battery charge cycle."""

    async def _inner():
        async with _client() as client:
            return await battery_undo_cycle(client, cycle_id)

    _exec(_inner())


@battery_app.command("create")
def cmd_battery_create(
    name: str = typer.Argument(..., help="Battery name."),
    used_in: str = typer.Option("", "--used-in", help="What this battery is used in."),
    charge_interval_days: int = typer.Option(
        0, "--charge-interval-days", help="Charge interval in days."
    ),
    description: str = typer.Option("", "--description", "-d", help="Optional description."),
) -> None:
    """Create a new battery."""

    async def _inner():
        async with _client() as client:
            return await battery_create(client, name, used_in, charge_interval_days, description)

    _exec(_inner())


@battery_app.command("update")
def cmd_battery_update(
    battery: str = typer.Argument(..., help="Battery name or ID."),
    name: str | None = typer.Option(None, "--name", help="New battery name."),
    used_in: str | None = typer.Option(None, "--used-in", help="Updated usage text."),
    charge_interval_days: int | None = typer.Option(
        None, "--charge-interval-days", help="Updated interval."
    ),
    description: str | None = typer.Option(
        None, "--description", "-d", help="Updated description."
    ),
) -> None:
    """Update a battery."""

    async def _inner():
        async with _client() as client:
            return await battery_update(
                client, battery, name, used_in, charge_interval_days, description
            )

    _exec(_inner())


# ------------------------------------------------------------------ Equipment


@equipment_app.command("list")
def cmd_equipment_list(
    description_length: Annotated[
        str | None,
        typer.Option(
            "--description-length",
            metavar="N|full",
            help="Most characters of each description shown, as one line of plain text "
            "(0 leaves them out), or full for the whole description. Default: 100, and "
            "Grocy's records unchanged with --json.",
        ),
    ] = None,
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help="Show a whole description as plain, markdown or html (Grocy's own value). "
            "Default: plain text, and html with --json.",
        ),
    ] = None,
) -> None:
    """List equipment, with the start of each description."""
    length = _description_length(description_length)
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await equipment_list_data(client, length, description_format)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await equipment_list(
                client,
                LIST_DESCRIPTION_LENGTH if length is None else length,
                description_format or "plain",
            )

    _exec(_inner())


@equipment_app.command("details")
def cmd_equipment_details(
    equipment: str = typer.Argument(..., help="Equipment name or ID."),
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help="Show the description as plain, markdown or html (Grocy's own value). "
            "Default: plain text, and html with --json.",
        ),
    ] = None,
) -> None:
    """Show detailed equipment information."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await equipment_details_data(client, equipment, description_format)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await equipment_details(client, equipment, description_format or "plain")

    _exec(_inner())


@equipment_app.command("create")
def cmd_equipment_create(
    name: str = typer.Argument(..., help="Equipment name."),
    description: str = typer.Option("", "--description", "-d", help="Optional description."),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help="The description is given as markdown, plain (line breaks kept) or html.",
        ),
    ] = "markdown",
) -> None:
    """Create a new equipment item."""

    async def _inner():
        async with _client() as client:
            return await equipment_create(client, name, description, description_format)

    _exec(_inner())


@equipment_app.command("update")
def cmd_equipment_update(
    equipment: str = typer.Argument(..., help="Equipment name or ID."),
    name: str | None = typer.Option(None, "--name", help="Updated name."),
    description: str | None = typer.Option(
        None, "--description", "-d", help="Updated description."
    ),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help="The description is given as markdown, plain (line breaks kept) or html.",
        ),
    ] = "markdown",
) -> None:
    """Update an equipment item."""

    async def _inner():
        async with _client() as client:
            return await equipment_update(client, equipment, name, description, description_format)

    _exec(_inner())


# ------------------------------------------------------------------- Calendar


@calendar_app.command("summary")
def cmd_calendar_summary(
    start_date: str | None = typer.Option(None, "--start-date", help="Start date (YYYY-MM-DD)."),
    end_date: str | None = typer.Option(None, "--end-date", help="End date (YYYY-MM-DD)."),
) -> None:
    """Summarize chores, batteries, tasks, and meal-plan entries in one read-only view."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await calendar_summary_data(client, start_date, end_date)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await calendar_summary(client, start_date, end_date)

    _exec(_inner())


@calendar_app.command("ical")
def cmd_calendar_ical() -> None:
    """Return the raw iCal export for Grocy."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return {"content": await calendar_ical(client)}

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await calendar_ical(client)

    _exec(_inner())


@calendar_app.command("sharing-link")
def cmd_calendar_sharing_link() -> None:
    """Show the public iCal sharing link."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await client.get_calendar_sharing_link()

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await calendar_sharing_link(client)

    _exec(_inner())


# ----------------------------------------------------------------------- File


@file_app.command("download")
def cmd_file_download(
    group: str = typer.Argument(..., help="Grocy file group."),
    file_name: str = typer.Argument(..., help="Plain file name as shown by Grocy."),
    output: str | None = typer.Option(None, "--output", "-o", help="Optional output path."),
    force_picture: bool = typer.Option(False, "--force-picture", help="Force serve as picture."),
    best_fit_width: int | None = typer.Option(
        None, "--best-fit-width", help="Best-fit width for picture downloads."
    ),
    best_fit_height: int | None = typer.Option(
        None, "--best-fit-height", help="Best-fit height for picture downloads."
    ),
) -> None:
    """Download a file from a Grocy file group."""
    try:

        async def _inner():
            async with _client() as client:
                return await file_download_data(
                    client, group, file_name, force_picture, best_fit_width, best_fit_height
                )

        data = _run(_inner())
        if output:
            _write_downloaded_file(output, data["content_base64"])
        if _output_json:
            typer.echo(json.dumps(data))
        elif output:
            typer.echo(f"Downloaded file '{file_name}' from group '{group}' to {output}.")
        else:
            typer.echo(
                f"Downloaded file '{file_name}' from group '{group}' "
                f"({data.get('content_type') or 'application/octet-stream'})."
            )
    except GrocyError as e:
        if _output_json:
            typer.echo(json.dumps({"error": str(e)}))
        else:
            typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(1)


@file_app.command("upload")
def cmd_file_upload(
    group: str = typer.Argument(..., help="Grocy file group."),
    file_name: str = typer.Argument(..., help="File name to store in Grocy."),
    path: str = typer.Argument(..., help="Local file path to upload."),
) -> None:
    """Upload a file into a Grocy file group."""
    content_base64 = _read_file_base64(path)
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await file_upload_data(client, group, file_name, content_base64)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await file_upload(client, group, file_name, content_base64)

    _exec(_inner())


@file_app.command("delete")
def cmd_file_delete(
    group: str = typer.Argument(..., help="Grocy file group."),
    file_name: str = typer.Argument(..., help="Plain file name."),
) -> None:
    """Delete a file from a Grocy file group."""

    async def _inner():
        async with _client() as client:
            return await file_delete(client, group, file_name)

    _exec(_inner())


# ---------------------------------------------------------------------- Print


@print_app.command("stock-entry-label")
def cmd_print_stock_entry_label(
    entry_id: int = typer.Argument(..., help="Stock entry ID."),
) -> None:
    """Trigger printing of a stock-entry label."""

    async def _inner():
        async with _client() as client:
            return await print_stock_entry_label(client, entry_id)

    _exec(_inner())


@print_app.command("product-label")
def cmd_print_product_label(
    product: str = typer.Argument(..., help="Product name or ID."),
) -> None:
    """Trigger printing of a product label."""

    async def _inner():
        async with _client() as client:
            return await print_product_label(client, product)

    _exec(_inner())


@print_app.command("recipe-label")
def cmd_print_recipe_label(
    recipe: str = typer.Argument(..., help="Recipe name or ID."),
) -> None:
    """Trigger printing of a recipe label."""

    async def _inner():
        async with _client() as client:
            return await print_recipe_label(client, recipe)

    _exec(_inner())


@print_app.command("chore-label")
def cmd_print_chore_label(
    chore: str = typer.Argument(..., help="Chore name or ID."),
) -> None:
    """Trigger printing of a chore label."""

    async def _inner():
        async with _client() as client:
            return await print_chore_label(client, chore)

    _exec(_inner())


@print_app.command("battery-label")
def cmd_print_battery_label(
    battery: str = typer.Argument(..., help="Battery name or ID."),
) -> None:
    """Trigger printing of a battery label."""

    async def _inner():
        async with _client() as client:
            return await print_battery_label(client, battery)

    _exec(_inner())


@print_app.command("shopping-list-thermal")
def cmd_print_shopping_list_thermal() -> None:
    """Trigger thermal printing of the shopping list."""

    async def _inner():
        async with _client() as client:
            return await print_shopping_list_thermal(client)

    _exec(_inner())


# ------------------------------------------------------------------- Discover


@discover_app.command("candidates")
def cmd_discover_candidates(
    entity: str = typer.Argument(..., help="One of products, recipes, chores, locations, tasks."),
    query: str = typer.Argument(..., help="Search query."),
    limit: int = typer.Option(10, "--limit", help="Maximum candidates to return."),
    description_length: int = typer.Option(
        LIST_DESCRIPTION_LENGTH,
        "--description-length",
        min=0,
        help="Most characters of each description shown; 0 leaves them out.",
    ),
) -> None:
    """Search one of the high-value Grocy entities for candidate matches."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await discover_candidates_data(
                    client, entity, query, limit, description_length
                )

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await discover_candidates(client, entity, query, limit, description_length)

    _exec(_inner())


@discover_app.command("describe")
def cmd_discover_describe(
    entity: str = typer.Argument(..., help="Grocy entity name."),
) -> None:
    """Describe a Grocy entity and its discovered fields."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await discover_describe_data(client, entity)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await discover_describe(client, entity)

    _exec(_inner())


@discover_app.command("fields")
def cmd_discover_fields(
    entity: str = typer.Argument(..., help="Grocy entity name."),
) -> None:
    """List discovered fields for a Grocy entity."""
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await discover_fields_data(client, entity)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await discover_fields(client, entity)

    _exec(_inner())


# --------------------------------------------------------------------- System


@system_app.command("info")
def cmd_system_info() -> None:
    """Show Grocy system information."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                now = await client.get_system_time()
                return {
                    **await client.get_system_info(),
                    "timezone": now.get("timezone"),
                    "time_local": now.get("time_local"),
                }

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await system_info(client)

        _exec(_inner())


# --------------------------------------------------------------------- Entity


@entity_app.command("list")
def cmd_entity_list(
    entity: str = typer.Argument(..., help="Entity type (e.g. 'products')."),
) -> None:
    """List all objects of a Grocy entity type."""
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await client.get_objects(entity)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await entity_list(client, entity)

        _exec(_inner())


@entity_app.command("create")
def cmd_entity_create(
    entity: str = typer.Argument(..., help="Entity type (e.g. 'products')."),
    data: str = typer.Argument(..., help='JSON fields, e.g. \'{"name": "Pantry"}\'.'),
) -> None:
    """Create an object of any Grocy entity type; prefer the commands of its own group."""
    parsed = _parse_json(data, "data")

    async def _inner():
        async with _client() as client:
            return await entity_create(client, entity, parsed or None)

    _exec(_inner())


@entity_app.command("update")
def cmd_entity_update(
    entity: str = typer.Argument(..., help="Entity type (e.g. 'products')."),
    obj_id: int = typer.Argument(..., help="Object ID."),
    data: str = typer.Argument(..., help="JSON fields to change; the others stay as they are."),
) -> None:
    """Update an object of any Grocy entity type; userfields go through set-userfields."""
    parsed = _parse_json(data, "data")

    async def _inner():
        async with _client() as client:
            return await entity_update(client, entity, obj_id, parsed)

    _exec(_inner())


@entity_app.command("delete")
def cmd_entity_delete(
    entity: str = typer.Argument(..., help="Entity type (e.g. 'products')."),
    obj_id: int = typer.Argument(..., help="Object ID."),
) -> None:
    """Delete an object of any Grocy entity type. This cannot be undone."""

    async def _inner():
        async with _client() as client:
            return await entity_delete(client, entity, obj_id)

    _exec(_inner())


@entity_app.command("set-userfields")
def cmd_entity_set_userfields(
    entity: str = typer.Argument(..., help="Entity type (e.g. 'products')."),
    obj_id: int = typer.Argument(..., help="Object ID."),
    data: str = typer.Argument(
        ..., help='Userfield values, e.g. \'{"ai_notes": "Prefer paprika"}\'.'
    ),
) -> None:
    """Set custom userfield values on an object; only the userfields given change."""
    parsed = _parse_json(data, "data")

    async def _inner():
        async with _client() as client:
            return await entity_set_userfields(client, entity, obj_id, parsed)

    _exec(_inner())


# ------------------------------------------------------------------- Workflow


@workflow_app.command("match-products-preview")
def cmd_workflow_match_products_preview(
    items: str = typer.Argument(
        ...,
        help="JSON array of normalized input items, e.g. "
        '\'[{"label": "whole milk", "quantity": 2, "barcode": "123"}]\'',
    ),
) -> None:
    """Preview product matches for chat- or vision-produced shopping items."""
    parsed_items = _parse_json(items, "items")
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await workflow_match_products_preview_data(client, parsed_items)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await workflow_match_products_preview(client, parsed_items)

        _exec(_inner())


@workflow_app.command("stock-intake-preview")
def cmd_workflow_stock_intake_preview(
    items: str = typer.Argument(
        ...,
        help="JSON array of normalized input items before confirming Grocy product IDs.",
    ),
) -> None:
    """Preview how external items would map into Grocy stock additions."""
    parsed_items = _parse_json(items, "items")
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await workflow_stock_intake_preview_data(client, parsed_items)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await workflow_stock_intake_preview(client, parsed_items)

        _exec(_inner())


@workflow_app.command("stock-intake-apply")
def cmd_workflow_stock_intake_apply(
    items: str = typer.Argument(
        ...,
        help='JSON array of confirmed items, e.g. \'[{"product_id": 12, "amount": 2}]\'',
    ),
) -> None:
    """Apply confirmed stock additions using explicit Grocy product IDs."""
    parsed_items = _parse_json(items, "items")
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await workflow_stock_intake_apply_data(client, parsed_items)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await workflow_stock_intake_apply(client, parsed_items)

        _exec(_inner())


@workflow_app.command("stock-apply")
def cmd_workflow_stock_apply(
    actions: str = typer.Argument(
        ...,
        help=(
            "JSON array of stock actions, e.g. "
            '\'[{"action": "consume", "product": "Milk", "amount": 1}]\''
        ),
    ),
) -> None:
    """Apply a batch of consume/open/inventory/transfer actions; failures do not abort the rest."""
    parsed_actions = _parse_json(actions, "actions")
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await workflow_stock_apply_data(client, parsed_actions)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await workflow_stock_apply(client, parsed_actions)

        _exec(_inner())


@workflow_app.command("shopping-reconcile-preview")
def cmd_workflow_shopping_reconcile_preview(
    items: str = typer.Argument(
        ...,
        help='JSON array of confirmed purchased items, e.g. \'[{"product_id": 12, "amount": 2}]\'',
    ),
    list_id: int = typer.Option(1, "--list-id", "-l", help="Shopping list ID."),
) -> None:
    """Preview shopping-list removals and amount reductions after a purchase."""
    parsed_items = _parse_json(items, "items")
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await workflow_shopping_reconcile_preview_data(client, parsed_items, list_id)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await workflow_shopping_reconcile_preview(client, parsed_items, list_id)

        _exec(_inner())


@workflow_app.command("shopping-reconcile-apply")
def cmd_workflow_shopping_reconcile_apply(
    actions: str = typer.Argument(
        ...,
        help="JSON array of explicit shopping-list actions from the preview output.",
    ),
) -> None:
    """Apply explicit shopping-list reconciliation actions."""
    parsed_actions = _parse_json(actions, "actions")
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await workflow_shopping_reconcile_apply_data(client, parsed_actions)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await workflow_shopping_reconcile_apply(client, parsed_actions)

        _exec(_inner())


@workflow_app.command("meal-plan-shopping-preview")
def cmd_workflow_meal_plan_shopping_preview(
    start_date: str | None = typer.Option(
        None,
        "--start-date",
        help="First day (YYYY-MM-DD); today on the Grocy server, and no earlier.",
    ),
    end_date: str | None = typer.Option(
        None, "--end-date", help="Last day (YYYY-MM-DD); the end of the plan by default."
    ),
    list_id: int = typer.Option(1, "--list-id", help="Shopping list the actions write to."),
) -> None:
    """Preview what the planned meals need beyond stock and the lists; writes nothing."""

    async def _preview():
        async with _client() as client:
            return await workflow_meal_plan_shopping_preview_data(
                client, start_date, end_date, list_id
            )

    if _output_json:
        _exec_json(_preview())
        return

    async def _inner():
        return workflow_meal_plan_shopping_preview_text(await _preview())

    _exec(_inner())


@workflow_app.command("meal-plan-shopping-apply")
def cmd_workflow_meal_plan_shopping_apply(
    actions: str = typer.Argument(
        ..., help="JSON array of the actions from the preview output, as confirmed."
    ),
) -> None:
    """Write the confirmed actions of a meal-plan shopping preview exactly."""
    parsed_actions = _parse_json(actions, "actions")

    async def _apply():
        async with _client() as client:
            return await workflow_meal_plan_shopping_apply_data(client, parsed_actions)

    if _output_json:
        _exec_json(_apply())
        return

    async def _inner():
        result = await _apply()
        return f"Meal-plan shopping applied for {result['applied_count']} action(s)."

    _exec(_inner())


def main() -> None:
    """Entry point for the grocy CLI."""
    app()
