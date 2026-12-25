"""Core system information, the users and generic entity management for Grocy."""

from __future__ import annotations

import re
import unicodedata

from grocy_mcp.client import GrocyClient, grocy_version_text
from grocy_mcp.core.reference_data import (
    NON_DELETABLE_ENTITIES,
    READ_ONLY_ENTITIES,
    _format_details,
)
from grocy_mcp.core.users import require_user_fields, require_users
from grocy_mcp.core.utils import tidy_amount, zero_rows_note
from grocy_mcp.exceptions import (
    GrocyAuthError,
    GrocyNotFoundError,
    GrocyServerError,
    GrocyValidationError,
)

_NOT_NULL = re.compile(r"NOT NULL constraint failed: (\w+)\.(\w+)")
_UNIQUE = re.compile(r"UNIQUE constraint failed: ((?:\w+\.\w+(?:, )?)+)")
_FOREIGN_KEY = "FOREIGN KEY constraint failed"
_NO_SUCH_COLUMN = re.compile(r"no such column: (\w+)")

# A condition as Grocy reads it (`BaseApiController::FilterData` in 4.7.1, `filter` in 4.4.1,
# with the same patterns), but whole: Grocy takes the first part of a condition that fits and
# ignores the rest, and it accepts `!<`, `!>`, `!<=`, `!>=` and `!§` and then filters on nothing.
_CONDITION = re.compile(r"([A-Za-z_][A-Za-z0-9_]+)(!=|!~|>=|<=|=|~|<|>|§)(.*)", re.DOTALL)
_ORDER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(:(asc|desc))?")
# Views whose rows Grocy computes; in some of them an ID is the same in every row.
_VIEWS = {
    "stock_current_locations",
    "products_last_purchased",
    "products_average_price",
    "quantity_unit_conversions_resolved",
    "recipes_pos_resolved",
    "product_barcodes_view",
    "permission_hierarchy",
}
# SQLite's keywords (sqlite.org/lang_keywords.html). Grocy puts a condition's field into its SQL
# unquoted, so a field named after one of them fails there with a syntax error.
_SQL_KEYWORD_TEXT = """
    ABORT ACTION ADD AFTER ALL ALTER ALWAYS ANALYZE AND AS ASC ATTACH AUTOINCREMENT BEFORE BEGIN
    BETWEEN BY CASCADE CASE CAST CHECK COLLATE COLUMN COMMIT CONFLICT CONSTRAINT CREATE CROSS
    CURRENT CURRENT_DATE CURRENT_TIME CURRENT_TIMESTAMP DATABASE DEFAULT DEFERRABLE DEFERRED
    DELETE DESC DETACH DISTINCT DO DROP EACH ELSE END ESCAPE EXCEPT EXCLUDE EXCLUSIVE EXISTS
    EXPLAIN FAIL FILTER FIRST FOLLOWING FOR FOREIGN FROM FULL GENERATED GLOB GROUP GROUPS HAVING
    IF IGNORE IMMEDIATE IN INDEX INDEXED INITIALLY INNER INSERT INSTEAD INTERSECT INTO IS ISNULL
    JOIN KEY LAST LEFT LIKE LIMIT MATCH MATERIALIZED NATURAL NO NOT NOTHING NOTNULL NULL NULLS OF
    OFFSET ON OR ORDER OTHERS OUTER OVER PARTITION PLAN PRAGMA PRECEDING PRIMARY QUERY RAISE
    RANGE RECURSIVE REFERENCES REGEXP REINDEX RELEASE RENAME REPLACE RESTRICT RETURNING RIGHT
    ROLLBACK ROW ROWS SAVEPOINT SELECT SET TABLE TEMP TEMPORARY THEN TIES TO TRANSACTION TRIGGER
    UNBOUNDED UNION UNIQUE UPDATE USING VACUUM VALUES VIEW VIRTUAL WHEN WHERE WINDOW WITH WITHOUT
"""
_SQL_KEYWORDS = frozenset(_SQL_KEYWORD_TEXT.split())
_OPERATOR_TEXT = (
    "= equal, != not equal, < > <= >= compare, ~ contains, !~ does not contain, § matches a "
    "regular expression"
)


_STOCK_HINT = (
    "Change stock with stock_add, stock_consume, stock_transfer, stock_open or stock_inventory."
)


def _reject_read_only(entity: str, action: str) -> None:
    """Refuse writes to read-only views before sending a request Grocy would reject."""
    blocked = READ_ONLY_ENTITIES | (NON_DELETABLE_ENTITIES if action == "delete" else set())
    if entity in blocked:
        hint = f" {_STOCK_HINT}" if entity.startswith("stock") else ""
        raise GrocyValidationError(
            f"Cannot {action} '{entity}': it is a read-only view that entity_list can "
            f"read but not change.{hint}"
        )


def _friendly_constraint_error(entity: str, action: str, error: GrocyValidationError) -> Exception:
    """Turn a raw Grocy/SQLite constraint failure into a message that says what to do next."""
    text = str(error)
    if match := _NOT_NULL.search(text):
        column = match.group(2)
        hint = (
            " Use location_list or catalog_list to find a valid ID."
            if column.endswith("_id") or column.startswith("qu_id_")
            else ""
        )
        return GrocyValidationError(
            f"Cannot {action} {entity}: required field '{column}' is missing. Add it to data "
            f"and retry; Grocy reports one missing field at a time.{hint}"
        )
    if match := _UNIQUE.search(text):
        columns = [part.split(".")[-1] for part in match.group(1).split(", ")]
        if len(columns) == 1:
            what = f"the same '{columns[0]}'"
        else:
            what = "the same combination of " + ", ".join(f"'{c}'" for c in columns)
        return GrocyValidationError(
            f"Cannot {action} {entity}: a record with {what} already exists. "
            "Use different values, or update the existing record."
        )
    if _FOREIGN_KEY in text:
        return GrocyValidationError(
            f"Cannot {action} {entity}: an ID in data refers to a record that does not exist. "
            "Check the *_id values with the matching list tool."
        )
    return error


async def system_info(client: GrocyClient) -> str:
    """Return Grocy system information, with the time zone and time that all times are in."""
    info = await client.get_system_info()
    now = await client.get_system_time()
    version = grocy_version_text(info)
    php_version = info.get("php_version", "unknown")
    sqlite_version = info.get("sqlite_version", "unknown")

    return (
        f"Grocy System Info:\n"
        f"  Grocy version: {version}\n"
        f"  PHP version: {php_version}\n"
        f"  SQLite version: {sqlite_version}\n"
        f"  Time zone: {now.get('timezone', 'unknown')}\n"
        f"  Local time: {now.get('time_local', 'unknown')}"
    )


async def system_user_list_data(client: GrocyClient) -> list[dict]:
    """The ID, username and display name of each Grocy user, and nothing else of them.

    Raises:
        GrocyAuthError: The API key's user lacks the permission USERS_READ.
    """
    try:
        users = await client.get_users()
    except GrocyAuthError as e:
        if "USERS_READ" not in str(e):
            raise
        # Grocy's answer carries a PHP stack trace, which says nothing more
        raise GrocyAuthError(
            "Grocy denied this request to the key's user (403): listing the users needs the "
            "permission USERS_READ. chore_execute without done_by records the key's user.",
            403,
        ) from e
    return [
        {field: user.get(field) for field in ("id", "username", "display_name")} for user in users
    ]


async def system_user_list(client: GrocyClient) -> str:
    """List Grocy's users, a line each with the ID, the display name and the username.

    Raises:
        GrocyAuthError: The API key's user lacks the permission USERS_READ.
    """
    users = await system_user_list_data(client)
    lines = [f"Users ({len(users)}):"]
    for user in users:
        lines.append(f"  [{user['id']}] {user['display_name']} (username: {user['username']})")
    return "\n".join(lines)


def _value_char_ok(char: str) -> bool:
    """Whether Grocy's value pattern takes `char`: space to backslash, ^ _ |, letters, marks."""
    return " " <= char <= "\\" or char in "^_|" or unicodedata.category(char)[0] in "LM"


def _entity_conditions(query: str | list[str] | None) -> list[tuple[str, str, str]]:
    """Check conditions of the form `field<op>value` and return them as (field, op, value),
    refusing any that Grocy would misread.

    Grocy answers a condition it cannot parse with an error 500, and silently drops or cuts off
    others, so each is checked whole here.

    Raises:
        GrocyValidationError: A condition is not `field<op>value` with one of Grocy's operators,
            its value holds a character that Grocy cannot filter on or a wildcard of `~`, or
            it starts with `=`, `<`, `>` or `~` (a typo guard).
    """
    conditions = [query] if isinstance(query, str) else list(query or [])
    parsed = []
    for condition in conditions:
        if not isinstance(condition, str) or not (match := _CONDITION.fullmatch(condition)):
            raise GrocyValidationError(
                f"Condition {condition!r} is not field<op>value, such as product_id=12. A field "
                f"is a letter or _ and at least one more letter, digit or _; the operators are "
                f"{_OPERATOR_TEXT}."
            )
        field, op, value = match.groups()
        if not value:
            raise GrocyValidationError(f"Condition {condition!r} has no value after {op!r}.")
        if value[0] in "=<>~":
            # A typo guard: Grocy reads name==Milk as name equal to "=Milk".
            raise GrocyValidationError(
                f"Condition {condition!r} has a value that starts with {value[0]!r}; the "
                f"operators are {_OPERATOR_TEXT}."
            )
        if bad := sorted({c for c in value if not _value_char_ok(c)}):
            raise GrocyValidationError(
                f"Condition {condition!r}: Grocy cannot filter on the character(s) "
                f"{' '.join(repr(c) for c in bad)}. Leave them out, e.g. with ~ on a part of "
                "the value without them."
            )
        if op in ("~", "!~") and (wildcards := sorted(set(value) & {"%", "_"})):
            what = " and ".join(repr(c) for c in wildcards)
            instead = (
                f"For the character itself use § with a regular expression, such as "
                f"{field}§{value}, in which % and _ stand for themselves: § matches "
                "case-sensitively, and a backslash before . ( ) [ ] * + ? ^ $ | makes that "
                "character literal."
                if op == "~"
                else "Grocy has no 'does not match' for regular expressions: leave % and _ out, "
                "or list with ~ or § and compare."
            )
            raise GrocyValidationError(
                f"Condition {condition!r}: in a {op} value Grocy reads {what} as "
                f"{'wildcards' if len(wildcards) > 1 else 'a wildcard'} (% any text, _ any one "
                f"character). {instead}"
            )
        if op == "!=" and value.casefold() == "null":
            raise GrocyValidationError(
                f"Condition {condition!r} would match every record: Grocy reads != null as "
                f"'not the text null, or no value'. {field}=null finds the records where "
                f"{field} has no value; a comparison such as {field}>0 finds those where it is set."
            )
        parsed.append((field, op, value))
    return parsed


async def entity_list_data(
    client: GrocyClient,
    entity: str,
    query: str | list[str] | None = None,
    order: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
) -> list[dict]:
    """The records of an entity, as Grocy stores them, that meet every condition in `query`.

    Args:
        client: Grocy client.
        entity: Grocy entity name, e.g. product_barcodes.
        query: Conditions `field<op>value`, all of which a record meets, e.g.
            `["product_id=12", "amount>1"]`.
        order: Field to sort by, `field` or `field:desc`.
        limit: Most records to return.
        offset: Records to skip first.

    Raises:
        GrocyValidationError: A condition, the order, the limit or the offset is malformed, or
            a field named in them does not exist in the entity.
    """
    conditions = _entity_conditions(query)
    return await _entity_rows(client, entity, conditions, order, limit, offset)


async def _entity_rows(
    client: GrocyClient,
    entity: str,
    conditions: list[tuple[str, str, str]],
    order: str | None,
    limit: int | None,
    offset: int | None,
) -> list[dict]:
    """The records that meet conditions already checked, with Grocy's errors on a field named
    in them or in the order turned into a validation error."""
    if order is not None and not _ORDER.fullmatch(order):
        raise GrocyValidationError(
            f"order {order!r} is not a field name, optionally with :asc or :desc, such as "
            "name:desc."
        )
    if limit is not None and limit < 1:
        raise GrocyValidationError("limit must be at least 1.")
    if offset is not None and offset < 0:
        raise GrocyValidationError("offset cannot be negative.")
    named = [field for field, _, _ in conditions] + ([order.split(":")[0]] if order else [])
    if keywords := [field for field in named if field.upper() in _SQL_KEYWORDS]:
        raise GrocyValidationError(
            f"Grocy cannot filter or sort on a field named after a word of SQL "
            f"({', '.join(repr(f) for f in keywords)}); discover_fields lists the fields of "
            f"{entity}."
        )
    query = [f"{field}{op}{value}" for field, op, value in conditions]
    try:
        return await client.get_objects(entity, query, order, limit, offset)
    except GrocyServerError as e:
        text = str(e)
        if (match := _NO_SUCH_COLUMN.search(text)) and match.group(1).casefold() in {
            field.casefold() for field in named
        }:
            raise GrocyValidationError(
                f"{entity} has no field '{match.group(1)}'. discover_fields lists its fields."
            ) from e
        raise


async def entity_list(
    client: GrocyClient,
    entity: str,
    query: str | list[str] | None = None,
    order: str | None = None,
    limit: int | None = None,
    offset: int | None = None,
) -> str:
    """List the objects of an entity type that meet the conditions, one line each.

    Args:
        client: Grocy client.
        entity: Grocy entity name, e.g. product_barcodes.
        query: Conditions `field<op>value`, all of which a record meets.
        order: Field to sort by, `field` or `field:desc`.
        limit: Most records to list.
        offset: Records to skip first.
    """
    conditions = _entity_conditions(query)
    items = await _entity_rows(client, entity, conditions, order, limit, offset)
    if not items:
        listed = ", ".join(f"{field}{op}{value}" for field, op, value in conditions)
        suffix = f" matching {listed}" if listed else ""
        return f"No {entity} found{suffix}."

    hidden = 0
    if entity == "stock_current_locations":
        tidy_items = []
        for item in items:
            amount = tidy_amount(item.get("amount"))
            if amount == 0:
                hidden += 1
                continue
            tidy_items.append({**item, "amount": amount} if amount is not None else item)
        items = tidy_items

    lines = [f"{entity} ({len(items)} item(s)):"]
    for item in items:
        item_id = item.get("id", "?")
        name = item.get("name", str(item))
        lines.append(f"  [{item_id}] {name}")
    if hidden:
        lines.append(f"  {zero_rows_note(hidden)}")

    return "\n".join(lines)


async def entity_details_data(client: GrocyClient, entity: str, obj_id: int) -> dict:
    """One record of any Grocy entity, with all its fields and userfields, as Grocy stores it.

    Args:
        client: Grocy client.
        entity: Grocy entity name, e.g. product_barcodes.
        obj_id: The record's ID.

    Raises:
        GrocyNotFoundError: The entity has no record with this ID.
    """
    try:
        return await client.get_object(entity, obj_id)
    except GrocyNotFoundError as e:
        hint = (
            f" In a view such as {entity} an ID need not name one row; entity_list with a "
            "query finds rows by their fields."
            if entity in _VIEWS
            else " entity_list lists the IDs."
        )
        raise GrocyNotFoundError(f"{entity} has no record with ID {obj_id}.{hint}") from e


async def entity_details(client: GrocyClient, entity: str, obj_id: int) -> str:
    """One record of any Grocy entity, a line per field that has a value.

    Args:
        client: Grocy client.
        entity: Grocy entity name, e.g. product_barcodes.
        obj_id: The record's ID.
    """
    item = await entity_details_data(client, entity, obj_id)
    return f"{entity} {obj_id}:\n{_format_details(item)}"


async def entity_create(client: GrocyClient, entity: str, data: dict | None = None) -> str:
    """Create an object of any Grocy entity type from the fields given."""
    _reject_read_only(entity, "create")
    await require_user_fields(client, entity, data)
    try:
        created_id = await client.create_object(entity, data or {})
    except GrocyValidationError as e:
        raise _friendly_constraint_error(entity, "create", e) from e
    return f"Created {entity} object with ID {created_id}."


async def entity_update(client: GrocyClient, entity: str, obj_id: int, data: dict) -> str:
    """Change the fields given on an object of any Grocy entity type; userfields are refused."""
    _reject_read_only(entity, "update")
    if "userfields" in data:
        raise GrocyValidationError(
            "Use entity_set_userfields for userfields; entity updates cannot change them."
        )
    await require_user_fields(client, entity, data)
    try:
        await client.update_object(entity, obj_id, data)
    except GrocyValidationError as e:
        raise _friendly_constraint_error(entity, "update", e) from e
    return f"Updated {entity} object ID {obj_id}."


async def entity_delete(client: GrocyClient, entity: str, obj_id: int) -> str:
    """Delete an object of any Grocy entity type."""
    _reject_read_only(entity, "delete")
    await client.delete_object(entity, obj_id)
    return f"Deleted {entity} object ID {obj_id}."


async def entity_set_userfields(client: GrocyClient, entity: str, obj_id: int, data: dict) -> str:
    """Set userfield values on an existing Grocy entity object.

    Raises:
        GrocyNotFoundError: `entity` is "users" and no user has the ID `obj_id`.
        GrocyAuthError: That ID cannot be checked (see `require_users`).
    """
    if not isinstance(data, dict) or not data:
        raise GrocyValidationError(
            "entity_set_userfields requires a non-empty object of field values."
        )
    if entity == "users":
        await require_users(client, [obj_id])  # Grocy saves them for any ID
    await client.update_userfields(entity, obj_id, data)
    return f"Updated userfields for {entity} object ID {obj_id}."
