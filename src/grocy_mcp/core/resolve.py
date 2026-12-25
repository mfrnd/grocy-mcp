"""Name-to-ID resolution for Grocy entities.

A name resolves only when it is an item's exact name, ignoring case, spacing and Unicode form, or
a numeric ID. Anything else is refused with the closest candidates, ranked the way
`discover_candidates` ranks them, so that no tool acts on a guess. The CLI's
`--best-match` takes the one candidate that holds the name as whole words or is the name
with a typo, and says which one it took.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from difflib import SequenceMatcher

from grocy_mcp.client import GrocyClient
from grocy_mcp.exceptions import GrocyResolveError

# The kinds of match, best first.
MATCH_KINDS = ("exact", "prefix", "word", "substring", "spelling")
CANDIDATES_SHOWN = 5
# How alike a name or a run of its words must be to count as a spelling of the query, and for
# `--best-match` to take it: short words spelt alike are often different things ("peas" and
# "Pears" are 0.89 alike), so a pick needs more.
_SPELLING_RATIO = 0.8
_PICKED_SPELLING_RATIO = 0.9

_SINGULAR = {
    "products": "product",
    "recipes": "recipe",
    "chores": "chore",
    "locations": "location",
    "quantity_units": "quantity unit",
    "product_groups": "product group",
    "shopping_locations": "store",
    "batteries": "battery",
    "equipment": "equipment item",
}
# Where the entity's name does not read as its plural
_PLURAL = {"shopping_locations": "stores", "equipment": "equipment items"}

# While set, a name with no exact match resolves to its single best candidate, and each pick is
# told to this function before the tool goes on. Only the CLI sets it, for one command.
_on_pick: ContextVar[Callable[[str], None] | None] = ContextVar("on_pick", default=None)


@contextmanager
def best_match(on_pick: Callable[[str], None]) -> Iterator[None]:
    """Resolve names to their single best candidate while in this block.

    `on_pick` gets a note per pick, such as `Using "Tomatoes" (40) for "tomatos".`, as the pick
    is made, before anything acts on it.
    """
    token = _on_pick.set(on_pick)
    try:
        yield
    finally:
        _on_pick.reset(token)


def is_numeric_id(text: str) -> bool:
    """True for plain ASCII digits. ``str.isdigit()`` is also true for characters such as
    ``'²'`` that ``int()`` cannot parse, which would crash instead of being looked up by name."""
    return text.isascii() and text.isdigit()


def name_key(text: str) -> str:
    """A name as it is compared: Unicode NFC, case-folded, spacing collapsed."""
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


@dataclass(frozen=True)
class Candidate:
    """An item whose name matches a query, with how it matches."""

    item: dict
    name: str
    kind: str
    similarity: float


def _match_kind(query: str, name: str) -> tuple[str, float] | None:
    similarity = SequenceMatcher(None, query, name).ratio()
    if name == query:
        return "exact", 1.0
    if name.startswith(query):
        return "prefix", similarity
    if re.search(r"(?<!\w)" + re.escape(query), name):
        return "word", similarity
    if query in name:
        return "substring", similarity
    width = len(query.split())
    words = name.split()
    spans = [" ".join(words[i : i + width]) for i in range(max(1, len(words) - width + 1))]
    closest = max(SequenceMatcher(None, query, span).ratio() for span in spans)
    closest = max(closest, similarity)
    if closest >= _SPELLING_RATIO:
        return "spelling", closest
    return None


def rank_candidates(
    items: list[dict], query: str, name_of: Callable[[dict], str] | None = None
) -> list[Candidate]:
    """The items whose name matches `query`, best first.

    An exact name comes first, then names that start with the query, names with a word that
    starts with it, names that hold it anywhere, and names spelt nearly like it (or with a run of
    words spelt nearly like it). Within a kind, the name closer to the query as a whole comes
    first.
    """
    key = name_key(query)
    if not key:
        return []
    found = []
    for item in items:
        name = (name_of(item) if name_of else item.get("name")) or ""
        match = _match_kind(key, name_key(str(name)))
        if match:
            found.append(Candidate(item, str(name), *match))
    found.sort(key=lambda c: (MATCH_KINDS.index(c.kind), -c.similarity, len(c.name), c.name))
    return found


def _typo_of(query: str, name: str) -> bool:
    """Whether `query` is `name` with a typo: the whole name very nearly alike, word for word.

    Each word is the same, or both are at least four letters long and nearly alike, and the
    numbers are the same, so that "tomatos" is "Tomatoes" but "peas" is not "Pears", "chiken" is
    not "Chicken soup", "Battery AAA" is not "Battery AA" and "Ibuprofen 400mg" is not
    "Ibuprofen 200mg".
    """
    if SequenceMatcher(None, query, name).ratio() < _PICKED_SPELLING_RATIO:
        return False
    if re.findall(r"\d+", query) != re.findall(r"\d+", name):
        return False
    pairs = list(zip(query.split(), name.split(), strict=False))
    if len(pairs) != len(query.split()) or len(pairs) != len(name.split()):
        return False
    return all(
        a == b
        or (min(len(a), len(b)) >= 4 and SequenceMatcher(None, a, b).ratio() >= _SPELLING_RATIO)
        for a, b in pairs
    )


def _pickable(candidate: Candidate, query: str) -> bool:
    """Whether `--best-match` may take this candidate.

    It holds the query as whole words ("milk" in "Whole milk", not in "Milkshake" or
    "Milk-chocolate", nor "tea" in "Steak"), or it is the query with a typo (`_typo_of`).
    """
    name = name_key(candidate.name)
    if _typo_of(query, name):
        return True
    whole_words = r"(?<![\w-])" + re.escape(query) + r"(?![\w-])"
    return candidate.kind != "spelling" and bool(re.search(whole_words, name))


def _plausible(candidate: Candidate, query: str) -> bool:
    """Whether a candidate could be what was meant, so that `--best-match` takes no other."""
    return _pickable(candidate, query) or candidate.similarity >= _SPELLING_RATIO


def _listed(candidates: list[Candidate]) -> str:
    return ", ".join(f"{c.name} ({c.item['id']})" for c in candidates[:CANDIDATES_SHOWN])


async def resolve_entity(
    client: GrocyClient,
    entity: str,
    name_or_id: str,
    name_field: str = "name",
    exact_only: bool = False,
) -> int:
    """The ID of the item with this exact name or numeric ID, or a refusal with candidates.

    An ID is not looked up: `resolve_item` also makes sure that it exists. With `exact_only`,
    `--best-match` does not apply.
    """
    query = name_or_id.strip()
    if is_numeric_id(query):
        return int(query)

    # Recipes: only the ones a person made, not those Grocy keeps for the meal plan.
    items = await client.get_recipes() if entity == "recipes" else await client.get_objects(entity)
    return _named_item(items, entity, query, name_field, exact_only)["id"]


async def resolve_item(client: GrocyClient, entity: str, name_or_id: str) -> dict:
    """The item with this exact name or numeric ID, which must exist.

    For the kinds of item a household has few of, such as locations: the refusal lists them all.
    """
    query = name_or_id.strip()
    items = await client.get_objects(entity)
    try:
        if not is_numeric_id(query):
            return _named_item(items, entity, query)
        for item in items:
            if item["id"] == int(query):
                return item
        raise GrocyResolveError(f"No {_SINGULAR.get(entity, entity)} has the ID {query}.")
    except GrocyResolveError as error:
        valid = ", ".join(f"{item.get('name')} ({item['id']})" for item in items) or "none"
        raise GrocyResolveError(f"{error} Valid values: {valid}.") from None


def _named_item(
    items: list[dict], entity: str, query: str, name_field: str = "name", exact_only: bool = False
) -> dict:
    """The one of `items` with this exact name, or a refusal with candidates."""
    singular = _SINGULAR.get(entity, entity)
    candidates = rank_candidates(items, query, lambda item: item.get(name_field) or "")

    exact = [c for c in candidates if c.kind == "exact"]
    # Names that differ only in case, spacing or Unicode form: the one stored as given wins.
    verbatim = [c for c in exact if c.name == query]
    if len(exact) == 1 or len(verbatim) == 1:
        return (exact[0] if len(exact) == 1 else verbatim[0]).item
    if exact:
        raise GrocyResolveError(
            f"{len(exact)} {_PLURAL.get(entity, entity.replace('_', ' '))} are named '{query}': "
            f"{_listed(exact)}. Give the ID."
        )
    if not candidates:
        raise GrocyResolveError(f"No {singular} is named '{query}', and no name is like it.")

    on_pick = None if exact_only else _on_pick.get()
    if on_pick is not None:
        key = name_key(query)
        plausible = [c for c in candidates if _plausible(c, key)]
        if len(plausible) == 1 and _pickable(plausible[0], key):
            chosen = plausible[0]
            on_pick(f'Using "{chosen.name}" ({chosen.item["id"]}) for "{query}".')
            return chosen.item
        if len(plausible) > 1:
            raise GrocyResolveError(
                f"No {singular} is named '{query}', and no single candidate is closest: "
                f"{_listed(plausible)}. Give the exact name or the ID."
            )
        raise GrocyResolveError(
            f"No {singular} is named '{query}', and no candidate is close enough to take: "
            f"{_listed(candidates)}. Give the exact name or the ID."
        )
    raise GrocyResolveError(
        f"No {singular} is named '{query}'. Closest: {_listed(candidates)}. "
        "Give the exact name or the ID."
    )


async def resolve_product(client: GrocyClient, name_or_id: str, exact_only: bool = False) -> int:
    return await resolve_entity(client, "products", name_or_id, exact_only=exact_only)


async def resolve_recipe(client: GrocyClient, name_or_id: str) -> int:
    return await resolve_entity(client, "recipes", name_or_id)


async def resolve_chore(client: GrocyClient, name_or_id: str) -> int:
    return await resolve_entity(client, "chores", name_or_id)


async def resolve_location(client: GrocyClient, name_or_id: str) -> int:
    return await resolve_entity(client, "locations", name_or_id)


async def resolve_shopping_location(client: GrocyClient, name_or_id: str) -> int:
    return await resolve_entity(client, "shopping_locations", name_or_id)


async def resolve_battery(client: GrocyClient, name_or_id: str) -> int:
    return await resolve_entity(client, "batteries", name_or_id)


async def resolve_equipment(client: GrocyClient, name_or_id: str) -> int:
    return await resolve_entity(client, "equipment", name_or_id)
