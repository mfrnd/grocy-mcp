"""Tests for descriptions in plain text, Markdown and HTML."""

import pytest

from grocy_mcp.core.descriptions import (
    description_excerpt,
    description_from_grocy,
    description_to_grocy,
    list_description,
    list_lines,
    plain_text,
    with_description,
)
from grocy_mcp.exceptions import GrocyValidationError

# What Grocy's editor writes: its toolbar has bold, underline, colour, lists, tables, links,
# pictures and videos.
EDITOR_HTML = (
    '<p><b>Serves 4.</b> Use <u>fresh</u> <span style="color:red">basil</span> &amp; salt.</p>'
    '<ul><li>Boil water</li><li>Add <a href="https://x.example/p">pasta</a></li></ul>'
    '<p style="text-align:center"><img class="img-fluid" src="https://x.example/i.jpg"></p>'
    "<table><tbody><tr><td>Step</td><td>Min</td></tr><tr><td>Boil</td><td>10</td></tr>"
    '</tbody></table><div class="embed-responsive"><p>'
    '<iframe src="//www.youtube.com/embed/abc" class="note-video-clip"></iframe></p></div>'
    "<p>Line one<br>Line two</p>"
)


def test_markdown_keeps_what_markdown_can_say():
    assert description_from_grocy(EDITOR_HTML, "markdown").splitlines() == [
        "**Serves 4.** Use fresh basil & salt.",
        "",
        "- Boil water",
        "- Add [pasta](https://x.example/p)",
        "",
        "![](https://x.example/i.jpg)",
        "",
        "| Step | Min |",
        "| --- | --- |",
        "| Boil | 10 |",
        "",
        "[Video](https://www.youtube.com/embed/abc)",
        "",
        "Line one  ",
        "Line two",
    ]


def test_markdown_goes_back_to_html_grocy_shows():
    html = description_to_grocy(description_from_grocy(EDITOR_HTML, "markdown"), "markdown")

    assert "<strong>Serves 4.</strong>" in html
    assert '<li>Add <a href="https://x.example/p">pasta</a></li>' in html
    assert "<th>Step</th>" in html and "<td>Boil</td>" in html
    assert "Line one<br />" in html


def test_markdown_input_keeps_line_breaks_and_raw_html():
    assert description_to_grocy("**Mix**\nthen <u>fry</u>", "markdown") == (
        "<p><strong>Mix</strong><br />\nthen <u>fry</u></p>"
    )


def test_plain_input_is_escaped_with_its_paragraphs_and_line_breaks():
    assert description_to_grocy("a < b & c\nnext\n\nsecond", "plain") == (
        "<p>a &lt; b &amp; c<br>next</p><p>second</p>"
    )


def test_plain_text_keeps_paragraphs_list_items_and_table_cells_apart():
    assert plain_text(EDITOR_HTML).splitlines() == [
        "Serves 4. Use fresh basil & salt.",
        "- Boil water",
        "- Add pasta",
        "Step Min",
        "Boil 10",
        "Line one",
        "Line two",
    ]


@pytest.mark.parametrize("fmt", ["plain", "markdown"])
def test_text_without_tags_is_shown_as_stored(fmt):
    # written through the API as plain text: its line breaks are kept
    assert description_from_grocy("Mix\nFry ", fmt) == "Mix\nFry"


def test_html_passes_unchanged_both_ways():
    assert description_from_grocy(EDITOR_HTML, "html") == EDITOR_HTML
    assert description_to_grocy(EDITOR_HTML, "html") == EDITOR_HTML


@pytest.mark.parametrize("fmt", ["plain", "markdown"])
def test_an_empty_description_stays_empty(fmt):
    assert description_to_grocy(" \n", fmt) == ""


@pytest.mark.parametrize(
    ("length", "expected"),
    [(0, ""), (2, "ab"), (3, "abc"), (6, "abc..."), (9, "abcdefghi"), (100, "abcdefghi")],
)
def test_excerpt_is_at_most_the_length_asked_for(length, expected):
    assert description_excerpt("<p>abcdefghi</p>", length) == expected


def test_excerpt_length_cannot_be_negative():
    with pytest.raises(GrocyValidationError, match="cannot be negative"):
        description_excerpt("abc", -1)


def test_record_gets_its_description_converted_without_changing_grocys():
    record = {"id": 1, "description": "<p><b>Hi</b></p>"}

    assert with_description(record, "markdown") == {"id": 1, "description": "**Hi**"}
    assert with_description(record, None) is record
    assert record["description"] == "<p><b>Hi</b></p>"


def test_a_list_cuts_to_plain_text_and_shows_a_whole_description_in_its_format():
    html = "<ul><li><b>Mix</b> it</li></ul>" + "<p>" + "x" * 30 + "</p>"

    assert list_description(html, 11, "markdown") == "- Mix it..."
    assert list_description(html, "full", "markdown") == "- **Mix** it\n\n" + "x" * 30


def test_record_gets_a_list_description():
    record = {"id": 1, "description": "<p><b>Hi</b> there</p>"}

    assert with_description(record, "markdown", 5) == {"id": 1, "description": "Hi..."}
    assert with_description(record, "markdown", "full") == {"id": 1, "description": "**Hi** there"}
    assert with_description(record, None, "full") == record


def test_whole_descriptions_are_indented_blocks_that_end_at_the_next_label():
    items = [("[1] Soup", "Boil\n\n---\nServe"), ("[2] Tea", ""), ("[3] Rice", "Cook")]

    assert list_lines(items, full=True) == [
        "  [1] Soup",
        "    Boil",
        "",
        "    ---",
        "    Serve",
        "",
        "  [2] Tea",
        "",
        "  [3] Rice",
        "    Cook",
    ]
    assert list_lines([("[3] Rice", "Cook"), ("[2] Tea", "")], full=False) == [
        "  [3] Rice — Cook",
        "  [2] Tea",
    ]
