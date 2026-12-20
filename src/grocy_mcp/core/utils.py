"""Shared utility functions for Grocy core modules."""

from __future__ import annotations

import re
from datetime import date, datetime
from html.parser import HTMLParser
from typing import Any

from grocy_mcp.client import GROCY_TIME_FORMAT, GrocyClient
from grocy_mcp.exceptions import GrocyValidationError

_DATETIME_FORMATS = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d",
]


def parse_datetime(value: str | None) -> datetime | None:
    """Parse a datetime string from Grocy, returning None if unparseable.

    Grocy writes its times without a time zone, as the wall-clock time where it runs. The result
    has no time zone either and is compared with `GrocyClient.get_local_time()`, never with this
    machine's clock.
    """
    if not value:
        return None
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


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


NEVER_DATE = "2999-12-31"  # Grocy's stand-in for "never due"


def format_due_date(value: object) -> str:
    """Date part of a Grocy due date; its far-future placeholder and empty values in words."""
    text = str(value or "")[:10]
    if not text:
        return "unknown"
    return "never" if text == NEVER_DATE else text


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


class _TextExtractor(HTMLParser):
    _BLOCKS = frozenset({"br", "p", "div", "li", "tr", "ul", "ol", "table", "blockquote"})

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._BLOCKS or re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n- " if tag == "li" else "\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BLOCKS or re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def plain_text(value: str | None, limit: int | None = None) -> str:
    """Text of a description Grocy stores as HTML; with `limit` one line, cut to that length."""
    parser = _TextExtractor()
    parser.feed(value or "")
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    text = "\n".join(line for line in lines if line)
    if limit is None:
        return text
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "..."


def zero_rows_note(hidden: int) -> str:
    """Line that tells the reader float-noise rows were left out."""
    return f"({hidden} zero-amount row{'' if hidden == 1 else 's'} hidden)"
