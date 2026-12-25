"""Typer CLI application for Grocy MCP."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from grocy_mcp import __version__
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
    workflow_meal_plan_shopping_preview_data,
    workflow_meal_plan_shopping_preview_text,
)
from grocy_mcp.core.product_merge import product_merge, product_merge_preview
from grocy_mcp.core.products import (
    product_barcode_lookup,
    product_barcode_lookup_data,
    product_copy_data,
    product_create_data,
    product_details,
    product_details_data,
    product_list_data,
)
from grocy_mcp.core.recipes import (
    recipe_add_ingredient,
    recipe_add_to_shopping_list,
    recipe_add_to_shopping_list_preview_data,
    recipe_add_to_shopping_list_preview_text,
    recipe_consume,
    recipe_consume_preview,
    recipe_copy,
    recipe_create,
    recipe_create_by_name,
    recipe_details,
    recipe_fulfillment,
    recipe_fulfillment_data,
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
from grocy_mcp.core.shopping_needs import workflow_meal_plan_shopping_apply_data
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
from grocy_mcp.core.stock_journal import booking_place_names, newest_first, stock_journal
from grocy_mcp.core.stock_usage import stock_usage_stats_data
from grocy_mcp.core.system import (
    entity_create,
    entity_delete,
    entity_details,
    entity_details_data,
    entity_list,
    entity_list_data,
    entity_set_userfields,
    entity_update,
    system_info,
    system_user_list,
    system_user_list_data,
)
from grocy_mcp.core.tasks import task_complete, task_create, task_delete, task_list, task_undo
from grocy_mcp.core.utils import format_amount, format_due_date, parse_datetime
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
stock_app = typer.Typer(
    help="Stock: what is stored where; add, consume, move, open and correct it."
)
shopping_list_app = typer.Typer(help="Shopping lists: view items, add, change and remove them.")
recipe_app = typer.Typer(
    help="Recipes: view, check against stock, cook, put on a list, create and edit."
)
product_app = typer.Typer(help="Products: list, details, create, copy and merge.")
chore_app = typer.Typer(help="Chores: list, mark done, undo and create.")
location_app = typer.Typer(help="Storage locations: list and create.")
task_app = typer.Typer(help="Tasks: list, create, complete, undo and delete.")
meal_plan_app = typer.Typer(help="The meal plan: list, add and remove meals, and shop for them.")
catalog_app = typer.Typer(
    help="Catalog entities: shopping lists, stores, units, product groups and the like."
)
battery_app = typer.Typer(help="Batteries: list, track charges, create and update.")
equipment_app = typer.Typer(help="Equipment: list, show, create and update.")
calendar_app = typer.Typer(help="Calendar: what is planned, and Grocy's iCal calendar.")
file_app = typer.Typer(help="Files that Grocy stores: download, upload and delete.")
print_app = typer.Typer(help="Printing labels and the shopping list on Grocy's printers.")
discover_app = typer.Typer(help="Discovery: find names, and the entities and fields Grocy has.")
system_app = typer.Typer(help="System: Grocy's version, time zone, local time and users.")
entity_app = typer.Typer(
    help="Any Grocy entity: list, details, create, update, delete and set userfields."
)
workflow_app = typer.Typer(
    help="Workflows: preview, then apply, for receipts, purchases and meal plans."
)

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


def _fail(message: str, exit_code: int = 1) -> NoReturn:
    """Print an error, on stderr or with `--json` as `{"error": ...}` on stdout, and exit."""
    if _output_json:
        typer.echo(json.dumps({"error": message}))
    else:
        typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(exit_code)


def _run_or_exit(coro):
    """Run the coroutine and return its result; a GrocyError ends the command with `_fail`."""
    try:
        return _run(coro)
    except GrocyError as e:
        _fail(str(e))


def _exec(coro) -> None:
    """Run the coroutine and print the text it returns.

    With `--json`, for a command without data of its own to print, the text is `{"result": ...}`,
    as FastMCP gives the text of the same tool as structured output.
    """
    text = _run_or_exit(coro)
    typer.echo(json.dumps({"result": text}) if _output_json else text)


def _exec_json(coro) -> None:
    """Run the coroutine and print the result as a JSON string."""
    typer.echo(json.dumps(_run_or_exit(coro), default=str))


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


def _parse_json(value: str, label: str) -> object:
    """Parse a JSON string with a clear error on failure."""
    try:
        return json.loads(value)
    except json.JSONDecodeError as e:
        _fail(f"invalid JSON for {label}: {e}", exit_code=2)


def _json_object(value: str, label: str) -> dict:
    """The JSON object an argument holds; anything else ends the command, as in the MCP tools."""
    parsed = _parse_json(value, label)
    if not isinstance(parsed, dict):
        _fail(f"{label} must be a JSON object", exit_code=2)
    return parsed


def _json_array(value: str, label: str) -> list[dict]:
    """The JSON array of objects an argument holds, like `_json_object`."""
    parsed = _parse_json(value, label)
    if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
        _fail(f"{label} must be a JSON array of objects", exit_code=2)
    return parsed


def _read_file_base64(path: str) -> str:
    """Read a local file and return base64 content."""
    try:
        content = Path(path).read_bytes()
    except OSError as e:
        _fail(f"Cannot read '{path}': {e.strerror or e}")
    return base64.b64encode(content).decode("ascii")


def _write_downloaded_file(output: str, content_base64: str) -> None:
    """Write a base64 payload to disk."""
    content = base64.b64decode(content_base64.encode("ascii"))
    try:
        Path(output).write_bytes(content)
    except OSError as e:
        _fail(f"Cannot write '{output}': {e.strerror or e}")


async def _recipe_details_json(client: GrocyClient, recipe: str) -> dict:
    """Return recipe details plus ingredient positions for JSON output."""
    recipe_id = await resolve_recipe(client, recipe)
    recipe_data = await client.get_recipe(recipe_id)
    recipe_data["ingredients"] = await client.get_objects("recipes_pos", f"recipe_id={recipe_id}")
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

    entries = newest_first(entries)[:50]
    locations, stores = await booking_place_names(client, entries)
    for entry in entries:
        for field, names in (("location_id", locations), ("shopping_location_id", stores)):
            obj_id = entry.get(field)
            entry[field.removesuffix("_id") + "_name"] = (
                None if obj_id is None else names.get(int(obj_id))
            )
    return entries


async def _task_list_json(client: GrocyClient, show_done: bool) -> list[dict]:
    """Return raw task objects while preserving the CLI's done-filter semantics."""
    return await client.get_objects("tasks") if show_done else await client.get_tasks()


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"grocy-mcp-ng {__version__}")
        raise typer.Exit()


@app.callback()
def main_callback(
    url: str | None = typer.Option(None, "--url", envvar="GROCY_URL", help="Grocy instance URL."),
    api_key: str | None = typer.Option(
        None,
        "--api-key",
        help="Grocy API key. Without it, GROCY_API_KEY, GROCY_API_KEY_FILE or the config file.",
    ),
    output_json: bool = typer.Option(
        False,
        "--json",
        help="Print one JSON value instead of text: the command's data, or "
        '{"result": "<text>"} where it only has text. An error is {"error": "<text>"}.',
    ),
    use_best_match: bool = typer.Option(
        False,
        "--best-match",
        help="Take the single best candidate for a name that matches nothing exactly, and say "
        "which on stderr. Without it, and for a product merge, such a name is refused with the "
        "closest candidates.",
    ),
    show_version: bool = typer.Option(
        False,
        "--version",
        callback=_print_version,
        is_eager=True,
        help="Print the version of grocy-mcp-ng and exit.",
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
    """List all products currently in stock with their quantities.

    Returns each product with its ID, name, and amount. A parent product's amount counts
    its child products, which are also listed themselves, and says how much is its own.
    Use this to see what is available before adding, consuming, or transferring stock.
    With --json, Grocy's records as they are: amount is a product's own stock,
    amount_aggregated counts its child products too.
    """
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
    days: int | None = typer.Option(
        None, "--days", min=1, help=("How many days ahead count as due soon (default 5).")
    ),
) -> None:
    """List products that are due soon, overdue, expired, or below minimum stock.

    Useful for daily checks or deciding what to consume or restock first. "Overdue" means
    the best-before date has passed (usually still fine); "expired" means the use-by date
    has passed.
    """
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
def cmd_stock_info(
    product: str = typer.Argument(..., help=('Product name (e.g. "Milk") or numeric product ID.')),
) -> None:
    """Show detailed stock information for a product.

    Returns current amount with stock unit, unopened and opened amounts, the locations
    that hold the stock, the default location (where new stock goes, not necessarily
    where it is) and the next best-before date. For a parent product the amounts and the
    date count its child products, the locations are its own, and each child's own stock
    is listed. For a child product it names the parent product.
    """

    async def _inner():
        async with _client() as client:
            return await stock_info(client, product)

    _exec(_inner())


@stock_app.command("add")
def cmd_stock_add(
    product: str = typer.Argument(..., help='Product name (e.g. "Milk") or numeric product ID.'),
    amount: float = typer.Argument(..., help="Quantity to add (e.g. 2.0 for two units)."),
    price: float | None = typer.Option(
        None,
        "--price",
        help=("Optional price paid per stock unit; stock_edit_entry can correct it later."),
    ),
    best_before_date: str | None = typer.Option(
        None, "--best-before-date", help="Optional best-before date, YYYY-MM-DD."
    ),
    location_id: int | None = typer.Option(
        None,
        "--location-id",
        help=(
            "Optional location ID to add the stock to (e.g. the freezer), instead of the product's"
            " default location."
        ),
    ),
    location: str | None = typer.Option(
        None,
        "--location",
        help=("Optional location name or numeric ID, instead of --location-id (not both)."),
    ),
    purchased_date: str | None = typer.Option(
        None, "--purchased-date", help="Optional purchase date, YYYY-MM-DD."
    ),
    shopping_location_id: int | None = typer.Option(
        None,
        "--shopping-location-id",
        help=(
            "Optional store (shopping location) ID; entity_list with shopping_locations lists the"
            " IDs."
        ),
    ),
    shopping_location: str | None = typer.Option(
        None,
        "--shopping-location",
        help=(
            "Optional store name or numeric ID, instead of --shopping-location-id (not both);"
            " entity_list with shopping_locations lists the stores."
        ),
    ),
    note: str | None = typer.Option(
        None,
        "--note",
        help=(
            'Optional note stored on the new stock entry (e.g. "from the market"); it shows in '
            "Grocy's stock entries and in stock_entries."
        ),
    ),
) -> None:
    """Add stock for a product (e.g. after a purchase).

    For a product with tare weight handling AMOUNT is net, the container left out.
    Grocy takes a gross weight there, so the product's stock and tare weight are read and
    added to it; a booking made from outside this server at the same moment can shift
    the result.
    """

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
                shopping_location=shopping_location,
                note=note,
            )

    _exec(_inner())


@stock_app.command("consume")
def cmd_stock_consume(
    product: str = typer.Argument(..., help='Product name (e.g. "Milk") or numeric product ID.'),
    amount: float = typer.Argument(..., help="Quantity to consume."),
    from_location: str | None = typer.Option(
        None,
        "--from-location",
        help=('Optional location name (e.g. "Freezer") or numeric ID to consume from.'),
    ),
    spoiled: bool = typer.Option(
        False,
        "--spoiled",
        help=(
            "Mark the consumption as spoiled/wasted, so waste does not look like normal use in the"
            " usage history."
        ),
    ),
) -> None:
    """Consume stock for a product (reduces the quantity on hand).

    Without --from-location Grocy picks the entry itself (at the product's default
    consume location first, if it has one, then opened, then earliest due), which may not
    be the one actually used. Give --from-location to take from a specific location, e.g.
    the freezer; if that location holds less than AMOUNT, nothing is consumed and the
    error says where the stock is.

    A parent product gives only its own stock, not that of its child products: for more
    than its own nothing is consumed and the error says so; consume the child instead.

    For a product with tare weight handling AMOUNT is net, the container left out.
    Grocy's rounding can refuse a consume of all its stock with an error about the tare
    weight; stock_inventory to 0 empties it then.
    """

    async def _inner():
        async with _client() as client:
            return await stock_consume(client, product, amount, from_location, spoiled)

    _exec(_inner())


@stock_app.command("entries", rich_help_panel="View")
def cmd_stock_entries(
    product: str = typer.Argument(..., help="Product name or numeric product ID."),
    location: str | None = typer.Option(
        None, "--location", help=("Optional location name or ID to filter on.")
    ),
) -> None:
    """List a product's individual stock entries with their entry IDs.

    Use the entry_id with stock_edit_entry. Each entry has amount, opened, dates,
    price, location and note.

    Entry IDs are not stable: any booking (transfer, consume, open, inventory, undo or an
    edit) can replace or split entries, so list the entries again right before editing
    instead of reusing an ID from earlier.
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
                    [f"best before {format_due_date(entry['best_before_date'])}"]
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
        None, "--product-group", help="Optional product group name or numeric ID to filter on."
    ),
    location: str | None = typer.Option(
        None,
        "--location",
        help=(
            "Optional location name or ID; keeps only products with stock there and adds "
            "amount_in_location (their stock at that location)."
        ),
    ),
) -> None:
    """List all active products with their stock amount, including products at 0 stock.

    Unlike stock_overview, products that are out of stock are included with
    amount 0. Each row has product_id, name, amount (own stock), amount_aggregated
    (own stock plus child products, for parent products), stock_unit, default_location
    and product_group_id.
    """

    async def _rows() -> list[dict]:
        async with _client() as client:
            return await stock_levels_data(client, product_group, location)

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
    location: str | None = typer.Option(
        None,
        "--location",
        help=('Optional location name (e.g. "Freezer") or numeric ID; all locations when omitted.'),
    ),
    freezer_only: bool = typer.Option(False, "--freezer-only", help="Only freezer locations."),
) -> None:
    """List what is actually stored where: product name, amount and unit per location.

    Answers "what is in the freezer?" and "where is this product?". A product's default
    location (shown by stock_info) is where new stock goes, which is not
    necessarily where the stock sits. Rows are sorted by location, then product.
    """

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
    product: str = typer.Argument(..., help="Product name or numeric product ID."),
    days: int = typer.Option(
        90, "--days", min=1, max=3650, help=("Window in days (default 90, at most 3650).")
    ),
) -> None:
    """Summarise a product's purchases, consumption and opens over a window of days.

    Returns purchases (count, total amount, dates, total spent and average unit price
    over the purchases that have a price, with unpriced_purchases and
    total_spent_is_complete), consumes (count, amount, plus spoiled kept apart), opens,
    average daily use, the median and last gap in days between consume/open/purchase
    events, days since the last movement and the product's own current stock (a parent's
    child products count neither there nor in its bookings). Undone bookings and
    float-noise rows are ignored. Unlike stock_journal this is not limited to the 50
    most recent entries.
    """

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
    entry_id: int = typer.Argument(..., help="Stock entry ID (from stock_entries)."),
    amount: float | None = typer.Option(
        None, "--amount", help=("New amount of this entry (greater than 0).")
    ),
    best_before_date: str | None = typer.Option(
        None, "--best-before-date", help="New best-before date, YYYY-MM-DD."
    ),
    price: float | None = typer.Option(None, "--price", help="New price per stock unit."),
    purchased_date: str | None = typer.Option(
        None, "--purchased-date", help="New purchase date, YYYY-MM-DD."
    ),
    location: str | None = typer.Option(
        None, "--location", help="New location name or numeric ID."
    ),
    open: bool | None = typer.Option(
        None, "--open/--no-open", help="--open marks the entry as opened, --no-open as unopened."
    ),
) -> None:
    """Correct one stock entry: amount, dates, price, location or opened state.

    This rewrites stock history.

    Only the fields given change. Find entry IDs with stock_entries. To remove stock use
    stock_consume; to reverse a booking use stock_undo. In the MCP server the edit is
    coordinated with the other stock tools; if the entry was changed by something else
    (a recipe consumption, the Grocy UI) between reading and writing, nothing is written
    and the error asks to list the entries again and retry. Entry IDs are not stable
    (any booking, including undo and inventory, can replace or split entries), so take
    the ID from a fresh stock_entries call.
    """

    async def _inner():
        async with _client() as client:
            return await stock_edit_entry(
                client, entry_id, amount, best_before_date, price, purchased_date, location, open
            )

    _exec(_inner())


@stock_app.command("undo")
def cmd_stock_undo(
    booking_id: int = typer.Argument(..., help="Booking ID from stock_journal."),
    whole_transaction: bool = typer.Option(
        False,
        "--whole-transaction",
        help="Also undo the other bookings of the same transaction (default false).",
    ),
) -> None:
    """Reverse a stock booking, e.g. an add or consume made by mistake.

    The booking ID is the number in brackets on each line of stock_journal. This
    rewrites stock history. Undoing a consume
    brings the unit back as a new stock entry with a new entry ID (not the old one), so list
    the entries again with stock_entries before editing it.

    Undoing an add removes the whole stock entry it went to: also other adds with the same
    details, which Grocy keeps as one entry, and only what is left of it after a part was
    consumed or split off by opening. The reply says so when the amount removed is not the
    booking's.

    Undoing the transfer of a whole stock entry, also one that an opening made, brings it back at
    the product's default location instead of where it was, and an opened one as unopened. When an
    entry is in several parts, or some of it was consumed or opened since, the undo of a transfer
    or an opening can also change the wrong part, leave it opened or leave a negative amount. The
    reply then says what there should be where and lists the entries as they are now, to be
    corrected with stock_edit_entry.

    With --whole-transaction, every booking of the same transaction that is not undone yet
    is undone. One consume, transfer or opening can touch several stock entries, and a
    consumed recipe books each ingredient, all in one transaction; stock_journal shows which
    bookings belong together. The reply lists the bookings undone. Grocy undoes them one by
    one, newest first, and stops at the first it cannot undo, such as one whose stock entry
    was edited or transferred since; the error then lists what was undone and what was not. A
    product that the recipe produces is booked apart, and Grocy cannot undo that booking; take
    it out with stock_consume.
    """

    async def _inner():
        async with _client() as client:
            return await stock_undo(client, booking_id, whole_transaction)

    _exec(_inner())


@stock_app.command("transfer")
def cmd_stock_transfer(
    product: str = typer.Argument(..., help='Product name (e.g. "Milk") or numeric product ID.'),
    amount: float = typer.Argument(..., help="Quantity to transfer."),
    to_location: str = typer.Argument(
        ..., help=('Destination location name (e.g. "Fridge") or numeric location ID.')
    ),
    from_location: str | None = typer.Option(
        None, "--from-location", help="Optional source location name or numeric ID."
    ),
    entry_id: int | None = typer.Option(
        None,
        "--entry-id",
        help="Optional stock entry to take the stock from, from stock_entries.",
    ),
) -> None:
    """Move stock of a product to a different storage location.

    Grocy needs the source location. Without --from-location, the single location that
    currently holds stock is used; if the stock is spread over several locations the
    error lists them, and --from-location must be given.

    To move one particular entry (e.g. the pack that is due first), give its --entry-id
    from stock_entries; its location is the source. Entry IDs change with every booking,
    so list the entries right before.
    """

    async def _inner():
        async with _client() as client:
            return await stock_transfer(
                client, product, amount, to_location, from_location, entry_id
            )

    _exec(_inner())


@stock_app.command("inventory")
def cmd_stock_inventory(
    product: str = typer.Argument(..., help='Product name (e.g. "Milk") or numeric product ID.'),
    new_amount: float = typer.Argument(..., help="The corrected total stock quantity."),
    opened_amount: float | None = typer.Option(
        None,
        "--opened-amount",
        help=("Optional number of units that should be opened, from 0 to NEW_AMOUNT."),
    ),
    price: float | None = typer.Option(
        None, "--price", help="Optional price per stock unit of the stock the inventory adds."
    ),
    best_before_date: str | None = typer.Option(
        None,
        "--best-before-date",
        help="Optional best-before date of the stock the inventory adds, YYYY-MM-DD.",
    ),
    location_id: int | None = typer.Option(
        None,
        "--location-id",
        help=(
            "Optional location ID for the stock the inventory adds (e.g. the freezer), instead of"
            " the product's default location."
        ),
    ),
    location: str | None = typer.Option(
        None,
        "--location",
        help=("Optional location name or numeric ID, instead of --location-id (not both)."),
    ),
    purchased_date: str | None = typer.Option(
        None,
        "--purchased-date",
        help="Optional purchase date of the stock the inventory adds, YYYY-MM-DD.",
    ),
    shopping_location_id: int | None = typer.Option(
        None,
        "--shopping-location-id",
        help=(
            "Optional store (shopping location) ID of the stock the inventory adds; entity_list"
            " with shopping_locations lists the IDs."
        ),
    ),
    shopping_location: str | None = typer.Option(
        None,
        "--shopping-location",
        help=(
            "Optional store name or numeric ID, instead of --shopping-location-id (not both);"
            " entity_list with shopping_locations lists the stores."
        ),
    ),
    note: str | None = typer.Option(
        None,
        "--note",
        help=(
            'Optional note stored on the stock entry the inventory adds (e.g. "found in the'
            " cellar\"); it shows in Grocy's stock entries and in stock_entries."
        ),
    ),
) -> None:
    """Correct the stock level for a product by setting an absolute quantity.

    Use this when the actual count differs from what Grocy shows — e.g. after a manual
    count. This replaces the current amount, not adds to it.

    When the amount goes up Grocy adds the difference as a new stock entry, and
    --price, --best-before-date, --location (or --location-id), --purchased-date,
    --shopping-location (or --shopping-location-id) and --note apply to it as they do in
    stock_add; without them Grocy uses the product's last price and store, its default
    best-before days (its default days after freezing when the location given is a
    freezer), its default location and today as the purchase date. When the amount goes
    down or stays the same they are not used, and the reply says so; a location or store
    ID that does not exist is refused even then.

    When the amount goes down Grocy chooses the units itself: those at the product's
    default consume location first, if it has one, then opened ones, then the earliest
    best-before date, then the earliest purchase date (--location does not choose them).
    The reply names the locations that lost stock; to take stock from one specific
    location use stock_consume with from_location instead. Give --opened-amount for the
    right split: 2 in all with 1 opened leaves one unopened and one opened pack. The
    reply always shows the resulting unopened and opened amounts. An inventory that is
    only partly carried out is an error that says what was written, such as the amount
    set but fewer units opened than --opened-amount, or more, since Grocy cannot un-open
    units.

    For a product with tare weight handling the amounts are net, the container left out,
    and a NEW_AMOUNT of 0 empties one. Grocy cannot open such a
    product, so an --opened-amount above 0 is refused for it.
    """

    async def _inner():
        async with _client() as client:
            return await stock_inventory(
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

    _exec(_inner())


@stock_app.command("open")
def cmd_stock_open(
    product: str = typer.Argument(..., help='Product name (e.g. "Milk") or numeric product ID.'),
    amount: float = typer.Argument(1.0, help="Number of units to mark as opened (default 1)."),
) -> None:
    """Mark stock units as opened (e.g. an opened bottle of milk).

    If there is not enough unopened stock, nothing is changed and the error states the
    unopened and opened amounts.

    Grocy cannot open products with tare weight handling: for one, nothing is changed and
    the error says so; stock_edit_entry with open marks a stock entry opened.
    """

    async def _inner():
        async with _client() as client:
            return await stock_open(client, product, amount)

    _exec(_inner())


@stock_app.command("search", rich_help_panel="View")
def cmd_stock_search(
    query: str = typer.Argument(
        ..., help=("Search string to match against product names and barcodes.")
    ),
    include_userfields: bool = typer.Option(
        False, "--include-userfields", help="Also match the query against userfield text."
    ),
) -> None:
    """Search for products by name substring or barcode.

    Returns matching product names and IDs. Use this when you are not sure of the exact
    product name. For a direct barcode lookup with stock details, use stock_barcode
    instead.

    With --include-userfields it also finds products by what is written in their userfields,
    such as a note, the name in another language or a link to a store. Upper and lower case
    count as the same there, and URL-encoded text, as in a link, is decoded. Products found
    that way say which userfield matched.
    """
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
    barcode: str = typer.Argument(..., help='The exact barcode string (e.g. "5000112637922").'),
) -> None:
    """Look up a product and its current stock level by exact barcode.

    Returns the product name and quantity in stock; for a parent product, the quantity
    counts its child products, and each child's own stock is listed. For partial or
    name-based searches, use stock_search instead. With --json, Grocy's record as it is:
    stock_amount is the product's own stock, stock_amount_aggregated counts its child
    products too.
    """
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
    """View recent stock transaction history.

    Shows the 50 most recent stock changes (purchases, consumption,
    transfers, inventory corrections), newest first (bookings in the same second are
    ordered by booking ID). Spoiled consumes are marked "(spoiled)", bookings that were
    undone "(undone)". Each line names the location, the price per stock unit ("price 1.5
    each") and the store of the booking, where Grocy recorded them. Optionally filter by
    product. The number in brackets on each line is the booking ID that stock_undo takes.
    Bookings that Grocy made in one transaction, which stock_undo can undo together, name the
    same booking, its first: "transaction of booking 385 (3 bookings)".
    """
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
    list_id: int = typer.Option(
        1, "--list-id", "-l", help=("Shopping list ID (default 1, which is the primary list).")
    ),
) -> None:
    """View all items on a shopping list.

    Returns each item with its ID, product name, quantity, and optional note.
    Item IDs are needed for update and remove operations.
    """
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
        None,
        help=('Product name (e.g. "Butter") or numeric product ID. Optional when --note is given.'),
    ),
    amount: float = typer.Option(1.0, "--amount", "-a", help="Quantity to buy (default 1)."),
    list_id: int = typer.Option(1, "--list-id", "-l", help="Shopping list ID (default 1)."),
    note: str | None = typer.Option(
        None,
        "--note",
        "-n",
        help=(
            'Free-text note: a comment on a product ("salted"), or the whole line when there is no'
            " product."
        ),
    ),
    skip_if_present: bool = typer.Option(
        False,
        "--skip-if-present",
        help=("Do nothing if the product (or identical note-only text) is already on this list."),
    ),
) -> None:
    """Add a product, or a free-text note-only line, to the shopping list.

    For things that have no Grocy product (e.g. "Spinach 300 g (Tue)") leave out
    PRODUCT and give only --note. The reply contains the new item ID. With
    --skip-if-present nothing is added when the product (or an identical note) is
    already on the list, and the reply says which item matched.
    """

    async def _inner():
        async with _client() as client:
            return await shopping_list_add(client, product, amount, list_id, note, skip_if_present)

    _exec(_inner())


@shopping_list_app.command("update")
def cmd_shopping_list_update(
    item_id: int = typer.Argument(
        ..., help=("The shopping list item ID (from shopping_list_view output).")
    ),
    data: str = typer.Argument(
        ...,
        help=(
            'JSON object with fields to update. Supported fields include "amount" (number), "note"'
            ' (string), and "product_id" (integer). Example: \'{"amount": 3, "note": "unsalted"}\'.'
        ),
    ),
) -> None:
    """Update fields on an existing shopping list item.

    Use shopping_list_view first to find the item_id.
    """
    parsed = _json_object(data, "data")

    async def _inner():
        async with _client() as client:
            return await shopping_list_update(client, item_id, parsed)

    _exec(_inner())


@shopping_list_app.command("remove")
def cmd_shopping_list_remove(
    item_id: int = typer.Argument(..., help="The shopping list item ID to remove."),
) -> None:
    """Remove a single item from the shopping list.

    Use shopping_list_view first to find the item_id.
    """

    async def _inner():
        async with _client() as client:
            return await shopping_list_remove(client, item_id)

    _exec(_inner())


@shopping_list_app.command("clear")
def cmd_shopping_list_clear(
    list_id: int = typer.Option(
        1, "--list-id", "-l", help="Shopping list ID to clear (default 1)."
    ),
) -> None:
    """Remove ALL items from a shopping list. This cannot be undone."""

    async def _inner():
        async with _client() as client:
            return await shopping_list_clear(client, list_id)

    _exec(_inner())


@shopping_list_app.command("add-below-min-stock")
def cmd_shopping_list_add_below_min_stock(
    list_id: int = typer.Option(
        1, "--list-id", "-l", help=("Shopping list ID to add them to (default 1).")
    ),
) -> None:
    """Add all products that are below their minimum stock level to the shopping list.

    This is a bulk operation — it scans all products and adds any that are below their
    configured minimum stock quantity.
    """

    async def _inner():
        async with _client() as client:
            return await shopping_list_add_below_min_stock(client, list_id)

    _exec(_inner())


@shopping_list_app.command("set-amount")
def cmd_shopping_list_set_amount(
    item_id: int = typer.Argument(..., help="The shopping list item ID (from shopping_list_view)."),
    amount: float = typer.Argument(..., help="New quantity."),
) -> None:
    """Change the quantity for a shopping list item.

    A simpler alternative to shopping_list_update when only the amount changes.
    """

    async def _inner():
        async with _client() as client:
            return await shopping_list_set_amount(client, item_id, amount)

    _exec(_inner())


@shopping_list_app.command("set-note")
def cmd_shopping_list_set_note(
    item_id: int = typer.Argument(..., help="The shopping list item ID (from shopping_list_view)."),
    note: str = typer.Argument(..., help='The new note text (e.g. "organic", "2 for 1 deal").'),
) -> None:
    """Set or update the note on a shopping list item.

    A simpler alternative to shopping_list_update when only the note changes.
    """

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
            help=(
                "The most characters of each description, as one line of plain text (default 100; "
                '0 leaves them out), or "full" for the whole description in --description-format. '
                "With --json and without this option, Grocy's records are unchanged."
            ),
        ),
    ] = None,
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help=(
                'How a whole description is shown: "markdown", "plain" or "html", Grocy\'s own '
                "value; plain by default, Grocy's own value with --json."
            ),
        ),
    ] = None,
) -> None:
    """List all recipes as Grocy stores them, with the start of each description.

    Use this to discover available recipes before checking fulfillment
    or consuming ingredients.
    """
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
    recipe: str = typer.Argument(
        ..., help=('Recipe name (e.g. "Spaghetti Bolognese") or numeric recipe ID.')
    ),
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help=(
                'How the description is shown: "markdown", "plain" or "html", Grocy\'s own value; '
                "plain by default, Grocy's own value with --json. Markdown and plain text are "
                "converted from Grocy's HTML as far as they can say it: underline, colours, font "
                "sizes and alignment become plain text, an embedded video a link."
            ),
        ),
    ] = None,
) -> None:
    """Show full details for a recipe: servings, ingredients and description.

    Each ingredient has its amount, unit, note and position ID, which
    recipe_remove_ingredient takes. The description comes last, unindented, as
    recipe_update takes it back.
    """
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
def cmd_recipe_fulfillment(
    recipe: str | None = typer.Argument(
        None,
        help=(
            'Recipe name (e.g. "Spaghetti Bolognese") or numeric recipe ID; leave out for all'
            " recipes."
        ),
    ),
) -> None:
    """Check whether a recipe can be made with current stock, or list which recipes can.

    Reports whether all ingredients are available; if not, lists each missing
    product with its shortfall and says whether the shopping list covers it.
    Without RECIPE, lists all recipes with their ID: those that can be made, then
    the others with how many products are missing, fewest first, and whether the
    shopping list covers them.

    Each recipe, and each ingredient in it, is checked on its own against the whole
    stock and shopping list, for the servings set in the recipe (desired_servings).
    An ingredient set in Grocy not to be checked for stock counts as available. A recipe
    with 0 servings has no amounts, so it cannot be made.

    With --json, prints Grocy's own records instead, in Grocy's order. Grocy compares
    exactly there, so a rounding residue can count as short, and it rounds for the
    shopping list, so an ingredient can count as covered when it is on no list.
    """
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await recipe_fulfillment_data(client, recipe)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await recipe_fulfillment(client, recipe)

    _exec(_inner())


@recipe_app.command("consume")
def cmd_recipe_consume(
    recipe: str = typer.Argument(
        ..., help=('Recipe name (e.g. "Spaghetti Bolognese") or numeric recipe ID.')
    ),
    allow_partial: bool = typer.Option(
        False,
        "--allow-partial",
        help="Consume what is in stock even when ingredients are short.",
    ),
) -> None:
    """Consume stock for all ingredients of a recipe, as when it was cooked.

    When an ingredient is short, nothing is consumed and the shortfall is listed, unless
    --allow-partial is set: Grocy itself deducts what is in stock of each ingredient and
    skips the rest without an error. Grocy checks each ingredient against the whole
    stock, so ingredients drawing on the same stock (one product in two rows, a parent
    product and its child) can each pass and still be short together.
    recipe_consume_preview shows what would be deducted. An ingredient set in Grocy not to be
    checked for stock never refuses; the result names it. A recipe with 0 servings has no amounts
    and is refused. When the recipe produces a product, Grocy books it, and the result says so.
    When that product is inactive or set to have no stock of its own, nothing is consumed.
    """

    async def _inner():
        async with _client() as client:
            return await recipe_consume(client, recipe, allow_partial)

    _exec(_inner())


@recipe_app.command("add-to-shopping-list")
def cmd_recipe_add_to_shopping_list(
    recipe: str = typer.Argument(
        ..., help=('Recipe name (e.g. "Spaghetti Bolognese") or numeric recipe ID.')
    ),
    list_id: int = typer.Option(
        1, "--list-id", help=("Shopping list to put the amounts on (default 1).")
    ),
) -> None:
    """Put what a recipe needs beyond stock and the shopping lists on a list, in one step.

    Writes at once; recipe_add_to_shopping_list_preview shows the amounts first. The
    ingredients are added up per product at the recipe's desired servings, nested recipes
    included, and netted once against stock and all shopping lists, so a product in two
    rows is ordered once and a second run adds nothing. A parent product's stock, which holds
    its child products', counts once too: a child's need draws on its own stock, the parent's
    on what is left. Grocy's own "put missing products on shopping list" checks each row
    alone and puts new lines on list 1 only. A recipe set in Grocy not to check against the
    shopping list orders its whole shortfall, whatever the lists hold, as Grocy does, so each
    run adds it again. The ingredients of a recipe without base or desired servings above 0, or
    of a nested one without base servings above 0, have no amount and are not ordered; the reply
    names them.
    """

    async def _inner():
        async with _client() as client:
            return await recipe_add_to_shopping_list(client, recipe, list_id)

    _exec(_inner())


@recipe_app.command("add-to-shopping-list-preview")
def cmd_recipe_add_to_shopping_list_preview(
    recipe: str = typer.Argument(
        ..., help=('Recipe name (e.g. "Spaghetti Bolognese") or numeric recipe ID.')
    ),
    list_id: int = typer.Option(
        1, "--list-id", help=("Shopping list the actions write to (default 1).")
    ),
) -> None:
    """Preview what recipe_add_to_shopping_list would put on a list; writes nothing.

    Returns the actions it would write, each product with how its amount came about (needed, in
    stock, available to it, on the lists, to buy), the servings, whether the lists were counted,
    what was not counted, and warnings, worked out as recipe_add_to_shopping_list describes.
    Show the actions to the user, then pass the confirmed ones to
    workflow_meal_plan_shopping_apply.
    """

    async def _preview():
        async with _client() as client:
            return await recipe_add_to_shopping_list_preview_data(client, recipe, list_id)

    if _output_json:
        _exec_json(_preview())
        return

    async def _inner():
        return recipe_add_to_shopping_list_preview_text(await _preview())

    _exec(_inner())


@recipe_app.command("create")
def cmd_recipe_create(
    name: str = typer.Argument(..., help='Recipe name (e.g. "Banana Bread").'),
    description: str = typer.Option(
        "", "--description", "-d", help=("Optional description or instructions for the recipe.")
    ),
    ingredients: str = typer.Option(
        "[]",
        "--ingredients",
        "-i",
        help=(
            'JSON array of ingredient objects. Each object should have "product_id" (integer) and '
            '"amount" (number). Use stock_search to find product IDs. Example: \'[{"product_id": 1,'
            ' "amount": 2}, {"product_id": 5, "amount": 0.5}]\'.'
        ),
    ),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help=(
                'How the description is given: "markdown" (the default), "plain" (line breaks '
                'kept) or "html", stored as it is. Grocy keeps HTML.'
            ),
        ),
    ] = "markdown",
) -> None:
    """Create a new recipe in Grocy."""
    parsed = _json_array(ingredients, "--ingredients")

    async def _inner():
        async with _client() as client:
            return await recipe_create(
                client, name, description, parsed or None, description_format
            )

    _exec(_inner())


@recipe_app.command("create-by-name")
def cmd_recipe_create_by_name(
    name: str = typer.Argument(..., help='Recipe name (e.g. "Banana Bread").'),
    description: str = typer.Option(
        "", "--description", "-d", help=("Optional description or instructions.")
    ),
    ingredients: str = typer.Option(
        "[]",
        "--ingredients",
        "-i",
        help=(
            'JSON array of ingredient objects. Each should have "product" (name or ID) and '
            '"amount" (number). Example: \'[{"product": "Flour", "amount": 2}, {"product": '
            '"Banana", "amount": 3}]\'.'
        ),
    ),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help=(
                'How the description is given: "markdown" (the default), "plain" (line breaks '
                'kept) or "html", stored as it is. Grocy keeps HTML.'
            ),
        ),
    ] = "markdown",
) -> None:
    """Create a recipe with ingredients specified by product name instead of ID.

    This is the easier alternative to recipe_create: products are given by their exact
    name or ID instead of only their ID. When one is not found, no recipe is created and the
    error lists the closest names.
    """
    parsed = _json_array(ingredients, "--ingredients")

    async def _inner():
        async with _client() as client:
            return await recipe_create_by_name(
                client, name, description, parsed or None, description_format
            )

    _exec(_inner())


@recipe_app.command("copy")
def cmd_recipe_copy(
    recipe: str = typer.Argument(..., help="Exact recipe name or numeric recipe ID to copy."),
    name: str | None = typer.Option(
        None,
        "--name",
        help='Optional name for the copy (e.g. "Vegan Lasagne" when copying "Lasagne").',
    ),
) -> None:
    """Copy a recipe into a new one, such as to make a variation of it.

    Grocy copies the description, picture, base servings, ingredients, nested recipes, the
    product the recipe produces and the setting not to check against the shopping list.
    Consuming the copy therefore adds that product to stock, as consuming the original does.
    An ingredient's setting to round up, which Grocy does not copy, is set on the copy
    afterwards. Userfields (of the recipe and its ingredients) and meal plan entries are not
    copied, and the desired servings start at the base servings. Both recipes name the same
    picture file: deleting the picture of one, in Grocy or with file_delete, removes it from
    the other too. Without a name, Grocy calls the copy "Copy of <name>" in its own
    language. Two recipes may have one name; a tool then asks for the ID. When something
    fails, a copy may be there all the same: the error says what to check before copying again.
    """

    async def _inner():
        async with _client() as client:
            return await recipe_copy(client, recipe, name)

    _exec(_inner())


@recipe_app.command("update")
def cmd_recipe_update(
    recipe: str = typer.Argument(..., help="Current recipe name or ID to update."),
    name: str | None = typer.Option(None, "--name", help="New name (omit to keep current)."),
    description: str | None = typer.Option(
        None,
        "--description",
        "-d",
        help=(
            "New description (omit to keep current). It replaces the whole description: to keep "
            'formatting Markdown cannot say, read it with --description-format "html" and give it '
            'back as "html".'
        ),
    ),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help=(
                'How the description is given: "markdown" (the default), "plain" (line breaks '
                'kept) or "html", stored as it is. Grocy keeps HTML.'
            ),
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
    product: str = typer.Argument(
        ..., help=('Exact product name (e.g. "Flour") or numeric product ID.')
    ),
    amount: float = typer.Option(
        1.0, "--amount", "-a", help=("Quantity needed for the recipe (default 1).")
    ),
) -> None:
    """Add an ingredient to an existing recipe using the product name."""

    async def _inner():
        async with _client() as client:
            return await recipe_add_ingredient(client, recipe, product, amount)

    _exec(_inner())


@recipe_app.command("remove-ingredient")
def cmd_recipe_remove_ingredient(
    position_id: int = typer.Argument(..., help="The recipe ingredient position ID to remove."),
) -> None:
    """Remove an ingredient from a recipe.

    Use recipe_details to see ingredient position IDs.
    """

    async def _inner():
        async with _client() as client:
            return await recipe_remove_ingredient(client, position_id)

    _exec(_inner())


@recipe_app.command("consume-preview")
def cmd_recipe_consume_preview(
    recipe: str = typer.Argument(..., help="Recipe name or ID."),
) -> None:
    """Preview what stock would be consumed without actually consuming.

    Shows each ingredient, the amount needed, and whether there is
    enough in stock. Use this before recipe_consume to verify.
    """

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
            help=(
                "Key to keep, repeatable, e.g. --field id --field userfields.shop_ids. All "
                "keys are returned when none is given."
            ),
        ),
    ] = None,
    userfields_set: Annotated[
        list[str] | None,
        typer.Option(
            "--userfield-set",
            help=(
                "Userfield that must not be empty, repeatable: --userfield-set "
                "shop_ids returns only products that have that value."
            ),
        ),
    ] = None,
    userfields_match: Annotated[
        list[str] | None,
        typer.Option(
            "--userfield-match",
            help=(
                "NAME=VALUE, repeatable: VALUE must equal one of the comma-separated tokens of the"
                " userfield (whitespace trimmed, case-insensitive). shop_ids=19753 finds the "
                'product with "19753,41377" or "19856, 19753" but not "119753".'
            ),
        ),
    ] = None,
    userfields_contains: Annotated[
        list[str] | None,
        typer.Option(
            "--userfield-contains",
            help=(
                "NAME=TEXT, repeatable: case-insensitive substring match (URL-encoded values are "
                "decoded), e.g. notes=smoked."
            ),
        ),
    ] = None,
) -> None:
    """List products with all their fields and userfields, filtered by userfield if asked.

    Each product has a 'userfields' object with the values of the userfields defined in
    Grocy; shop_ids and notes in the examples stand for any of them. Read-only.
    """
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


@product_app.command("details")
def cmd_product_details(
    product: str = typer.Argument(..., help='Product name (e.g. "Milk") or numeric product ID.'),
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help=(
                'How the description is shown: "markdown", "plain" or "html", Grocy\'s own value; '
                "plain by default, Grocy's own value with --json. Markdown and plain text are "
                "converted from Grocy's HTML as far as they can say it: underline, colours, font "
                "sizes and alignment become plain text, an embedded video a link."
            ),
        ),
    ] = None,
) -> None:
    """Show a product's settings, barcodes, unit conversions and stock, items by name and ID.

    Gives its product group, default location, consume location and store, its parent
    or child products, its four quantity units (stock, purchase, consume, price), min
    stock amount, due type and default days, its settings for stock, minimums and
    freezing, its barcodes and its own unit conversions. For an active product it adds
    the amount in stock and opened, the next due date and the stock value, for a parent
    each with its active child products, the last and average price and when it was
    last purchased and used. Grocy keeps prices per stock unit; the price per price unit
    is derived from them. Grocy gives no stock details for an inactive product. For the
    stock per location and each child's own stock, use stock_info.
    """
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await product_details_data(client, product, description_format)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await product_details(client, product, description_format or "plain")

    _exec(_inner())


@product_app.command("create")
def cmd_product_create(
    name: str = typer.Argument(..., help='Product name (e.g. "Milk, whole").'),
    stock_unit: str = typer.Option(
        ...,
        "--stock-unit",
        help="Quantity unit name or ID used for stock, purchase, consume and price.",
    ),
    location: str = typer.Option(..., "--location", help="Default location name or ID."),
    product_group: str | None = typer.Option(
        None, "--product-group", help="Optional product group name or ID."
    ),
    default_best_before_days: int | None = typer.Option(
        None,
        "--default-best-before-days",
        help=("Optional default best-before days (-1 = never expires)."),
    ),
    min_stock_amount: float | None = typer.Option(
        None, "--min-stock-amount", help="Optional minimum stock amount."
    ),
    userfields: str | None = typer.Option(
        None,
        "--userfields",
        help=(
            'Optional {userfield: value}, e.g. {"shop_ids": "19753", "notes": "...", '
            '"organic": 1}. A null value means "not known" and is skipped.'
        ),
    ),
    force: bool = typer.Option(
        False, "--force", help="Create even if a near-duplicate name exists."
    ),
) -> None:
    """Create a complete product in one call, checking unit, location and duplicates.

    The stock unit cannot be changed once a product has had stock, so settle name, unit
    and location first. Unit, location and product group are given by name or ID and
    must exist (the error lists the valid values). Before creating, existing products
    are searched for the same or a near-duplicate name (ignoring case and word order);
    if any are found nothing is created and the candidates are returned: use one of
    them, or set --force.
    """
    parsed = _json_object(userfields, "--userfields") if userfields is not None else None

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
    product: str = typer.Argument(..., help="Product name or ID to copy."),
    name: str | None = typer.Option(
        None, "--name", help='Optional name for the copy (e.g. "Oat milk" when copying "Milk").'
    ),
) -> None:
    """Copy a product's definition into a new product. Requires Grocy 4.7.1 or newer.

    Copies the product's settings (group, locations, quantity units, best-before defaults,
    parent product and the rest) and its product-specific unit conversions. Stock, barcodes
    and userfields are not copied. Without a name, Grocy calls the copy "Copy of <name>" in
    its own language. If renaming fails, the copy is kept and the error gives its ID: rename
    it with entity_update instead of copying again.
    """

    async def _inner() -> dict:
        async with _client() as client:
            return await product_copy_data(client, product, name)

    result = _run_or_exit(_inner())
    if _output_json:
        typer.echo(json.dumps(result, default=str))
    else:
        name = f"'{result['name']}' " if result["name"] is not None else ""
        typer.echo(
            f"Copied product {result['source_id']} to {name}(ID {result['product_id']}); stock, "
            "barcodes and userfields are not copied."
        )


@product_app.command("merge-preview")
def cmd_product_merge_preview(
    product_to_keep: str = typer.Argument(..., help="Exact name or ID of the product that stays."),
    product_to_remove: str = typer.Argument(
        ..., help="Exact name or ID of the duplicate, which the merge would delete."
    ),
) -> None:
    """Show what merging a duplicate product into another moves and deletes; changes nothing.

    Lists what product_merge would move to PRODUCT_TO_KEEP (stock, stock journal, barcodes,
    unit conversions, recipes, meal plan entries and shopping list entries) and the settings
    and userfields of PRODUCT_TO_REMOVE that would be deleted with it and are different on
    PRODUCT_TO_KEEP. It is refused in the cases that product_merge lists, with what to change
    first. --best-match does not apply.
    """

    async def _inner() -> str:
        async with _client() as client:
            return await product_merge_preview(client, product_to_keep, product_to_remove)

    _exec(_inner())


@product_app.command("merge")
def cmd_product_merge(
    product_to_keep: str = typer.Argument(..., help="Exact name or ID of the product that stays."),
    product_to_remove: str = typer.Argument(
        ..., help="Exact name or ID of the duplicate, which is deleted."
    ),
) -> None:
    """Merge a duplicate product into another and delete the duplicate. This cannot be undone.

    Before using it, ask the user which product to keep and show the reply of
    product_merge_preview. Grocy moves the stock, stock journal, barcodes, unit conversions,
    recipes, meal plan entries and shopping list entries of PRODUCT_TO_REMOVE to PRODUCT_TO_KEEP
    and deletes PRODUCT_TO_REMOVE with its settings and userfields; PRODUCT_TO_KEEP keeps its own.

    What Grocy would get wrong is refused before anything is changed, with what to change first:
    products with different stock units, unit conversions of PRODUCT_TO_REMOVE that could change
    those of PRODUCT_TO_KEEP, a barcode whose amount could change, a duplicate that has child
    products or that a chore consumes, stock for a product set to have none of its own, and an
    inactive product. When Grocy refuses the merge, nothing is changed either. --best-match does
    not apply.
    """

    async def _inner() -> str:
        async with _client() as client:
            return await product_merge(client, product_to_keep, product_to_remove)

    _exec(_inner())


@product_app.command("barcode-lookup")
def cmd_product_barcode_lookup(
    barcode: str = typer.Argument(..., help='The exact barcode string (e.g. "5000112637922").'),
) -> None:
    """Ask Grocy's external barcode lookup plugin what it knows about a barcode.

    Grocy makes the request, to the plugin's source on the internet (Open Food Facts for
    OpenFoodFactsBarcodeLookupPlugin), and creates nothing. The reply gives the name and image URL
    the plugin found, or says that it found nothing. The Open Food Facts plugin looks up only the
    digits of a barcode and drops its other characters, and it also reports nothing found when its
    site answers with an error. The location and units in the reply are set by the plugin: the
    plugins Grocy ships take Grocy's presets for a new product, or else the first location and unit,
    not data of the item. Names from public databases can be poor, partial or in another language:
    settle the name, unit and location before product_create, then add the barcode with
    entity_create on product_barcodes, with the product ID in product_create's reply. It does not
    look at Grocy's own products: stock_barcode finds a barcode Grocy already knows. The key's user
    needs the permission to edit master data, and Grocy needs a lookup plugin configured
    (STOCK_BARCODE_LOOKUP_PLUGIN).
    """
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await product_barcode_lookup_data(client, barcode)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await product_barcode_lookup(client, barcode)

    _exec(_inner())


# ---------------------------------------------------------------------- Chore


@chore_app.command("list")
def cmd_chore_list() -> None:
    """List all chores with their IDs and next scheduled execution time.

    Use this to see what chores exist and when they are due next.
    """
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
    """List chores that are past their scheduled execution time.

    Returns only chores where the next execution time is in the past.
    """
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
    chore: str = typer.Argument(
        ..., help=('Chore name (e.g. "Vacuum living room") or numeric chore ID.')
    ),
    done_by: int | None = typer.Option(
        None,
        "--done-by",
        help=(
            "Optional Grocy user ID of the person who did the chore, as system_user_list lists "
            "them; when omitted, Grocy records the API key's user. An ID that no user has, also "
            "0, is refused."
        ),
    ),
    tracked_time: str | None = typer.Option(
        None,
        "--tracked-time",
        help=(
            'When it was done, now when omitted. A date such as "2026-12-19", or a date and time '
            'such as "2026-12-19 18:00" in Grocy\'s local time; one with Z or an offset such as '
            '"2026-12-19T17:00:00Z" is converted to it. A chore Grocy tracks by date only keeps '
            "the day."
        ),
    ),
) -> None:
    """Mark a chore as done.

    This records an execution and advances the next scheduled time from it. A chore that
    consumes a product takes it from stock; if too little is there, Grocy consumes nothing but
    records the chore as done all the same, and the error says so.
    """

    async def _inner():
        async with _client() as client:
            return await chore_execute(client, chore, done_by, tracked_time)

    _exec(_inner())


@chore_app.command("undo")
def cmd_chore_undo(
    chore: str = typer.Argument(
        ..., help=('Chore name (e.g. "Vacuum living room") or numeric chore ID.')
    ),
) -> None:
    """Undo the most recent execution of a chore.

    Removes the last recorded execution and reverts the schedule.
    """

    async def _inner():
        async with _client() as client:
            return await chore_undo(client, chore)

    _exec(_inner())


@chore_app.command("create")
def cmd_chore_create(
    name: str = typer.Argument(..., help='Name for the chore (e.g. "Clean bathroom").'),
    period_type: str = typer.Option(
        "manually",
        "--period-type",
        help=(
            '"manually" (no schedule), "hourly", "daily", "weekly", "monthly", "yearly" or '
            '"adaptive" (from how often it was done before).'
        ),
    ),
    period_interval: int = typer.Option(
        1,
        "--period-interval",
        min=1,
        help=("Repeat every this many hours, days, weeks, months or years."),
    ),
    weekday: Annotated[
        list[str] | None,
        typer.Option("--weekday", help='English day name, repeatable; required for "weekly".'),
    ] = None,
    day_of_month: int | None = typer.Option(
        None, "--day-of-month", min=1, max=31, help='1 to 31; required for "monthly".'
    ),
    start_date: str | None = typer.Option(
        None,
        "--start-date",
        help=("First due date (YYYY-MM-DD); now on the Grocy server when omitted."),
    ),
    description: str = typer.Option("", "--description", help="Optional description."),
) -> None:
    """Create a new chore in Grocy, optionally on a schedule.

    Example, every other Monday: --period-type weekly, --period-interval 2, --weekday
    monday.
    """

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
    """List all storage locations in Grocy.

    Shows location names, IDs, and whether each is a freezer.
    """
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
    name: str = typer.Argument(..., help='Location name (e.g. "Pantry", "Garage fridge").'),
    is_freezer: bool = typer.Option(
        False, "--is-freezer", help=("Whether this location is a freezer (default false).")
    ),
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
    show_done: bool = typer.Option(False, "--show-done", help="Also include completed tasks."),
) -> None:
    """List tasks (to-do items separate from chores).

    By default shows only incomplete tasks.
    """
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
    name: str = typer.Argument(..., help='Task description (e.g. "Buy birthday present").'),
    due_date: str | None = typer.Option(
        None, "--due-date", help=("Optional due date in YYYY-MM-DD format.")
    ),
    assigned_to: int | None = typer.Option(
        None,
        "--assigned-to",
        help=(
            "Optional ID of the Grocy user to assign the task to, as system_user_list lists "
            "them. An ID that no user has is refused. Without the permission USERS_READ only "
            "the key's own ID can be checked, and any other is refused."
        ),
    ),
    description: str = typer.Option(
        "", "--description", "-d", help=("Optional longer description or notes.")
    ),
) -> None:
    """Create a new task."""

    async def _inner():
        async with _client() as client:
            return await task_create(client, name, due_date, assigned_to, description)

    _exec(_inner())


@task_app.command("complete")
def cmd_task_complete(
    task_id: int = typer.Argument(..., help="The task ID (from task_list output)."),
    done_time: str | None = typer.Option(
        None,
        "--done-time",
        help=(
            'When it was done, now when omitted. A date and time such as "2026-12-19 18:00" is '
            'Grocy\'s local time; one with Z or an offset such as "2026-12-19T17:00:00Z" is '
            "converted to it."
        ),
    ),
) -> None:
    """Mark a task as done."""

    async def _inner():
        async with _client() as client:
            return await task_complete(client, task_id, done_time)

    _exec(_inner())


@task_app.command("undo")
def cmd_task_undo(
    task_id: int = typer.Argument(..., help="The task ID to undo."),
) -> None:
    """Mark a task as not completed."""

    async def _inner():
        async with _client() as client:
            return await task_undo(client, task_id)

    _exec(_inner())


@task_app.command("delete")
def cmd_task_delete(
    task_id: int = typer.Argument(..., help="The task ID to delete."),
) -> None:
    """Delete a task. This cannot be undone."""

    async def _inner():
        async with _client() as client:
            return await task_delete(client, task_id)

    _exec(_inner())


# ------------------------------------------------------------------ Meal plan


@meal_plan_app.command("list")
def cmd_meal_plan_list() -> None:
    """List all meal plan entries sorted by date.

    Shows scheduled meals with their dates, recipe or product names, and notes.
    """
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
    day: str = typer.Argument(..., help='Date in YYYY-MM-DD format (e.g. "2026-04-05").'),
    recipe: str | None = typer.Option(
        None, "--recipe", "-r", help=("Optional recipe name or ID to schedule.")
    ),
    note: str = typer.Option(
        "", "--note", "-n", help=('Optional free-text note (e.g. "Eat out" or "Leftovers").')
    ),
    type: str = typer.Option(
        "",
        "--type",
        help=('Optional entry type (e.g. "recipe", "note"); from what is given when omitted.'),
    ),
    servings: float | None = typer.Option(
        None,
        "--servings",
        help=("Servings to plan the recipe at; the recipe's base servings when omitted."),
    ),
) -> None:
    """Add an entry to the meal plan.

    Either specify a recipe or a free-text note (or both). A recipe is planned at
    --servings, or at its base servings, as Grocy's own form plans it.
    """

    async def _inner():
        async with _client() as client:
            return await meal_plan_add(client, day, recipe, note, type, servings)

    _exec(_inner())


@meal_plan_app.command("remove")
def cmd_meal_plan_remove(
    entry_id: int = typer.Argument(
        ..., help="The meal plan entry ID (from meal_plan_list output)."
    ),
) -> None:
    """Remove an entry from the meal plan."""

    async def _inner():
        async with _client() as client:
            return await meal_plan_remove(client, entry_id)

    _exec(_inner())


@meal_plan_app.command("add-to-shopping-list")
def cmd_meal_plan_add_to_shopping_list(
    start_date: str | None = typer.Option(
        None,
        "--start-date",
        help=(
            "First day (YYYY-MM-DD); today on the Grocy server when omitted. Days before today are"
            " left out."
        ),
    ),
    end_date: str | None = typer.Option(
        None, "--end-date", help="Last day (YYYY-MM-DD); the end of the plan when omitted."
    ),
    list_id: int = typer.Option(
        1, "--list-id", help=("Shopping list to put the amounts on (default 1).")
    ),
) -> None:
    """Put what the planned meals need beyond stock on a shopping list, in one step.

    Writes at once; to show the amounts first and write exactly those, use
    workflow_meal_plan_shopping_preview and workflow_meal_plan_shopping_apply.
    Adds up what every meal in the window that is not done needs, at its servings,
    planned products included, and nets it once against stock and all shopping lists, so
    meals sharing a product are covered and a second run adds nothing. Grocy's own "put
    missing products on shopping list" checks each ingredient alone and orders too little
    when meals share a product. A parent product's stock, which holds its child products',
    is shared out once too: a child's need draws on its own stock, the parent's on what is
    left.
    """

    async def _inner():
        async with _client() as client:
            return await meal_plan_add_to_shopping_list(client, start_date, end_date, list_id)

    _exec(_inner())


@meal_plan_app.command("summary")
def cmd_meal_plan_summary(
    start_date: str | None = typer.Option(
        None, "--start-date", help=("Optional start date filter in YYYY-MM-DD format.")
    ),
    end_date: str | None = typer.Option(
        None, "--end-date", help=("Optional end date filter in YYYY-MM-DD format.")
    ),
    section_id: int | None = typer.Option(
        None, "--section-id", help="Optional meal-plan section filter."
    ),
) -> None:
    """Summarise the meal plan over a date range, with recipe, product and section names."""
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
        ..., help="Catalog entity, as Grocy names it, e.g. shopping_lists."
    ),
    query: str | None = typer.Argument(
        None, help=("Optional text a record must hold in one of its fields.")
    ),
    description_length: int = typer.Option(
        LIST_DESCRIPTION_LENGTH,
        "--description-length",
        min=0,
        help="Most characters of each description shown; 0 leaves them out.",
    ),
) -> None:
    """List the records of a catalog entity: the shopping lists, stores, units and the like.

    Catalog entities: shopping_lists, shopping_locations, quantity_units,
    quantity_unit_conversions, product_groups, task_categories, meal_plan_sections,
    products_last_purchased and products_average_price. Products, recipes, chores,
    locations and tasks have tools and commands of their own.
    """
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
    entity: str = typer.Argument(
        ..., help=("Catalog entity, as Grocy names it, e.g. shopping_lists.")
    ),
    obj_id: int = typer.Argument(..., help="Record ID."),
) -> None:
    """Show one record of a catalog entity."""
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
    entity: str = typer.Argument(
        ...,
        help=(
            "Catalog entity that can be written, e.g. product_groups; products_last_purchased and "
            "products_average_price are read-only."
        ),
    ),
    data: str = typer.Argument(
        ..., help=('JSON object of the new record\'s fields, e.g. \'{"name": "Spices"}\'.')
    ),
) -> None:
    """Create a record in a catalog entity, e.g. a product group or a unit."""
    parsed = _json_object(data, "data")

    async def _inner():
        async with _client() as client:
            return await catalog_create(client, entity, parsed)

    _exec(_inner())


@catalog_app.command("update")
def cmd_catalog_update(
    entity: str = typer.Argument(
        ...,
        help=(
            "Catalog entity that can be written, e.g. product_groups; products_last_purchased and "
            "products_average_price are read-only."
        ),
    ),
    obj_id: int = typer.Argument(..., help="Record ID."),
    data: str = typer.Argument(
        ..., help=('JSON object of the fields to change, e.g. \'{"name": "Herbs"}\'.')
    ),
) -> None:
    """Update a record in a catalog entity; only the fields given change."""
    parsed = _json_object(data, "data")

    async def _inner():
        async with _client() as client:
            return await catalog_update(client, entity, obj_id, parsed)

    _exec(_inner())


# -------------------------------------------------------------------- Battery


@battery_app.command("list")
def cmd_battery_list() -> None:
    """List batteries with their next estimated charge time."""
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
def cmd_battery_details(
    battery: str = typer.Argument(..., help=("Battery name or numeric battery ID.")),
) -> None:
    """Show a battery: when it was last charged, how often, and when it is due next."""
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
    days: int = typer.Option(7, "--days", help="Days ahead that count as due (default 7)."),
) -> None:
    """List batteries due for charging within the next days."""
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
    """List batteries that are already overdue for charging."""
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
    battery: str = typer.Argument(..., help="Battery name or numeric battery ID."),
    tracked_time: str | None = typer.Option(
        None,
        "--tracked-time",
        help=(
            'When it was charged, now when omitted. A date and time such as "2026-12-20 18:00" is '
            'Grocy\'s local time; one with Z or an offset such as "2026-12-20T17:00:00Z" is '
            "converted to it."
        ),
    ),
) -> None:
    """Track a battery charge cycle."""

    async def _inner():
        async with _client() as client:
            return await battery_charge(client, battery, tracked_time)

    _exec(_inner())


@battery_app.command("history")
def cmd_battery_history(
    battery: str = typer.Argument(..., help=("Battery name or numeric battery ID.")),
) -> None:
    """List a battery's charge cycles, newest first."""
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
    cycle_id: int = typer.Argument(..., help="Charge-cycle ID, as battery_history lists it."),
) -> None:
    """Undo a tracked battery charge cycle."""

    async def _inner():
        async with _client() as client:
            return await battery_undo_cycle(client, cycle_id)

    _exec(_inner())


@battery_app.command("create")
def cmd_battery_create(
    name: str = typer.Argument(..., help="Battery name."),
    used_in: str = typer.Option(
        "", "--used-in", help=("Optional text saying what the battery is used in.")
    ),
    charge_interval_days: int = typer.Option(
        0,
        "--charge-interval-days",
        help=("Days between charges; 0 (the default) tracks no interval."),
    ),
    description: str = typer.Option("", "--description", "-d", help="Optional description."),
) -> None:
    """Create a battery."""

    async def _inner():
        async with _client() as client:
            return await battery_create(client, name, used_in, charge_interval_days, description)

    _exec(_inner())


@battery_app.command("update")
def cmd_battery_update(
    battery: str = typer.Argument(..., help="Battery name or numeric battery ID."),
    name: str | None = typer.Option(None, "--name", help="Optional new name."),
    used_in: str | None = typer.Option(
        None, "--used-in", help=("Optional new text saying what the battery is used in.")
    ),
    charge_interval_days: int | None = typer.Option(
        None,
        "--charge-interval-days",
        help=("Optional new number of days between charges; 0 tracks none."),
    ),
    description: str | None = typer.Option(
        None, "--description", "-d", help="Optional new description."
    ),
) -> None:
    """Update a battery; only the fields given change."""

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
            help=(
                "The most characters of each description, as one line of plain text (default 100; "
                '0 leaves them out), or "full" for the whole description in --description-format. '
                "With --json and without this option, Grocy's records are unchanged."
            ),
        ),
    ] = None,
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help=(
                'How a whole description is shown: "markdown", "plain" or "html", Grocy\'s own '
                "value; plain by default, Grocy's own value with --json."
            ),
        ),
    ] = None,
) -> None:
    """List equipment as Grocy stores it, with the start of each description."""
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
    equipment: str = typer.Argument(..., help="Equipment name or numeric ID."),
    description_format: Annotated[
        DescriptionFormat | None,
        typer.Option(
            "--description-format",
            help=(
                'How the description is shown: "markdown", "plain" or "html", Grocy\'s own value; '
                "plain by default, Grocy's own value with --json. Markdown and plain text are "
                "converted from Grocy's HTML as far as they can say it: underline, colours, font "
                "sizes and alignment become plain text, an embedded video a link."
            ),
        ),
    ] = None,
) -> None:
    """Show an equipment item with its description."""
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
    name: str = typer.Argument(..., help="Equipment name, unique in Grocy."),
    description: str = typer.Option("", "--description", "-d", help="Optional description."),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help=(
                'How the description is given: "markdown" (the default), "plain" (line breaks '
                'kept) or "html", stored as it is. Grocy keeps HTML.'
            ),
        ),
    ] = "markdown",
) -> None:
    """Create an equipment item."""

    async def _inner():
        async with _client() as client:
            return await equipment_create(client, name, description, description_format)

    _exec(_inner())


@equipment_app.command("update")
def cmd_equipment_update(
    equipment: str = typer.Argument(..., help="Equipment name or numeric ID."),
    name: str | None = typer.Option(None, "--name", help="Optional new name."),
    description: str | None = typer.Option(
        None,
        "--description",
        "-d",
        help=(
            "Optional new description. It replaces the whole description: to keep formatting "
            'Markdown cannot say, read it with --description-format "html" and give it back as '
            '"html".'
        ),
    ),
    description_format: Annotated[
        DescriptionFormat,
        typer.Option(
            "--description-format",
            help=(
                'How the description is given: "markdown" (the default), "plain" (line breaks '
                'kept) or "html", stored as it is. Grocy keeps HTML.'
            ),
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
    start_date: str | None = typer.Option(
        None, "--start-date", help=("Optional start date filter (YYYY-MM-DD, inclusive).")
    ),
    end_date: str | None = typer.Option(
        None, "--end-date", help=("Optional end date filter (YYYY-MM-DD, inclusive).")
    ),
) -> None:
    """Show what is planned: tasks, chores, batteries and meals, in one read-only view."""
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
    """Show Grocy's calendar as raw iCal."""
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
    """Show the public link to Grocy's iCal calendar."""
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
    group: str = typer.Argument(
        ..., help=("Grocy file group, e.g. productpictures or recipepictures.")
    ),
    file_name: str = typer.Argument(..., help="File name as Grocy shows it."),
    output: str | None = typer.Option(None, "--output", "-o", help="Optional output path."),
    force_picture: bool = typer.Option(
        False, "--force-picture", help=("Serve the file as a picture even if Grocy would not.")
    ),
    best_fit_width: int | None = typer.Option(
        None, "--best-fit-width", help="Optional width to scale a picture down to."
    ),
    best_fit_height: int | None = typer.Option(
        None, "--best-fit-height", help="Optional height to scale a picture down to."
    ),
) -> None:
    """Download a file that Grocy stores, e.g. a product picture.

    The tool returns the content base64-encoded; the command writes it to a file.
    """

    async def _inner():
        async with _client() as client:
            return await file_download_data(
                client, group, file_name, force_picture, best_fit_width, best_fit_height
            )

    data = _run_or_exit(_inner())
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


@file_app.command("upload")
def cmd_file_upload(
    group: str = typer.Argument(
        ..., help=("Grocy file group, e.g. productpictures or recipepictures.")
    ),
    file_name: str = typer.Argument(..., help="File name to store it under."),
    path: str = typer.Argument(..., help="Local file path to upload."),
) -> None:
    """Upload a file for Grocy to store, e.g. a product picture."""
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
    group: str = typer.Argument(
        ..., help=("Grocy file group, e.g. productpictures or recipepictures.")
    ),
    file_name: str = typer.Argument(..., help="File name as Grocy shows it."),
) -> None:
    """Delete a file that Grocy stores."""

    async def _inner():
        async with _client() as client:
            return await file_delete(client, group, file_name)

    _exec(_inner())


# ---------------------------------------------------------------------- Print


@print_app.command("stock-entry-label")
def cmd_print_stock_entry_label(
    entry_id: int = typer.Argument(..., help="Stock entry ID, as stock_entries lists it."),
) -> None:
    """Print the label of a stock entry on Grocy's label printer."""

    async def _inner():
        async with _client() as client:
            return await print_stock_entry_label(client, entry_id)

    _exec(_inner())


@print_app.command("product-label")
def cmd_print_product_label(
    product: str = typer.Argument(..., help="Product name or numeric product ID."),
) -> None:
    """Print a product's label on Grocy's label printer."""

    async def _inner():
        async with _client() as client:
            return await print_product_label(client, product)

    _exec(_inner())


@print_app.command("recipe-label")
def cmd_print_recipe_label(
    recipe: str = typer.Argument(..., help="Recipe name or numeric recipe ID."),
) -> None:
    """Print a recipe's label on Grocy's label printer."""

    async def _inner():
        async with _client() as client:
            return await print_recipe_label(client, recipe)

    _exec(_inner())


@print_app.command("chore-label")
def cmd_print_chore_label(
    chore: str = typer.Argument(..., help="Chore name or numeric chore ID."),
) -> None:
    """Print a chore's label on Grocy's label printer."""

    async def _inner():
        async with _client() as client:
            return await print_chore_label(client, chore)

    _exec(_inner())


@print_app.command("battery-label")
def cmd_print_battery_label(
    battery: str = typer.Argument(..., help="Battery name or numeric battery ID."),
) -> None:
    """Print a battery's label on Grocy's label printer."""

    async def _inner():
        async with _client() as client:
            return await print_battery_label(client, battery)

    _exec(_inner())


@print_app.command("shopping-list-thermal")
def cmd_print_shopping_list_thermal() -> None:
    """Print the shopping list on Grocy's thermal printer."""

    async def _inner():
        async with _client() as client:
            return await print_shopping_list_thermal(client)

    _exec(_inner())


# ------------------------------------------------------------------- Discover


@discover_app.command("candidates")
def cmd_discover_candidates(
    entity: str = typer.Argument(
        ...,
        help=(
            "Entity to search: products, recipes, chores, locations, tasks, equipment or a catalog"
            " entity such as shopping_lists."
        ),
    ),
    query: str = typer.Argument(..., help="Text to look for, by name first, then in any field."),
    limit: int = typer.Option(10, "--limit", help="The most candidates returned."),
    description_length: int = typer.Option(
        LIST_DESCRIPTION_LENGTH,
        "--description-length",
        min=0,
        help=(
            "The most characters of each description in a summary, as one line of plain text "
            "(default 100); 0 leaves them out."
        ),
    ),
) -> None:
    """Find products, recipes, chores, locations, tasks, equipment or catalog records by name.

    Finds the exact names the other tools and commands take. Candidates are ranked by
    name: the exact name first, then names that start with the query, names with a word
    that starts with it, names that hold it, and names spelt nearly like it; then items
    that hold it in another field. Each candidate's "match" says which.
    """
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
    entity: str = typer.Argument(..., help="Grocy entity name, e.g. products or quantity_units."),
) -> None:
    """Describe a Grocy entity: whether it can be written, and the fields its records have."""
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
    entity: str = typer.Argument(..., help="Grocy entity name, e.g. products or quantity_units."),
) -> None:
    """List the fields that the records of a Grocy entity have, with sample values."""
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
    """Show Grocy server version, PHP version, SQLite version, time zone and local time.

    Useful for verifying connectivity and checking compatibility. Grocy's times, as the
    other tools and commands give them, are in this time zone without an offset; the
    local time says what now, today and yesterday are for this Grocy.
    """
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


@system_app.command("user-list")
def cmd_system_user_list() -> None:
    """List Grocy's users: ID, display name and username.

    These are the IDs that chore_execute takes as done_by, task_create as assigned_to and
    the entity tools in the user fields of tasks and chores and as obj_id of users.
    The API key's user needs the permission USERS_READ.
    """
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await system_user_list_data(client)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await system_user_list(client)

    _exec(_inner())


# --------------------------------------------------------------------- Entity


@entity_app.command("list")
def cmd_entity_list(
    entity: str = typer.Argument(
        ...,
        help=(
            "Entity type name. Common values: 'products', 'locations', 'product_groups', "
            "'quantity_units', 'shopping_list', 'recipes', 'chores', 'batteries', 'tasks'."
        ),
    ),
    query: Annotated[
        list[str] | None,
        typer.Option(
            "--query",
            "-q",
            help=(
                "Condition, repeatable; an object meets all of them, e.g. --query "
                "product_id=12 --query 'amount>1'. discover_fields lists the fields."
            ),
        ),
    ] = None,
    order: str | None = typer.Option(
        None,
        "--order",
        help='Optional field to sort by, field or field:desc, e.g. "row_created_timestamp:desc".',
    ),
    limit: int | None = typer.Option(None, "--limit", min=1, help="Optional most objects to list."),
    offset: int | None = typer.Option(
        None,
        "--offset",
        min=0,
        help="Optional number of objects to skip first, e.g. for the next page.",
    ),
) -> None:
    """List the objects of a Grocy entity type, all or those that meet conditions.

    Reads any Grocy data table. Some entities are read-only views and cannot be changed
    with entity_create, entity_update or entity_delete: stock, stock_log,
    stock_current_locations, chores_log, products_last_purchased,
    products_average_price, quantity_unit_conversions_resolved, recipes_pos_resolved,
    battery_charge_cycles, product_barcodes_view and permission_hierarchy. Change stock
    with the stock_* tools (stock_add, stock_transfer, ...). Each line is the ID and the
    name, or the whole record where it has no name; entity_details shows one record in
    full.

    A condition is field<op>value: = equal, != not equal, <, >, <=, >= compare, ~
    contains (ignoring the case of A to Z), !~ does not contain, § matches a regular
    expression; field=null finds the records where the field has no value. !=, !~, <, >, <=
    and >= never match a field without a value (null); ask for field=null separately. Grocy
    compares the value as text where a view computes the field, such as the amount of
    stock_current_locations, so amount>1 finds nothing there.
    """
    if _output_json:

        async def _inner():
            async with _client() as client:
                return await entity_list_data(client, entity, query, order, limit, offset)

        _exec_json(_inner())
    else:

        async def _inner():
            async with _client() as client:
                return await entity_list(client, entity, query, order, limit, offset)

        _exec(_inner())


@entity_app.command("details")
def cmd_entity_details(
    entity: str = typer.Argument(
        ..., help="Entity type name (e.g. 'product_barcodes', 'recipes_pos', 'stock_log')."
    ),
    obj_id: int = typer.Argument(..., help="The object ID (use entity_list to find IDs)."),
) -> None:
    """Show one object of any Grocy entity type with all its fields and userfields.

    Returns the record as Grocy stores it, e.g. a product barcode, a recipe ingredient
    (recipes_pos) or a stock_log entry.
    """
    if _output_json:

        async def _inner_json():
            async with _client() as client:
                return await entity_details_data(client, entity, obj_id)

        _exec_json(_inner_json())
        return

    async def _inner():
        async with _client() as client:
            return await entity_details(client, entity, obj_id)

    _exec(_inner())


@entity_app.command("create")
def cmd_entity_create(
    entity: str = typer.Argument(
        ..., help=("Entity type name (e.g. 'products', 'locations', 'tasks').")
    ),
    data: str = typer.Argument(
        ...,
        help=(
            "JSON object with fields for the new entity. Required fields vary by entity type. "
            'Example for products: \'{"name": "Oat Milk"}\'. Example for locations: \'{"name": '
            '"Pantry", "is_freezer": 0}\'. A value is never an object or a list: another record is '
            "given by its ID, as in category_id. "
            'A user ID in the fields of a task or chore must be an existing user\'s, or null or "" '
            'for nobody; `assignment_config` of chores takes several, such as "1,2". Without the '
            "permission USERS_READ only the key's own ID is accepted."
        ),
    ),
) -> None:
    """Create a new object of any Grocy entity type.

    Prefer the create command of the entity's own group where there is one, such as
    recipe_create or chore_create.
    """
    parsed = _json_object(data, "data")

    async def _inner():
        async with _client() as client:
            return await entity_create(client, entity, parsed)

    _exec(_inner())


@entity_app.command("update")
def cmd_entity_update(
    entity: str = typer.Argument(..., help="Entity type name (e.g. 'products', 'locations')."),
    obj_id: int = typer.Argument(
        ..., help="The object ID to update (use entity_list to find IDs)."
    ),
    data: str = typer.Argument(
        ...,
        help=(
            'JSON object with fields to update. Example: \'{"name": "Updated Name", "description": '
            '"New desc"}\'. A value is never an object or a list: another record is given by its '
            "ID, as in category_id. "
            'A user ID in the fields of a task or chore must be an existing user\'s, or null or "" '
            'for nobody; `assignment_config` of chores takes several, such as "1,2". Without the '
            "permission USERS_READ only the key's own ID is accepted."
        ),
    ),
) -> None:
    """Update an existing Grocy entity object by its ID.

    Only the fields given in DATA change; other fields are left as-is. Read-only views
    such as 'stock' (listed by entity_list) cannot be updated; use the stock_* tools for
    stock. A 'userfields' key is rejected: use entity_set_userfields for userfields.
    """
    parsed = _json_object(data, "data")

    async def _inner():
        async with _client() as client:
            return await entity_update(client, entity, obj_id, parsed)

    _exec(_inner())


@entity_app.command("delete")
def cmd_entity_delete(
    entity: str = typer.Argument(..., help="Entity type name (e.g. 'products', 'locations')."),
    obj_id: int = typer.Argument(
        ..., help="The object ID to delete (use entity_list to find IDs)."
    ),
) -> None:
    """Delete a Grocy entity object by its ID. This cannot be undone."""

    async def _inner():
        async with _client() as client:
            return await entity_delete(client, entity, obj_id)

    _exec(_inner())


@entity_app.command("set-userfields")
def cmd_entity_set_userfields(
    entity: str = typer.Argument(..., help="Entity type name (e.g. 'products', 'locations')."),
    obj_id: int = typer.Argument(
        ...,
        help=(
            "The object ID to update (use entity_list to find IDs). For the entity users it is a "
            "user ID, as system_user_list lists them: one that no user has is refused, and "
            "without the permission USERS_READ only the key's own is accepted."
        ),
    ),
    data: str = typer.Argument(
        ...,
        help=(
            'JSON object of userfield name -> value. Example: \'{"notes": "Prefer paprika '
            "flavour\"}'."
        ),
    ),
) -> None:
    """Set userfield values on an existing Grocy entity object.

    This is for custom userfields only (the ones configured under Manage master data >
    Userfields in Grocy), not regular entity fields — use entity_update for those.
    Userfield names are passed without any 'userfield_' prefix. Only the userfields
    given in DATA change.
    """
    parsed = _json_object(data, "data")

    async def _inner():
        async with _client() as client:
            return await entity_set_userfields(client, entity, obj_id, parsed)

    _exec(_inner())


# ------------------------------------------------------------------- Workflow


@workflow_app.command("match-products-preview")
def cmd_workflow_match_products_preview(
    items: str = typer.Argument(
        ...,
        help=(
            "JSON array of items, each with label (what the item is called) and optionally "
            "quantity (default 1), unit_text, barcode and note. An item with any other field is "
            "refused. "
            'Example: \'[{"label": "whole milk", "quantity": 2, "unit_text": "cartons", '
            '"barcode": "5000112637922"}]\'.'
        ),
    ),
) -> None:
    """Preview product matches for normalized external items.

    Use this when an LLM or another client has already converted a receipt,
    chat message, or image into a normalized item list and you need Grocy
    product IDs before applying stock changes.

    An item is `matched` only by the exact barcode or name of one product. When
    its label is only a part of a name, or fits several products, it is
    `ambiguous`, with the products as candidates to confirm with the user, also
    when there is only one.
    """
    parsed_items = _json_array(items, "items")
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
        help=(
            "JSON array of items, each with label (what the item is called) and optionally "
            "quantity (default 1), unit_text, barcode and note. An item with any other field is "
            "refused. "
            'Example: \'[{"label": "whole milk", "quantity": 2, "unit_text": "cartons", '
            '"barcode": "5000112637922"}]\'.'
        ),
    ),
) -> None:
    """Preview Grocy stock additions for normalized external items.

    This uses the same matching contract as workflow_match_products_preview,
    but is named for the common "I bought these groceries" workflow.
    """
    parsed_items = _json_array(items, "items")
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
        help=(
            "JSON array of confirmed apply items, each with product_id and amount, and optionally "
            "price (per stock unit), best_before_date and purchased_date (YYYY-MM-DD), "
            'location_id, shopping_location_id and note. Example: \'[{"product_id": 39, "amount": '
            '1, "price": 15.5}]\'.'
        ),
    ),
) -> None:
    """Apply confirmed stock additions using explicit Grocy product IDs.

    Apply only confirmed IDs from a prior preview step. Names are not resolved. Items
    are added in order; at the first that fails it stops, and its error names the items
    already added, which must not be sent again, and the items not attempted (positions
    counted from 0).
    """
    parsed_items = _json_array(items, "items")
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
            'JSON array; each item has "action" and "product" (name or ID): {"action": "consume", '
            '"product": "Milk", "amount": 1, "from_location": "Freezer", "spoiled": false}  (last '
            'two optional) {"action": "open", "product": "Milk", "amount": 1}  (amount defaults to'
            ' 1) {"action": "inventory", "product": "Milk", "new_amount": 2, "opened_amount": 1}  '
            "(optional, as for stock_inventory: opened_amount, price, best_before_date, location or "
            "location_id, purchased_date, shopping_location or shopping_location_id, note) "
            '{"action": "transfer", "product": "Milk", "amount": 1, "to_location": "Freezer", '
            '"from_location": "Fridge"}  (from_location optional) Locations and stores are given '
            "by name or ID too. At most 100 actions."
        ),
    ),
) -> None:
    """Apply several stock actions in one call: consume, open, inventory and transfer.

    Use this after the user confirms a batch (e.g. a stock check-in) instead of calling
    the single-product tools or commands one after another. Actions run in the order
    given. A failing action does not abort the others: each gets its own result with ok
    true/false and a message or error, and applied_count/failed_count say exactly what
    was applied.
    """
    parsed_actions = _json_array(actions, "actions")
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
        help="JSON array of confirmed apply items, each with product_id and amount.",
    ),
    list_id: int = typer.Option(
        1, "--list-id", "-l", help="Shopping list ID to reconcile against."
    ),
) -> None:
    """Preview shopping-list removals and amount updates after a purchase.

    Given confirmed Grocy product IDs for what was purchased, it proposes explicit
    shopping-item actions without applying them.
    """
    parsed_items = _json_array(items, "items")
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
        help=(
            'JSON array of action objects from the "actions" lists returned by '
            "workflow_shopping_reconcile_preview. They can be passed unchanged."
        ),
    ),
) -> None:
    """Apply explicit shopping-list reconciliation actions from a preview step.

    Actions run in order; at the first that fails it stops, and its error names the
    actions already applied, which must not be sent again, and the actions not attempted
    (positions counted from 0).
    """
    parsed_actions = _json_array(actions, "actions")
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
        help="First day (YYYY-MM-DD); today on the Grocy server when omitted.",
    ),
    end_date: str | None = typer.Option(
        None, "--end-date", help="Last day (YYYY-MM-DD); the end of the plan when omitted."
    ),
    list_id: int = typer.Option(
        1,
        "--list-id",
        help="Shopping list the actions write to (default 1).",
    ),
) -> None:
    """Preview what the planned meals need beyond stock and the shopping lists; writes nothing.

    Adds up per product what every meal in the window that is not marked done needs, at its
    servings, nested recipes and planned products included, and nets it once against stock
    and what all shopping lists hold (ticked lines too). Stock and list lines that meals
    before the window will use are held back; days before today are left out. Ingredients
    set not to be checked for stock are left out; one that only needs some in stock is
    ordered, in its recipe amount, only when nothing is left. A parent product's stock,
    which holds its child products', is shared out once too: a child's need draws on its own
    stock, the parent's on what is left. A recipe's "do not check against the shopping list"
    setting does not apply. Show the actions to the user, then pass the confirmed ones to
    workflow_meal_plan_shopping_apply.

    Returns actions (add a line, or raise an open line), products with each product's
    needed, in_stock, held_back, available, on_lists and to_buy amounts in its stock
    unit, not_counted with the ingredients of each recipe that have no amount, as it has
    no base or desired servings above 0 or a nested one no base servings above 0, and
    warnings, such as meals planned at 1 serving.
    """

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
        ...,
        help=(
            'JSON array of action objects from the preview\'s "actions". They can be passed '
            "unchanged."
        ),
    ),
) -> None:
    """Write the confirmed actions of workflow_meal_plan_shopping_preview exactly.

    Nothing is worked out again; actions can be left out before they are passed. An
    action whose line changed since the preview is refused, so preview again. Actions
    run in order; at the first that fails it stops, and its error names the actions
    already applied, which must not be sent again, and the actions not attempted
    (positions counted from 0).
    """
    parsed_actions = _json_array(actions, "actions")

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
