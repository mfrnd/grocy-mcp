"""Tests for name-to-ID resolution."""

from unittest.mock import AsyncMock

import pytest

from grocy_mcp.core.resolve import (
    best_match,
    is_numeric_id,
    rank_candidates,
    resolve_entity,
    resolve_product,
    resolve_recipe,
    resolve_shopping_location,
)
from grocy_mcp.exceptions import GrocyResolveError

PRODUCTS = [
    {"id": 12, "name": "Cream cheese"},
    {"id": 27, "name": "Ice cream"},
    {"id": 31, "name": "Sour cream"},
    {"id": 40, "name": "Tomatoes"},
    {"id": 41, "name": "Bread"},
]


@pytest.fixture
def client():
    client = AsyncMock()
    client.get_objects.return_value = PRODUCTS
    return client


async def test_an_id_needs_no_lookup(client):
    assert await resolve_entity(client, "products", " 4 ") == 4
    assert await resolve_entity(client, "products", "0") == 0
    client.get_objects.assert_not_called()


@pytest.mark.parametrize("name", ["Ice cream", "ice CREAM", "  Ice   cream "])
async def test_an_exact_name_ignores_case_and_spacing(client, name):
    assert await resolve_product(client, name) == 27


async def test_an_exact_name_ignores_the_unicode_form():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 5, "name": "Pâté"}]

    assert await resolve_product(client, "Pâté") == 5


async def test_a_partial_name_is_refused_with_the_closest_candidates(client):
    with pytest.raises(GrocyResolveError) as error:
        await resolve_product(client, "cream")

    assert str(error.value) == (
        "No product is named 'cream'. Closest: Cream cheese (12), Ice cream (27), "
        "Sour cream (31). Give the exact name or the ID."
    )


async def test_a_name_like_none_is_refused_without_candidates(client):
    with pytest.raises(GrocyResolveError, match="no name is like it"):
        await resolve_product(client, "Cheddar")


async def test_names_differing_only_in_case_are_ambiguous_unless_given_as_stored():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Milk"},
        {"id": 5, "name": "milk"},
        {"id": 7, "name": "Milk "},
    ]

    assert await resolve_product(client, "milk") == 5
    assert await resolve_product(client, " Milk") == 1
    with pytest.raises(GrocyResolveError, match=r"3 products are named 'MILK': Milk \(1\)"):
        await resolve_product(client, "MILK")


async def test_stores_of_one_name_are_named_as_stores():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 1, "name": "Market"}, {"id": 2, "name": "market"}]

    with pytest.raises(GrocyResolveError, match=r"2 stores are named 'MARKET'"):
        await resolve_shopping_location(client, "MARKET")


async def test_recipes_leave_out_the_meal_plans_hidden_ones():
    client = AsyncMock()
    client.get_recipes.return_value = [{"id": 3, "name": "Soup"}]

    assert await resolve_recipe(client, "soup") == 3
    client.get_objects.assert_not_called()


async def test_a_custom_name_field_is_compared():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 1, "display_name": "Morning"}]

    assert await resolve_entity(client, "routines", "morning", name_field="display_name") == 1


def test_non_ascii_digits_are_not_ids():
    assert is_numeric_id("42") and not is_numeric_id("²") and not is_numeric_id("")
    assert not is_numeric_id("٣") and not is_numeric_id("4 2")


def test_candidates_are_ranked_by_how_they_match():
    ranked = rank_candidates(
        PRODUCTS + [{"id": 50, "name": "Creamery"}, {"id": 51, "name": "Icecream"}], "cream"
    )

    assert [(c.name, c.kind) for c in ranked] == [
        ("Creamery", "prefix"),
        ("Cream cheese", "prefix"),
        ("Ice cream", "word"),
        ("Sour cream", "word"),
        ("Icecream", "substring"),
    ]


def test_a_misspelt_name_or_word_is_a_candidate():
    items = [{"id": 1, "name": "Tomatoes"}, {"id": 2, "name": "Cherry tomatoes"}]

    assert [(c.name, c.kind) for c in rank_candidates(items, "tomatos")] == [
        ("Tomatoes", "spelling"),
        ("Cherry tomatoes", "spelling"),
    ]
    assert rank_candidates(items, "potato") == []


async def test_best_match_takes_the_single_best_candidate_and_says_so(client):
    picks: list[str] = []

    with best_match(picks.append):
        assert await resolve_product(client, "tomatos") == 40
        assert await resolve_product(client, "Bread") == 41

    assert picks == ['Using "Tomatoes" (40) for "tomatos".']


async def test_best_match_refuses_when_the_best_kind_has_more_than_one():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 27, "name": "Ice cream"},
        {"id": 31, "name": "Sour cream"},
    ]
    picks: list[str] = []

    with best_match(picks.append), pytest.raises(GrocyResolveError) as error:
        await resolve_product(client, "cream")

    assert "no single candidate is closest: Ice cream (27), Sour cream (31)." in str(error.value)
    assert picks == []


@pytest.mark.parametrize(
    ("names", "query"),
    [
        (["Pears"], "peas"),  # 0.89 alike, but a different thing
        (["Steak"], "tea"),  # inside a word
        (["Milkshake"], "milk"),  # a longer word
        (["Milk-chocolate"], "milk"),  # a hyphen joins the words
        (["Ibuprofen 200mg"], "Ibuprofen 400mg"),  # another number
        (["Battery AA"], "Battery AAA"),  # another short code
        (["Chicken soup"], "chiken"),  # a typo of one word of a longer name
    ],
)
async def test_best_match_takes_nothing_that_is_not_close_enough(names, query):
    client = AsyncMock()
    client.get_objects.return_value = [{"id": i, "name": n} for i, n in enumerate(names, 1)]

    with best_match(print), pytest.raises(GrocyResolveError, match="no candidate is close enough"):
        await resolve_product(client, query)


async def test_best_match_takes_whole_words_over_a_longer_word():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Milkshake"},
        {"id": 2, "name": "Whole milk"},
    ]
    picks: list[str] = []

    with best_match(picks.append):
        assert await resolve_product(client, "milk") == 2

    assert picks == ['Using "Whole milk" (2) for "milk".']


async def test_without_best_match_nothing_is_picked(client):
    with best_match(print):
        pass

    with pytest.raises(GrocyResolveError):
        await resolve_product(client, "tomatos")


async def test_best_match_takes_a_close_typo_of_any_kind():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 40, "name": "Tomatoes"}]

    with best_match(print):
        assert await resolve_product(client, "tomatoe") == 40  # a prefix, 0.93 alike


async def test_best_match_takes_nothing_when_another_candidate_is_close_too():
    # "Tomato sauce" holds "tomato" as a word, but "Tomatoes" may be what was meant
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 40, "name": "Tomatoes"},
        {"id": 44, "name": "Tomato sauce"},
    ]

    with best_match(print), pytest.raises(GrocyResolveError, match="no single candidate"):
        await resolve_product(client, "tomato")
