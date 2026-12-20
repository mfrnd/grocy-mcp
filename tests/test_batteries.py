"""Tests for battery helpers."""

from datetime import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from grocy_mcp.core.batteries import (
    batteries_due_data,
    batteries_overdue_data,
    battery_charge,
    battery_cycle_history_data,
)
from grocy_mcp.exceptions import GrocyValidationError


async def test_batteries_due_data():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Remote battery", "used_in": "TV remote"},
    ]
    client.get_batteries.return_value = [
        {
            "battery_id": 1,
            "last_tracked_time": "2026-04-01 10:00:00",
            "next_estimated_charge_time": "2999-12-31 23:59:59",
        }
    ]
    client.get_local_time.return_value = datetime(2026, 12, 19, 18, 30)

    result = await batteries_due_data(client, days=7)

    assert result == []


async def test_batteries_due_and_overdue_go_by_grocys_local_time():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 1, "name": "Remote"}, {"id": 2, "name": "Scale"}]
    client.get_batteries.return_value = [
        {"battery_id": 1, "next_estimated_charge_time": "2026-12-19 18:00:00"},
        {"battery_id": 2, "next_estimated_charge_time": "2026-12-19 19:00:00"},
    ]
    client.get_local_time.return_value = datetime(2026, 12, 19, 18, 30)

    overdue = await batteries_overdue_data(client)
    due = await batteries_due_data(client, days=1)

    assert [b["name"] for b in overdue] == ["Remote"]
    assert [(b["name"], b["next_estimated_charge_time"]) for b in due] == [
        ("Scale", "2026-12-19 19:00:00")
    ]


async def test_batteries_overdue_data():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Remote battery", "used_in": "TV remote"},
    ]
    client.get_batteries.return_value = [
        {
            "battery_id": 1,
            "last_tracked_time": "2026-04-01 10:00:00",
            "next_estimated_charge_time": "2000-01-01 00:00:00",
        }
    ]
    client.get_local_time.return_value = datetime(2026, 12, 19, 18, 30)

    result = await batteries_overdue_data(client)

    assert len(result) == 1
    assert result[0]["name"] == "Remote battery"


async def test_battery_cycle_history_data_filters_and_sorts():
    client = AsyncMock()
    client.get_objects.side_effect = [
        [{"id": 1, "name": "Remote battery"}],
        [
            {"id": 3, "battery_id": 1, "tracked_time": "2026-04-02 10:00:00"},
            {"id": 2, "battery_id": 1, "tracked_time": "2026-04-01 10:00:00"},
            {"id": 9, "battery_id": 2, "tracked_time": "2026-04-03 10:00:00"},
        ],
    ]

    result = await battery_cycle_history_data(client, "Remote battery")

    assert [cycle["id"] for cycle in result] == [3, 2]


async def test_battery_charge_sends_the_time_in_grocys_form():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 1, "name": "Remote"}]
    client.get_time_zone.return_value = ZoneInfo("Europe/Berlin")

    await battery_charge(client, "Remote", "2026-12-20T17:00:00Z")

    client.charge_battery.assert_awaited_once_with(1, "2026-12-20 18:00:00")


async def test_battery_charge_refuses_a_time_grocy_would_replace_with_now():
    client = AsyncMock()

    with pytest.raises(GrocyValidationError, match="tracked_time"):
        await battery_charge(client, "Remote", "yesterday 18:00")

    client.charge_battery.assert_not_awaited()
