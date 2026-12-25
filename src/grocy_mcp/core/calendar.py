"""Calendar-oriented read models for Grocy planning surfaces."""

from __future__ import annotations

from datetime import UTC, datetime

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.meal_plan import with_meal_names
from grocy_mcp.core.utils import format_next_time, parse_datetime, require_dates


def _in_window(value: str | None, start_date: str | None, end_date: str | None) -> bool:
    """Whether a date or time of Grocy's is in the window; without a date, only in an open one."""
    if not (start_date or end_date):
        return True
    when = parse_datetime(str(value or "")[:10])
    if when is None:
        return False
    day = when.date().isoformat()
    return (start_date or day) <= day <= (end_date or day)


async def calendar_summary_data(
    client: GrocyClient,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """Return a combined planning summary across chores, batteries, tasks, and meal plan."""
    require_dates(start_date=start_date or None, end_date=end_date or None)
    now = datetime.now(tz=UTC)
    open_tasks = await client.get_tasks()
    chores = await client.get_chores()
    batteries = await client.get_batteries()
    meal_plan_entries = await client.get_objects("meal_plan")

    def in_window(rows: list[dict], field: str) -> list[dict]:
        return [row for row in rows if _in_window(row.get(field), start_date, end_date)]

    return {
        "window": {"from": start_date, "to": end_date},
        "generated_at": now.isoformat(),
        "tasks": in_window(open_tasks, "due_date"),
        "chores": in_window(chores, "next_estimated_execution_time"),
        "batteries": in_window(batteries, "next_estimated_charge_time"),
        "meal_plan": await with_meal_names(client, in_window(meal_plan_entries, "day")),
    }


async def calendar_summary(
    client: GrocyClient,
    start_date: str | None = None,
    end_date: str | None = None,
) -> str:
    """Return a human-readable planning summary."""
    data = await calendar_summary_data(client, start_date, end_date)
    lines = ["Calendar summary:"]
    if start_date or end_date:
        lines.append(f"  window: {start_date or 'open'} -> {end_date or 'open'}")
    lines.append(f"  open tasks: {len(data['tasks'])}")
    lines.append(f"  chores in window: {len(data['chores'])}")
    lines.append(f"  batteries in window: {len(data['batteries'])}")
    lines.append(f"  meal plan entries: {len(data['meal_plan'])}")

    if data["tasks"]:
        lines.append("Tasks:")
        for task in data["tasks"][:5]:
            assignee = (task.get("assigned_to_user") or {}).get("display_name")
            suffix = f" — assigned to {assignee}" if assignee else ""
            due = f" — due {task['due_date']}" if task.get("due_date") else ""
            lines.append(f"  [{task.get('id')}] {task.get('name')}{due}{suffix}")

    if data["chores"]:
        lines.append("Chores:")
        for chore in data["chores"][:5]:
            chore_name = chore.get("chore_name") or (chore.get("chore") or {}).get("name")
            assignee = (chore.get("next_execution_assigned_user") or {}).get("display_name")
            suffix = f" — assigned to {assignee}" if assignee else ""
            next_exec = format_next_time(chore.get("next_estimated_execution_time"))
            lines.append(f"  [{chore.get('chore_id')}] {chore_name} — next {next_exec}{suffix}")

    if data["batteries"]:
        lines.append("Batteries:")
        for battery in data["batteries"][:5]:
            name = (battery.get("battery") or {}).get("name") or "Battery"
            next_charge = format_next_time(battery.get("next_estimated_charge_time"), "unknown")
            lines.append(f"  [{battery.get('battery_id')}] {name} — next charge {next_charge}")

    if data["meal_plan"]:
        lines.append("Meal plan:")
        for entry in sorted(data["meal_plan"], key=lambda row: row.get("day", ""))[:5]:
            label = (
                entry.get("recipe_name")
                or entry.get("product_name")
                or entry.get("note")
                or "entry"
            )
            lines.append(f"  [{entry.get('id')}] {entry.get('day')} — {label}")

    return "\n".join(lines)


async def calendar_ical(client: GrocyClient) -> str:
    """Return the raw iCal export."""
    return await client.get_calendar_ical()


async def calendar_sharing_link(client: GrocyClient) -> str:
    """Return the public iCal sharing link."""
    data = await client.get_calendar_sharing_link()
    return f"Calendar sharing link: {data.get('url', 'unavailable')}"
