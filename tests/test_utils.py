"""Tests for the shared helpers of the core modules."""

from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from grocy_mcp.core.utils import grocy_time_input, require_dates
from grocy_mcp.exceptions import GrocyValidationError


@pytest.fixture
def client():
    client = AsyncMock()
    client.get_time_zone.return_value = ZoneInfo("Europe/Berlin")
    return client


@pytest.mark.parametrize(
    ("value", "sent"),
    [
        ("2026-12-20 18:00", "2026-12-20 18:00:00"),
        ("2026-12-20T18:00:05", "2026-12-20 18:00:05"),
        (" 2026-12-20 18:00:05.75 ", "2026-12-20 18:00:05"),
    ],
)
async def test_a_time_without_an_offset_is_grocys_local_time(client, value, sent):
    assert await grocy_time_input(client, value, "tracked_time") == sent
    client.get_time_zone.assert_not_awaited()


@pytest.mark.parametrize(
    ("value", "sent"),
    [
        # Berlin is an hour ahead of UTC before the change to summer time, two hours after it
        ("2026-03-28T17:00:00Z", "2026-03-28 18:00:00"),
        ("2026-03-30T16:00:00Z", "2026-03-30 18:00:00"),
        ("2026-12-20 23:30+05:30", "2026-12-20 19:00:00"),
        ("2026-12-20T12:00:00-0500", "2026-12-20 18:00:00"),
    ],
)
async def test_a_time_with_an_offset_is_converted_by_the_rules_of_grocys_zone(client, value, sent):
    assert await grocy_time_input(client, value, "tracked_time") == sent


@pytest.mark.parametrize(
    "value",
    ["yesterday", "2026-12-20", "20261220T1800", "2026-13-01 10:00", "2026-12-20 18", ""],
)
async def test_a_time_grocy_would_replace_with_now_is_refused(client, value):
    with pytest.raises(GrocyValidationError, match="tracked_time must be a date and time"):
        await grocy_time_input(client, value, "tracked_time")
    client.get_time_zone.assert_not_awaited()


def test_require_dates_names_the_parameter_that_is_not_a_date():
    require_dates(day="2026-12-20", due_date=None)
    with pytest.raises(GrocyValidationError, match="due_date must be formatted as YYYY-MM-DD"):
        require_dates(day="2026-12-20", due_date="2026-12-20T18:00Z")
