"""Tests for battery helpers."""

from datetime import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from grocy_mcp.core.batteries import (
    battery_charge,
    battery_details,
    battery_due_data,
    battery_history_data,
    battery_list,
    battery_overdue_data,
)
from grocy_mcp.exceptions import GrocyValidationError


async def test_battery_due_and_overdue_go_by_grocys_local_time():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 1, "name": "Remote"}, {"id": 2, "name": "Scale"}]
    client.get_batteries.return_value = [
        {"battery_id": 1, "next_estimated_charge_time": "2026-12-19 18:00:00"},
        {"battery_id": 2, "next_estimated_charge_time": "2026-12-19 19:00:00"},
    ]
    client.get_local_time.return_value = datetime(2026, 12, 19, 18, 30)

    overdue = await battery_overdue_data(client)
    due = await battery_due_data(client, days=1)

    assert [b["name"] for b in overdue] == ["Remote"]
    assert [(b["name"], b["next_estimated_charge_time"]) for b in due] == [
        ("Scale", "2026-12-19 19:00:00")
    ]


async def test_a_battery_without_a_charge_interval_is_never_due():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 1, "name": "Remote"}]
    never = {"battery_id": 1, "next_estimated_charge_time": "2999-12-31 23:59:59"}
    client.get_batteries.return_value = [never]
    client.get_battery.return_value = {"battery": {"id": 1, "name": "Remote"}, **never}
    client.get_local_time.return_value = datetime(2026, 12, 19, 18, 30)

    assert await battery_list(client) == "Batteries:\n  [1] Remote — next charge: not scheduled"
    assert "2999" not in await battery_details(client, "1")
    assert await battery_due_data(client, days=400_000) == []


async def test_a_battery_never_charged_is_not_called_unscheduled():
    client = AsyncMock()
    battery = {"id": 1, "name": "Remote", "charge_interval_days": 30}
    client.get_objects.return_value = [battery]
    client.get_batteries.return_value = [{"battery_id": 1, "next_estimated_charge_time": None}]
    client.get_battery.return_value = {"battery": battery, "next_estimated_charge_time": None}

    assert await battery_list(client) == "Batteries:\n  [1] Remote — next charge: unknown"
    assert "next_estimated_charge_time: unknown" in await battery_details(client, "1")


async def test_battery_history_data_is_of_this_battery_and_newest_first():
    client = AsyncMock()
    client.get_named_objects.return_value = [{"id": 1, "name": "Remote battery"}]
    client.get_objects.return_value = [
        {"id": 2, "battery_id": 1, "tracked_time": "2026-04-01 10:00:00"},
        {"id": 3, "battery_id": 1, "tracked_time": "2026-04-02 10:00:00"},
    ]

    result = await battery_history_data(client, "Remote battery")

    assert [cycle["id"] for cycle in result] == [3, 2]
    client.get_objects.assert_awaited_once_with("battery_charge_cycles", "battery_id=1")


async def test_battery_charge_sends_the_time_in_grocys_form():
    client = AsyncMock()
    client.get_named_objects.return_value = [{"id": 1, "name": "Remote"}]
    client.get_time_zone.return_value = ZoneInfo("Europe/Berlin")

    await battery_charge(client, "Remote", "2026-12-20T17:00:00Z")

    client.charge_battery.assert_awaited_once_with(1, "2026-12-20 18:00:00")


async def test_battery_charge_refuses_a_time_grocy_would_replace_with_now():
    client = AsyncMock()

    with pytest.raises(GrocyValidationError, match="tracked_time"):
        await battery_charge(client, "Remote", "yesterday 18:00")

    client.charge_battery.assert_not_awaited()
