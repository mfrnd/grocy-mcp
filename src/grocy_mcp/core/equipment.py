"""First-class equipment helpers for Grocy."""

from __future__ import annotations

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.reference_data import _format_details
from grocy_mcp.core.resolve import resolve_entity
from grocy_mcp.core.utils import plain_text

# Grocy keeps an equipment description as HTML from its editor. The text views show it as plain
# text; the structured data keeps Grocy's own value, so that reading and updating it keeps the
# formatting.
_LIST_DESCRIPTION_LENGTH = 100


async def equipment_list(client: GrocyClient) -> str:
    """Return a formatted list of equipment items, with the start of each description."""
    items = await equipment_list_data(client)
    if not items:
        return "No equipment found."

    lines = [f"Equipment ({len(items)} item(s)):"]
    for item in items:
        description = plain_text(item.get("description"), _LIST_DESCRIPTION_LENGTH)
        suffix = f" — {description}" if description else ""
        lines.append(f"  [{item.get('id', '?')}] {item.get('name', '?')}{suffix}")
    return "\n".join(lines)


async def equipment_list_data(client: GrocyClient) -> list[dict]:
    """Return equipment items as Grocy stores them."""
    return await client.get_objects("equipment")


async def equipment_details(client: GrocyClient, equipment: str) -> str:
    """Return detailed equipment information, with the description as plain text."""
    item = await equipment_details_data(client, equipment)
    description = plain_text(item.get("description")).replace("\n", "\n    ")
    lines = [
        f"Equipment details for '{item.get('name', equipment)}':",
        _format_details({**item, "description": description}),
    ]
    return "\n".join(lines)


async def equipment_details_data(client: GrocyClient, equipment: str) -> dict:
    """Return an equipment item as Grocy stores it."""
    equipment_id = await resolve_entity(client, "equipment", equipment)
    return await client.get_object("equipment", equipment_id)


async def equipment_create(
    client: GrocyClient,
    name: str,
    description: str = "",
) -> str:
    """Create an equipment item."""
    data: dict[str, object] = {"name": name}
    if description:
        data["description"] = description
    equipment_id = await client.create_object("equipment", data)
    return f"Equipment '{name}' created (ID {equipment_id})."


async def equipment_update(
    client: GrocyClient,
    equipment: str,
    name: str | None = None,
    description: str | None = None,
) -> str:
    """Update an equipment item."""
    equipment_id = await resolve_entity(client, "equipment", equipment)
    data: dict[str, object] = {}
    if name is not None:
        data["name"] = name
    if description is not None:
        data["description"] = description
    await client.update_object("equipment", equipment_id, data)
    return f"Equipment '{equipment}' updated."
