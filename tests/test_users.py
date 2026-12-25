"""Tests for the check of the user IDs that a write carries."""

import httpx
import pytest

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.system import entity_create, entity_set_userfields, entity_update
from grocy_mcp.core.tasks import task_create
from grocy_mcp.exceptions import (
    GrocyAuthError,
    GrocyNotFoundError,
    GrocyServerError,
    GrocyValidationError,
)

_DENIED = {"error_message": "Permission missing: USERS_READ"}

# Every way to write a user ID but chore_execute, each given one that no user has. No write
# route exists in these tests, so a write fails them.
_WRITES = {
    "entity_set_userfields": lambda c: entity_set_userfields(c, "users", 999, {"nick": "x"}),
    "task_create": lambda c: task_create(c, "Fix door", assigned_to=999),
    "entity_create": lambda c: entity_create(c, "tasks", {"assigned_to_user_id": "999"}),
    "entity_update": lambda c: entity_update(
        c, "chores", 1, {"next_execution_assigned_to_user_id": 999}
    ),
    "entity_create-list": lambda c: entity_create(c, "chores", {"assignment_config": "1,999"}),
    "entity_update-case": lambda c: entity_update(
        c, "chores", 1, {"Rescheduled_Next_Execution_Assigned_To_User_ID": 999}
    ),
}


@pytest.mark.parametrize("write", _WRITES.values(), ids=_WRITES)
async def test_no_write_assigns_a_user_that_does_not_exist(base_url, api_key, mock_api, write):
    mock_api.get("/users").mock(return_value=httpx.Response(200, json=[{"id": 1}]))
    async with GrocyClient(base_url, api_key) as client:
        with pytest.raises(GrocyNotFoundError, match="User 999 does not exist"):
            await write(client)


@pytest.mark.parametrize("unknown", [0, -1])
async def test_an_id_below_one_is_no_users(base_url, api_key, mock_api, unknown):
    async with GrocyClient(base_url, api_key) as client:
        with pytest.raises(GrocyNotFoundError, match=f"User {unknown} does not exist"):
            await task_create(client, "Fix door", assigned_to=unknown)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("assigned_to_user_id", "admin"),
        ("assigned_to_user_id", 2.5),
        ("assigned_to_user_id", True),
        ("assigned_to_user_id", "1,2"),
        ("assignment_config", [1, 2]),
        ("assignment_config", "1,"),
        ("assignment_config", "1, 2"),
        ("assignment_config", "01,2"),
        ("assigned_to_user_id", " 1"),
    ],
)
async def test_a_value_that_is_no_user_id_is_refused(base_url, api_key, mock_api, field, value):
    entity = "tasks" if field == "assigned_to_user_id" else "chores"
    async with GrocyClient(base_url, api_key) as client:
        with pytest.raises(GrocyValidationError, match=f"{field} must be"):
            await entity_create(client, entity, {field: value})


@pytest.mark.parametrize(
    ("entity", "key"),
    [
        ("tasks", "assigned_to_user"),
        ("chores", "Next_Execution_Assigned_To_User"),
        ("chores", "rescheduled_next_execution_assigned_to_user"),
    ],
)
async def test_a_user_given_as_an_object_is_refused(base_url, api_key, mock_api, entity, key):
    # Grocy would save the object's ID and then fail
    async with GrocyClient(base_url, api_key) as client:
        with pytest.raises(GrocyValidationError, match=f"not {key}"):
            await entity_update(client, entity, 1, {key: {"id": 999}})


async def test_without_users_read_only_the_keys_own_id_is_written(base_url, api_key, mock_api):
    mock_api.get("/users").mock(return_value=httpx.Response(403, json=_DENIED))
    mock_api.get("/user").mock(return_value=httpx.Response(200, json=[{"id": 2}]))
    async with GrocyClient(base_url, api_key) as client:
        with pytest.raises(GrocyAuthError, match="user 1 exists.*own user ID, 2,"):
            await entity_create(client, "chores", {"assignment_config": "2,1"})

        add = mock_api.post("/objects/tasks").mock(
            return_value=httpx.Response(200, json={"created_object_id": "7"})
        )
        await task_create(client, "Fix door", assigned_to=2)
    assert add.call_count == 1


@pytest.mark.parametrize(
    ("status", "error"), [(403, GrocyAuthError), (500, GrocyServerError)], ids=["403", "500"]
)
async def test_nothing_is_written_when_the_users_cannot_be_read(
    base_url, api_key, mock_api, status, error
):
    mock_api.get("/users").mock(
        return_value=httpx.Response(status, json={"error_message": "Blocked by proxy"})
    )
    async with GrocyClient(base_url, api_key) as client:
        with pytest.raises(error, match="Blocked by proxy"):
            await task_create(client, "Fix door", assigned_to=2)


@pytest.mark.parametrize(
    ("entity", "data"),
    [
        ("tasks", {"name": "Fix door"}),
        ("tasks", {"assigned_to_user_id": None}),
        ("chores", {"assignment_config": "", "next_execution_assigned_to_user_id": ""}),
        ("locations", {"assigned_to_user_id": 999}),
    ],
    ids=["no-user-field", "null", "empty", "other-entity"],
)
async def test_data_that_names_no_user_is_written_without_a_lookup(
    base_url, api_key, mock_api, entity, data
):
    # no route for /users: a lookup would fail the test
    add = mock_api.post(f"/objects/{entity}").mock(
        return_value=httpx.Response(200, json={"created_object_id": "7"})
    )
    async with GrocyClient(base_url, api_key) as client:
        await entity_create(client, entity, data)
    assert add.called
