"""Checks of the Grocy user IDs that a write carries.

Grocy saves any ID in a field that names a user, and the object then belongs to nobody, or to a
user created later. So each ID is checked before the write.
"""

from __future__ import annotations

from collections.abc import Iterable

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.resolve import is_numeric_id
from grocy_mcp.exceptions import GrocyAuthError, GrocyNotFoundError, GrocyValidationError

# The fields of the entities Grocy lets the API write that hold user IDs
USER_ID_FIELDS = {
    "tasks": ("assigned_to_user_id",),
    "chores": (
        "next_execution_assigned_to_user_id",
        "rescheduled_next_execution_assigned_to_user_id",
        "assignment_config",
    ),
}
# Fields that hold several IDs, which Grocy's web form sends as one string: "1,2"
_LIST_FIELDS = {"assignment_config"}


def unknown_user_error(user_id: int) -> GrocyNotFoundError:
    """The error for a user ID that no Grocy user has."""
    return GrocyNotFoundError(f"User {user_id} does not exist; system_user_list lists them.")


async def require_users(client: GrocyClient, user_ids: Iterable[int]) -> None:
    """Make sure that each of the user IDs is a Grocy user's, before it is written.

    Listing the users needs the permission USERS_READ. Without it, only the ID of the API key's
    own user can be checked, and any other ID is refused.

    Raises:
        GrocyNotFoundError: An ID is no user's.
        GrocyAuthError: An ID cannot be checked.
    """
    wanted = list(dict.fromkeys(user_ids))
    if not wanted:
        return
    for user_id in wanted:
        if user_id < 1:
            raise unknown_user_error(user_id)
    try:
        users = await client.get_users()
    except GrocyAuthError as e:
        if "USERS_READ" not in str(e):
            raise
        own = (await client.get_current_user()).get("id")
        others = [user_id for user_id in wanted if own is None or user_id != int(own)]
        if not others:
            return
        hint = "" if own is None else f" The key's own user ID, {own}, works without it."
        raise GrocyAuthError(
            f"Could not check that user {', '.join(map(str, others))} exists: listing the users "
            f"needs the permission USERS_READ, which the key's user lacks. Nothing was written."
            f"{hint}",
            403,
        ) from None
    known = {int(user["id"]) for user in users}
    for user_id in wanted:
        if user_id not in known:
            raise unknown_user_error(user_id)


def _ids_in(field: str, value: object) -> list[int]:
    """The user IDs a field's value holds; none for null and "", which stand for nobody."""
    if value is None or value == "":
        return []
    several = field in _LIST_FIELDS
    if isinstance(value, int) and not isinstance(value, bool):
        return [value]
    if isinstance(value, str):
        # For who-least-did-first Grocy looks for a user with LIKE '%,3,%', which " 3" and "03"
        # never match
        parts = value.split(",") if several else [value]
        if all(is_numeric_id(part) and part == str(int(part)) for part in parts):
            return [int(part) for part in parts]
    wanted = 'user IDs in one string, such as "1,2"' if several else "a user ID"
    raise GrocyValidationError(
        f'{field} must be {wanted}, or null or "" for nobody, not {value!r}.'
    )


async def require_user_fields(client: GrocyClient, entity: str, data: object) -> None:
    """Check the user IDs in the data of an entity that is about to be created or changed.

    Data without a field of `USER_ID_FIELDS` costs no request.

    Raises:
        GrocyNotFoundError: An ID is no user's.
        GrocyAuthError: An ID cannot be checked.
        GrocyValidationError: A field holds something else than user IDs.
    """
    fields = USER_ID_FIELDS.get(entity)
    if not fields or not isinstance(data, dict):
        return
    user_ids: list[int] = []
    for key, value in data.items():
        # Grocy's database takes a field name in any case
        if (field := key.lower()) in fields:
            user_ids += _ids_in(field, value)
        elif f"{field}_id" in fields:
            # Grocy's database layer takes an object under the name without "_id" for the row
            # referred to: it saves the object's ID, and fails only after that
            raise GrocyValidationError(f"Give the user's ID in {field}_id, not {key}.")
    await require_users(client, user_ids)
