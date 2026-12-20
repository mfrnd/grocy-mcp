"""Descriptions Grocy keeps as HTML, shown and written as plain text, Markdown or HTML.

Grocy's editor writes the descriptions of products, recipes and equipment as HTML. The
conversion is best effort: Markdown has no underline, colour, font size or alignment, so those
become plain text, and an embedded video becomes a link. Only ``html`` keeps everything.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable
from html.parser import HTMLParser
from typing import Any, Literal

from markdown_it import MarkdownIt
from markdownify import MarkdownConverter

from grocy_mcp.exceptions import GrocyValidationError

DescriptionFormat = Literal["plain", "markdown", "html"]
# A list shows the start of each description, cut to a number of characters, or all of it.
DescriptionLength = int | Literal["full"]
LIST_DESCRIPTION_LENGTH = 100

# Text without any tag is not HTML, as when it was written through the API as plain text.
_TAG = re.compile(r"<[a-zA-Z/!]")
_ELLIPSIS = "..."


class _TextExtractor(HTMLParser):
    _BLOCKS = frozenset({"br", "p", "div", "li", "tr", "ul", "ol", "table", "blockquote"})

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._BLOCKS or re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n- " if tag == "li" else "\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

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
    if len(text) <= limit:
        return text
    if limit <= len(_ELLIPSIS):
        return text[:limit]
    return text[: limit - len(_ELLIPSIS)].rstrip() + _ELLIPSIS


def description_excerpt(value: str | None, length: int = LIST_DESCRIPTION_LENGTH) -> str:
    """The start of a description as one line of plain text, at most `length` characters.

    A `length` of 0 leaves the description out.
    """
    if length < 0:
        raise GrocyValidationError("The description length cannot be negative.")
    return plain_text(value, length) if length else ""


def _absolute(url: str) -> str:
    return "https:" + url if url.startswith("//") else url


class _GrocyMarkdown(MarkdownConverter):
    """Markdown of Grocy's editor HTML, with embedded videos kept as links."""

    def convert_iframe(self, el: Any, text: str, parent_tags: set[str]) -> str:
        src = el.get("src")
        return f"\n\n[Video]({_absolute(src)})\n\n" if src else ""

    def convert_video(self, el: Any, text: str, parent_tags: set[str]) -> str:
        source = el if el.get("src") else el.find("source")
        src = source.get("src") if source else None
        return f"\n\n[Video]({_absolute(src)})\n\n" if src else ""


_TO_MARKDOWN = _GrocyMarkdown(heading_style="ATX", bullets="-", table_infer_header=True)
# Raw HTML passes through, so a Markdown description can still hold what Markdown cannot say;
# a single line break stays a line break, as it reads in the text.
_FROM_MARKDOWN = (
    MarkdownIt("commonmark", {"html": True, "breaks": True}).enable("table").enable("strikethrough")
)


def description_from_grocy(value: str | None, fmt: DescriptionFormat) -> str:
    """A description as Grocy stores it, in `fmt`."""
    value = value or ""
    if fmt == "html":
        return value
    if not _TAG.search(value):
        return value.strip()
    if fmt == "plain":
        return plain_text(value)
    return str(_TO_MARKDOWN.convert(value)).strip()


def description_to_grocy(value: str, fmt: DescriptionFormat) -> str:
    """A description given in `fmt`, as the HTML Grocy stores."""
    if fmt == "html":
        return value
    if not value.strip():
        return ""
    if fmt == "markdown":
        return _FROM_MARKDOWN.render(value).strip()
    paragraphs = re.split(r"\n\s*\n", value.strip())
    return "".join(
        "<p>" + "<br>".join(html.escape(line.strip()) for line in p.splitlines()) + "</p>"
        for p in paragraphs
    )


def list_description(value: str | None, length: DescriptionLength, fmt: DescriptionFormat) -> str:
    """A description as a list shows it.

    With a number of characters it is one line of plain text, as Markdown and HTML cut short
    would break; with "full" it is the whole description in `fmt`.
    """
    if length == "full":
        return description_from_grocy(value, fmt)
    return description_excerpt(value, length)


def with_description(
    record: dict,
    fmt: DescriptionFormat | None = None,
    length: DescriptionLength | None = None,
) -> dict:
    """A copy of a Grocy record with its description converted.

    The description is in `fmt`, or as a list shows it with `length`; without either, the
    record is returned as it is.
    """
    if "description" not in record or (length is None and fmt in (None, "html")):
        return record
    value = record["description"]
    if length is None:
        description = description_from_grocy(value, fmt or "html")
    else:
        description = list_description(value, length, fmt or "html")
    return {**record, "description": description}


def list_lines(items: Iterable[tuple[str, str]], full: bool) -> list[str]:
    """The lines of a text list of labels with descriptions.

    An excerpt follows its label on the same line. A whole description is a block under its
    label, indented by four spaces, so that it ends where the next label starts, whatever it
    holds; a blank line separates the items.
    """
    lines: list[str] = []
    for label, description in items:
        if not full:
            lines.append(f"  {label} — {description}" if description else f"  {label}")
            continue
        if lines:
            lines.append("")
        lines.append(f"  {label}")
        lines += [f"    {line}" if line.strip() else "" for line in description.splitlines()]
    return lines
