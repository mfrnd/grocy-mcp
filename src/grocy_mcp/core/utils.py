"""Shared utility functions for Grocy core modules."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Any

from pydantic import BeforeValidator, WithJsonSchema

from grocy_mcp.client import GROCY_TIME_FORMAT, GrocyClient
from grocy_mcp.exceptions import GrocyValidationError


def id_as_text(value: object) -> object:
    """A JSON number given for a name or ID, as the digits that name the ID.

    A whole number counts, also as a float such as `5.0`, which JSON Schema calls an integer
    too; `true` and `false` are left as they are, to be refused.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return value


# A name or an ID, as a tool parameter or a workflow field: an agent that has read an ID as a
# number may send it as one, and it means the same as its digits.
NameOrId = Annotated[
    str,
    BeforeValidator(id_as_text),
    WithJsonSchema({"type": ["string", "integer"]}),
]

NEVER_DATE = "2999-12-31"  # Grocy's stand-in for "never due"

_DATETIME_FORMATS = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
]


def parse_datetime(value: str | None) -> datetime | None:
    """Parse a datetime string from Grocy, returning None if unparseable or "never".

    Grocy writes its times without a time zone, as the wall-clock time where it runs. The result
    has no time zone either and is compared with `GrocyClient.get_local_time()`, never with this
    machine's clock.
    """
    if not value or value.startswith(NEVER_DATE):
        return None
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def is_truthy_value(value: Any) -> bool:
    """Return True for checkbox-style userfield values such as 1, "1" or "true"."""
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return bool(value)


def is_reference_set(item_id: Any) -> bool:
    """Whether a reference field of Grocy's names an item: unset is null, or 0 in old rows."""
    return item_id not in (None, "", 0, "0")


def is_iso_date(value: str) -> bool:
    """Return True only for strict ``YYYY-MM-DD`` dates (not compact or week-date forms)."""
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def require_dates(**values: str | None) -> None:
    """Refuse every given value that is not a `YYYY-MM-DD` date, naming its parameter."""
    for field, value in values.items():
        if value is not None and not is_iso_date(value):
            raise GrocyValidationError(f"{field} must be formatted as YYYY-MM-DD.")


_TIME_INPUT = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?"
)


async def grocy_time_input(client: GrocyClient, value: str, field: str) -> str:
    """A time given to a tool, in the one form Grocy takes: `YYYY-MM-DD HH:MM:SS`, its local time.

    Grocy records the current time instead of any other form, without an error, so every other
    form is converted or refused here. A time without an offset is Grocy's local time; one with
    `Z` or an offset is converted to it by the rules of Grocy's time zone.
    """
    text = value.strip()
    when = None
    if _TIME_INPUT.fullmatch(text):
        try:
            when = datetime.fromisoformat(text)
        except ValueError:  # a month 13 or an hour 25 passes the pattern
            pass
    if when is None:
        raise GrocyValidationError(
            f"{field} must be a date and time such as '2026-12-20 18:00' in Grocy's local time, "
            "or one with Z or an offset such as '2026-12-20T17:00:00Z', which is converted to "
            "Grocy's local time."
        )
    if when.tzinfo is not None:
        when = when.astimezone(await client.get_time_zone()).replace(tzinfo=None)
    return when.strftime(GROCY_TIME_FORMAT)


def format_due_date(value: object) -> str:
    """Date part of a Grocy due date; its far-future placeholder and empty values in words."""
    text = str(value or "")[:10]
    if not text:
        return "unknown"
    return "never" if text == NEVER_DATE else text


def format_next_time(value: object, empty: str = "not scheduled") -> str:
    """When a chore or battery is due next, as Grocy gives it; without a schedule, in words.

    `empty` is what no date at all means: a chore without a schedule, or a battery never charged.
    """
    text = str(value or "")
    return "not scheduled" if text.startswith(NEVER_DATE) else text or empty


AMOUNT_DECIMALS = 6


def tidy_amount(value: Any) -> float | None:
    """Round an amount to remove float noise (e.g. 1.0000000000000007); None if not a number."""
    try:
        return round(float(value), AMOUNT_DECIMALS) + 0.0
    except (TypeError, ValueError):
        return None


def format_amount(value: float) -> str:
    """Format with up to six decimals and no trailing zeros (``g`` would cut significant digits).

    Rounds first, so float residue of either sign (``-2.2e-16``) shows as ``0``, never ``-0``.
    """
    value = round(float(value), AMOUNT_DECIMALS) + 0.0
    return f"{value:.{AMOUNT_DECIMALS}f}".rstrip("0").rstrip(".")


def zero_rows_note(hidden: int) -> str:
    """Line that tells the reader float-noise rows were left out."""
    return f"({hidden} zero-amount row{'' if hidden == 1 else 's'} hidden)"


async def newest_id(client: GrocyClient, entity: str, condition: str) -> object:
    """ID of the newest record of an entity that meets a condition, None without one.

    Read before a write and again after its error, it tells whether Grocy recorded the write.
    """
    newest = await client.get_objects(entity, condition, order="id:desc", limit=1)
    return newest[0].get("id") if newest else None
