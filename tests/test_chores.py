"""Tests for the chores core module."""

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest

from grocy_mcp.core.chores import (
    chore_create,
    chore_execute,
    chore_list,
    chore_overdue,
    chore_undo,
)
from grocy_mcp.exceptions import GrocyNotFoundError, GrocyServerError, GrocyValidationError


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client.get_chores.return_value = [
        {
            "chore_id": 1,
            "chore_name": "Vacuum",
            "next_estimated_execution_time": "2026-01-01 10:00:00",
            "last_tracked_time": "2025-12-01 10:00:00",
        },
        {
            "chore_id": 2,
            "chore_name": "Mop floors",
            "next_estimated_execution_time": "2099-01-01 10:00:00",
            "last_tracked_time": None,
        },
    ]
    client.execute_chore.return_value = None
    client.get_chore_executions.return_value = [
        {"id": 100, "chore_id": 1, "tracked_time": "2026-01-01 10:00:00"},
        {"id": 101, "chore_id": 1, "tracked_time": "2026-02-01 10:00:00"},
    ]
    client.undo_chore_execution.return_value = None
    client.create_object.return_value = 5
    client.get_local_time.return_value = datetime(2026, 3, 31, 12, 0)
    return client


async def test_chore_list(mock_client):
    mock_client.get_chores.return_value.append(
        {
            "chore_id": 3,
            "chore_name": "Defrost",
            "next_estimated_execution_time": "2999-12-31 23:59:59",
        }
    )
    result = await chore_list(mock_client)
    assert result.splitlines() == [
        "Chores:",
        "  [1] Vacuum — next: 2026-01-01 10:00:00",
        "  [2] Mop floors — next: 2099-01-01 10:00:00",
        "  [3] Defrost — next: not scheduled",
    ]


async def test_chore_overdue_goes_by_grocys_local_time(mock_client):
    mock_client.get_chores.return_value = [
        {
            "chore_id": 1,
            "chore_name": "Bins",
            "next_estimated_execution_time": "2026-12-19 18:00:00",
        },
        {
            "chore_id": 2,
            "chore_name": "Dust",
            "next_estimated_execution_time": "2026-12-19 19:00:00",
        },
    ]
    # 18:30 where Grocy runs, whatever this machine's clock or time zone says
    mock_client.get_local_time.return_value = datetime(2026, 12, 19, 18, 30)
    result = await chore_overdue(mock_client)
    assert result.splitlines() == ["Overdue chores:", "  Bins — was due: 2026-12-19 18:00:00"]


@pytest.mark.parametrize(
    ("given", "sent"),
    [
        ("2026-12-19", "2026-12-19"),  # Grocy takes a date for a chore
        (" 2026-12-19 07:30 ", "2026-12-19 07:30:00"),
        ("2026-12-19T06:30:00Z", "2026-12-19 07:30:00"),
    ],
)
async def test_chore_execute_sends_the_time_in_a_form_grocy_takes(mock_client, given, sent):
    mock_client.get_time_zone.return_value = ZoneInfo("Europe/Berlin")
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        result = await chore_execute(mock_client, "Vacuum", tracked_time=given)

    mock_client.execute_chore.assert_awaited_once_with(1, None, sent)
    assert result == f"Chore 'Vacuum' executed at {sent}."


@pytest.mark.parametrize("given", ["yesterday", "19.12.2026", "2026-12-32"])
async def test_chore_execute_refuses_a_time_grocy_would_replace_with_now(mock_client, given):
    with pytest.raises(GrocyValidationError, match="A date such as '2026-12-19' is taken too"):
        await chore_execute(mock_client, "Vacuum", tracked_time=given)

    mock_client.execute_chore.assert_not_awaited()


@pytest.mark.parametrize(
    ("after", "said"),
    [
        ([{"id": 8}], "was recorded as done, but Grocy then failed"),
        ([{"id": 7}], "^User does not exist$"),
        (GrocyServerError("down"), "could not be checked"),
    ],
    ids=["recorded", "not recorded", "unknown"],
)
@pytest.mark.parametrize("error", [GrocyValidationError, GrocyServerError])
async def test_a_failed_chore_says_whether_grocy_recorded_it(mock_client, after, said, error):
    mock_client.get_objects.side_effect = [[{"id": 7}], after]
    mock_client.execute_chore.side_effect = error("User does not exist")
    with (
        patch("grocy_mcp.core.chores.resolve_chore", return_value=1),
        pytest.raises(error, match=said),
    ):
        await chore_execute(mock_client, "Vacuum")


async def test_a_failed_chore_does_not_take_an_overlapping_execution_for_its_own(mock_client):
    log = [{"id": 7}]

    async def newest(*_, **__):
        await asyncio.sleep(0)
        return log[-1:]

    async def execute(chore_id, done_by, tracked_time):
        await asyncio.sleep(0)
        if done_by == 99:
            raise GrocyValidationError("Chore is not active")
        log.append({"id": log[-1]["id"] + 1})

    mock_client.get_objects.side_effect = newest
    mock_client.execute_chore.side_effect = execute
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        failed, done = await asyncio.gather(
            chore_execute(mock_client, "Vacuum", done_by=99),
            chore_execute(mock_client, "Vacuum"),
            return_exceptions=True,
        )
    assert str(failed) == "Chore is not active"
    assert done == "Chore 'Vacuum' executed."


async def test_chore_undo(mock_client):
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        result = await chore_undo(mock_client, "Vacuum")
        mock_client.get_chore_executions.assert_called_once_with(1)
        # Should undo the most recent execution (id=101)
        mock_client.undo_chore_execution.assert_called_once_with(101)
        assert result


async def test_chore_undo_skips_executions_already_undone(mock_client):
    mock_client.get_chore_executions.return_value = [
        {"id": 100, "chore_id": 1, "undone": 0},
        {"id": 101, "chore_id": 1, "undone": 1},
    ]
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        await chore_undo(mock_client, "Vacuum")
    mock_client.undo_chore_execution.assert_called_once_with(100)


@pytest.mark.parametrize(
    ("undone", "said"), [(1, "101 of chore 'Vacuum' was undone, but Grocy"), (0, "^no next user$")]
)
async def test_a_failed_chore_undo_says_whether_grocy_saved_it(mock_client, undone, said):
    rows = [{"id": 100, "undone": 0}, {"id": 101, "undone": 0}]
    mock_client.get_chore_executions.side_effect = [rows, [rows[0], {"id": 101, "undone": undone}]]
    mock_client.undo_chore_execution.side_effect = GrocyServerError("no next user")
    with (
        patch("grocy_mcp.core.chores.resolve_chore", return_value=1),
        pytest.raises(GrocyServerError, match=said),
    ):
        await chore_undo(mock_client, "Vacuum")


async def test_chore_create(mock_client):
    result = await chore_create(mock_client, "Water plants")
    mock_client.create_object.assert_called_once_with(
        "chores",
        {
            "name": "Water plants",
            "period_type": "manually",
            "period_interval": 1,
            "track_date_only": 0,
            "assignment_type": "no-assignment",
        },
    )
    assert result == "Chore 'Water plants' created (ID 5)."


@pytest.mark.parametrize(
    ("kwargs", "sent"),
    [
        (
            {"period_type": "weekly", "period_interval": 2, "weekdays": ["Monday", " friday"]},
            {"period_interval": 2, "track_date_only": 1, "period_config": "monday,friday"},
        ),
        (
            {"period_type": "monthly", "day_of_month": 15, "start_date": "2027-01-15"},
            {"track_date_only": 1, "period_days": 15, "start_date": "2027-01-15 00:00:00"},
        ),
        ({"period_type": "hourly", "period_interval": 8}, {"track_date_only": 0}),
        ({"period_type": "daily", "description": "Morning"}, {"description": "Morning"}),
    ],
)
async def test_chore_create_with_a_schedule(mock_client, kwargs, sent):
    await chore_create(mock_client, "Water plants", **kwargs)
    data = mock_client.create_object.call_args.args[1]
    assert data["period_type"] == kwargs["period_type"]
    assert sent.items() <= data.items()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"period_type": "fortnightly"}, "period_type must be one of"),
        ({"period_interval": 0}, "at least 1"),
        ({"period_type": "weekly"}, "weekdays is required"),
        ({"period_type": "daily", "weekdays": ["monday"]}, "weekdays is required"),
        ({"period_type": "weekly", "weekdays": ["mon"]}, "Unknown weekday"),
        ({"period_type": "monthly"}, "day_of_month is required"),
        ({"period_type": "monthly", "day_of_month": 32}, "between 1 and 31"),
        ({"start_date": "15.01.2027"}, "YYYY-MM-DD"),
    ],
)
async def test_chore_create_refuses_an_invalid_schedule(mock_client, kwargs, message):
    with pytest.raises(GrocyValidationError, match=message):
        await chore_create(mock_client, "Water plants", **kwargs)
    mock_client.create_object.assert_not_called()


async def test_chore_undo_no_executions(mock_client):
    mock_client.get_chore_executions.return_value = []
    with patch("grocy_mcp.core.chores.resolve_chore", return_value=1):
        result = await chore_undo(mock_client, "Vacuum")
        assert "No executions found" in result
        assert "'Vacuum'" in result


async def test_chore_list_empty(mock_client):
    mock_client.get_chores.return_value = []
    result = await chore_list(mock_client)
    assert result == "No chores found."


async def test_chore_execute_refuses_done_by_0_which_grocy_takes_for_the_keys_user():
    client = AsyncMock()
    with pytest.raises(GrocyNotFoundError, match="User 0 does not exist"):
        await chore_execute(client, "1", done_by=0)
    client.execute_chore.assert_not_awaited()


async def test_chore_execute_names_the_user_that_grocy_refuses():
    client = AsyncMock()
    client.get_objects.return_value = []
    client.execute_chore.side_effect = GrocyValidationError("User does not exist")
    with pytest.raises(GrocyNotFoundError, match="User 999 does not exist; system_user_list"):
        await chore_execute(client, "1", done_by=999)
