"""Core chore management functions for Grocy."""

from __future__ import annotations

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.locks import keyed_lock, new_registry
from grocy_mcp.core.resolve import resolve_chore
from grocy_mcp.core.users import unknown_user_error
from grocy_mcp.core.utils import (
    NEVER_DATE,
    grocy_time_input,
    is_iso_date,
    newest_id,
    parse_datetime,
)
from grocy_mcp.exceptions import GrocyError, GrocyServerError, GrocyValidationError

_chore_locks = new_registry()


def _chore_name(entry: dict) -> str:
    """Name of a chore in Grocy's `/chores` answer, which has it as `chore_name`."""
    return entry.get("chore_name") or f"Chore {entry.get('chore_id')}"


async def chore_list(client: GrocyClient) -> str:
    """Return a formatted list of all chores."""
    chores = await client.get_chores()
    if not chores:
        return "No chores found."

    lines = ["Chores:"]
    for entry in chores:
        next_exec = entry.get("next_estimated_execution_time") or ""
        # A chore without a schedule is due on Grocy's stand-in date for "never"
        if not next_exec or next_exec.startswith(NEVER_DATE):
            next_exec = "not scheduled"
        lines.append(f"  [{entry.get('chore_id')}] {_chore_name(entry)} — next: {next_exec}")

    return "\n".join(lines)


async def chore_overdue(client: GrocyClient) -> str:
    """Return chores that are overdue (next execution time is in the past)."""
    chores = await client.get_chores()
    now = await client.get_local_time()

    overdue = []
    for entry in chores:
        next_exec_str = entry.get("next_estimated_execution_time")
        next_exec = parse_datetime(next_exec_str)
        if next_exec and next_exec < now:
            overdue.append((_chore_name(entry), next_exec_str))

    if not overdue:
        return "No overdue chores."

    lines = ["Overdue chores:"]
    for name, next_exec in overdue:
        lines.append(f"  {name} — was due: {next_exec}")

    return "\n".join(lines)


async def chore_execute(
    client: GrocyClient, chore: str, done_by: int | None = None, tracked_time: str | None = None
) -> str:
    """Execute (mark as done) a chore, at `tracked_time` or now.

    `tracked_time` is a date (`YYYY-MM-DD`), which Grocy takes for a chore, or a date and time
    as `grocy_time_input` takes it. A chore that Grocy tracks by date only keeps the day.

    Grocy records the execution before it consumes the product a chore may have and assigns the
    next one, and keeps the record when one of these fails. The error then says that the chore was
    recorded, so that nobody executes it a second time. The lock keeps an overlapping execution
    from being taken for this one; it covers this server process only.

    Grocy itself refuses a `done_by` that no user has, without the permission USERS_READ, but
    takes 0 for the key's own user; so 0 and below are refused here.

    Raises:
        GrocyNotFoundError: No user has the ID `done_by`.
    """
    if done_by is not None and done_by < 1:
        raise unknown_user_error(done_by)
    if tracked_time is not None:
        text = tracked_time.strip()
        if is_iso_date(text):
            tracked_time = text
        else:
            try:
                tracked_time = await grocy_time_input(client, text, "tracked_time")
            except GrocyValidationError as error:
                raise GrocyValidationError(
                    f"{error} A date such as '2026-12-19' is taken too."
                ) from None
    chore_id = await resolve_chore(client, chore)
    async with keyed_lock(_chore_locks, chore_id):
        execution = ("chores_log", f"chore_id={chore_id}")
        before = await newest_id(client, *execution)
        try:
            await client.execute_chore(chore_id, done_by, tracked_time)
        except (GrocyValidationError, GrocyServerError) as error:
            # Grocy checks the user before it records anything
            if done_by is not None and "User does not exist" in str(error):
                raise unknown_user_error(done_by) from error
            try:
                recorded = await newest_id(client, *execution) != before
            except GrocyError:
                raise type(error)(
                    f"{error} Whether Grocy recorded chore '{chore}' as done all the same could "
                    "not be checked; see chore_list before trying again."
                ) from error
            if recorded:
                raise type(error)(
                    f"Chore '{chore}' was recorded as done, but Grocy then failed: {error} Do not "
                    "execute it again. If it consumes a product, check in stock_journal whether "
                    "that was booked; chore_undo takes the execution back, but not the stock."
                ) from error
            raise
    at = f" at {tracked_time}" if tracked_time is not None else ""
    return f"Chore '{chore}' executed{at}."


async def chore_undo(client: GrocyClient, chore: str) -> str:
    """Undo the most recent execution of a chore.

    Grocy saves the undo before it assigns the next execution. When that fails, the error says
    that the undo was saved, as trying again would undo the execution before it as well.
    """
    chore_id = await resolve_chore(client, chore)
    # Grocy keeps undone executions in its log and refuses to undo one twice
    executions = [
        e for e in await client.get_chore_executions(chore_id) if not int(e.get("undone") or 0)
    ]

    if not executions:
        return f"No executions found for chore '{chore}'."

    # Find the most recent execution by id (highest id = most recent)
    most_recent = max(executions, key=lambda e: e.get("id", 0))
    try:
        await client.undo_chore_execution(most_recent["id"])
    except (GrocyValidationError, GrocyServerError) as error:
        try:
            left = await client.get_chore_executions(chore_id)
        except GrocyError:
            raise type(error)(
                f"{error} Whether execution {most_recent['id']} of chore '{chore}' was undone all "
                "the same could not be checked; see chore_list before trying again."
            ) from error
        if any(e["id"] == most_recent["id"] and int(e.get("undone") or 0) for e in left):
            raise type(error)(
                f"Execution {most_recent['id']} of chore '{chore}' was undone, but Grocy then "
                f"failed: {error} Trying again would undo the execution before it."
            ) from error
        raise
    return f"Undone most recent execution (ID {most_recent['id']}) of chore '{chore}'."


CHORE_PERIOD_TYPES = ("manually", "hourly", "daily", "weekly", "monthly", "yearly", "adaptive")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


async def chore_create(
    client: GrocyClient,
    name: str,
    period_type: str = "manually",
    period_interval: int = 1,
    weekdays: list[str] | None = None,
    day_of_month: int | None = None,
    start_date: str | None = None,
    description: str = "",
) -> str:
    """Create a new chore.

    Args:
        client: Grocy client.
        name: Chore name.
        period_type: One of `CHORE_PERIOD_TYPES`; "manually" has no schedule.
        period_interval: Every how many hours, days, weeks, months or years.
        weekdays: English day names, required for "weekly".
        day_of_month: 1 to 31, required for "monthly".
        start_date: First due date as YYYY-MM-DD; without it Grocy uses its own current time.
        description: Optional description.
    """
    if period_type not in CHORE_PERIOD_TYPES:
        raise GrocyValidationError(f"period_type must be one of: {', '.join(CHORE_PERIOD_TYPES)}.")
    if period_interval < 1:
        raise GrocyValidationError("period_interval must be at least 1.")
    days = [day.strip().lower() for day in weekdays or []]
    if unknown := [day for day in days if day not in _WEEKDAYS]:
        raise GrocyValidationError(f"Unknown weekday(s): {', '.join(unknown)}.")
    if (period_type == "weekly") != bool(days):
        raise GrocyValidationError("weekdays is required for weekly chores, and only for those.")
    if (period_type == "monthly") != (day_of_month is not None):
        raise GrocyValidationError(
            "day_of_month is required for monthly chores, and only for those."
        )
    if day_of_month is not None and not 1 <= day_of_month <= 31:
        raise GrocyValidationError("day_of_month must be between 1 and 31.")
    if start_date is not None and not is_iso_date(start_date):
        raise GrocyValidationError("start_date must be formatted as YYYY-MM-DD.")

    data: dict[str, object] = {
        "name": name,
        "period_type": period_type,
        "period_interval": period_interval,
        # Day-based chores are due by the end of a day, as in Grocy's own form
        "track_date_only": int(period_type in ("daily", "weekly", "monthly", "yearly")),
        "assignment_type": "no-assignment",
    }
    # Without a start date, a Grocy trigger sets it to Grocy's own current local time
    if start_date is not None:
        data["start_date"] = f"{start_date} 00:00:00"
    if days:
        data["period_config"] = ",".join(days)
    if day_of_month is not None:
        data["period_days"] = day_of_month
    if description:
        data["description"] = description
    chore_id = await client.create_object("chores", data)
    return f"Chore '{name}' created (ID {chore_id})."
