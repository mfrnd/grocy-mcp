"""Tests for equipment helpers."""

from unittest.mock import AsyncMock

from grocy_mcp.core.equipment import (
    equipment_create,
    equipment_details,
    equipment_details_data,
    equipment_list,
    equipment_list_data,
    equipment_update,
)

DESCRIPTION = "<p>Digital kitchen scale, <b>2 AAA</b>,</p><p>manual in the drawer</p>"


def _client() -> AsyncMock:
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 1, "name": "Scale", "description": DESCRIPTION}]
    client.get_named_objects.return_value = client.get_objects.return_value
    client.get_object.return_value = {"id": 1, "name": "Scale", "description": DESCRIPTION}
    return client


async def test_equipment_data_keeps_grocys_description_and_asks_for_nothing_else():
    client = _client()

    listed = await equipment_list_data(client)
    details = await equipment_details_data(client, "Scale")

    assert listed[0]["description"] == details["description"] == DESCRIPTION
    client.get_objects.assert_awaited_with("equipment")  # no batteries: Grocy links none


async def test_equipment_text_shows_the_description_as_plain_text():
    client = _client()

    listed = await equipment_list(client)
    details = await equipment_details(client, "Scale")

    assert "[1] Scale — Digital kitchen scale, 2 AAA, manual in the drawer" in listed
    assert "  description: Digital kitchen scale, 2 AAA,\n    manual in the drawer" in details


async def test_equipment_list_text_cuts_a_long_description():
    client = _client()
    client.get_objects.return_value = [{"id": 1, "name": "Scale", "description": "x" * 150}]

    listed = await equipment_list(client)

    assert listed.endswith("— " + "x" * 97 + "...")


async def test_equipment_create_and_update_send_only_grocys_fields():
    client = _client()
    client.create_object.return_value = 7

    await equipment_create(client, "Scale", "Digital")
    await equipment_update(client, "Scale", name="Kitchen scale", description="<p>New</p>")

    client.create_object.assert_awaited_once_with(
        "equipment", {"name": "Scale", "description": "Digital"}
    )
    client.update_object.assert_awaited_once_with(
        "equipment", 1, {"name": "Kitchen scale", "description": "<p>New</p>"}
    )
