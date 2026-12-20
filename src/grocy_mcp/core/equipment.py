"""First-class equipment helpers for Grocy."""

from __future__ import annotations

from grocy_mcp.client import GrocyClient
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
from grocy_mcp.core.reference_data import _format_details
from grocy_mcp.core.resolve import resolve_entity


async def equipment_list(
    client: GrocyClient,
    description_length: DescriptionLength = LIST_DESCRIPTION_LENGTH,
    description_format: DescriptionFormat = "plain",
) -> str:
    """Return a formatted list of equipment items, with their descriptions.

    `description_length` is the most characters of each description shown, as one line of plain
    text (0 leaves them out), or "full" for the whole description in `description_format`.
    """
    items = await client.get_objects("equipment")
    if not items:
        return "No equipment found."

    rows = (
        (
            f"[{item.get('id', '?')}] {item.get('name', '?')}",
            list_description(item.get("description"), description_length, description_format),
        )
        for item in items
    )
    lines = [f"Equipment ({len(items)} item(s)):", *list_lines(rows, description_length == "full")]
    return "\n".join(lines)


async def equipment_list_data(
    client: GrocyClient,
    description_length: DescriptionLength | None = None,
    description_format: DescriptionFormat | None = None,
) -> list[dict]:
    """Return equipment items as Grocy stores them, each description as `equipment_list` shows it.

    Without a length or a format, the descriptions are Grocy's HTML.
    """
    items = await client.get_objects("equipment")
    return [with_description(item, description_format, description_length) for item in items]


async def equipment_details(
    client: GrocyClient, equipment: str, description_format: DescriptionFormat = "plain"
) -> str:
    """Return detailed equipment information, the description in `description_format`."""
    item = await equipment_details_data(client, equipment)
    description = description_from_grocy(item.get("description"), description_format)
    lines = [
        f"Equipment details for '{item.get('name', equipment)}':",
        _format_details({**item, "description": description.replace("\n", "\n    ")}),
    ]
    return "\n".join(lines)


async def equipment_details_data(
    client: GrocyClient, equipment: str, description_format: DescriptionFormat | None = None
) -> dict:
    """Return an equipment item as Grocy stores it, the description in `description_format`."""
    equipment_id = await resolve_entity(client, "equipment", equipment)
    return with_description(await client.get_object("equipment", equipment_id), description_format)


async def equipment_create(
    client: GrocyClient,
    name: str,
    description: str = "",
    description_format: DescriptionFormat = "html",
) -> str:
    """Create an equipment item, the description given in `description_format`."""
    data: dict[str, object] = {"name": name}
    if description:
        data["description"] = description_to_grocy(description, description_format)
    equipment_id = await client.create_object("equipment", data)
    return f"Equipment '{name}' created (ID {equipment_id})."


async def equipment_update(
    client: GrocyClient,
    equipment: str,
    name: str | None = None,
    description: str | None = None,
    description_format: DescriptionFormat = "html",
) -> str:
    """Update an equipment item, the description given in `description_format`."""
    equipment_id = await resolve_entity(client, "equipment", equipment)
    data: dict[str, object] = {}
    if name is not None:
        data["name"] = name
    if description is not None:
        data["description"] = description_to_grocy(description, description_format)
    await client.update_object("equipment", equipment_id, data)
    return f"Equipment '{equipment}' updated."
