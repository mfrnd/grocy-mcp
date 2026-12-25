"""Tests for bulk product reads."""

import asyncio
import json
import unicodedata
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from grocy_mcp.core.products import product_list_data
from grocy_mcp.exceptions import GrocyResolveError, GrocyValidationError


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Milk", "userfields": {"bilkatogo_ids": "111,222", "mealieId": "m1"}},
        {"id": 2, "name": "Salt", "userfields": {"bilkatogo_ids": "", "ai_notes": "x"}},
        {"id": 3, "name": "Rice", "userfields": None},
    ]
    return client


async def test_returns_all_products_with_userfields_in_one_request(mock_client):
    result = await product_list_data(mock_client)
    assert len(result) == 3
    assert result[0]["userfields"]["bilkatogo_ids"] == "111,222"
    assert result[2]["userfields"] == {}
    mock_client.get_objects.assert_called_once_with("products")


async def test_where_userfield_set_keeps_only_non_empty(mock_client):
    result = await product_list_data(mock_client, userfields_set=["bilkatogo_ids"])
    assert [p["id"] for p in result] == [1]


async def test_fields_filter_returns_only_requested_keys(mock_client):
    result = await product_list_data(mock_client, fields=["id", "name", "userfields.bilkatogo_ids"])
    assert result[0] == {"id": 1, "name": "Milk", "userfields": {"bilkatogo_ids": "111,222"}}
    assert set(result[1]) == {"id", "name", "userfields"}


async def test_invalid_fields_rejected(mock_client):
    with pytest.raises(GrocyValidationError):
        await product_list_data(mock_client, fields=[""])


@pytest.fixture
def userfield_client():
    client = AsyncMock()
    client.get_objects.return_value = [
        {
            "id": 1,
            "name": "Beef",
            "userfields": {
                "bilkatogo_ids": "19753,41377,183283",
                "bilkatogo": "https://x/search?query=hakket%20oksek%C3%B8d",
                "ai_notes": "Freeze on arrival",
            },
        },
        {"id": 2, "name": "Skyr", "userfields": {"bilkatogo_ids": "19856, 84678"}},
        {
            "id": 3,
            "name": "Pork",
            "userfields": {"bilkatogo_ids": "119753", "ai_notes": "svinekød"},
        },
        {"id": 4, "name": "Plain", "userfields": None},
    ]
    return client


async def test_userfields_match_is_a_trimmed_token_not_a_substring(userfield_client):
    ids = lambda r: [p["id"] for p in r]
    assert ids(
        await product_list_data(userfield_client, userfields_match={"bilkatogo_ids": "19753"})
    ) == [1]
    assert ids(
        await product_list_data(userfield_client, userfields_match={"bilkatogo_ids": "84678"})
    ) == [2]
    assert ids(
        await product_list_data(userfield_client, userfields_match={"bilkatogo_ids": " 119753 "})
    ) == [3]
    assert (
        await product_list_data(userfield_client, userfields_match={"bilkatogo_ids": "9753"}) == []
    )


async def test_userfields_contains_matches_substring_and_url_decoded_text(userfield_client):
    ids = lambda r: [p["id"] for p in r]
    assert ids(
        await product_list_data(
            userfield_client, userfields_contains={"bilkatogo": "hakket oksekød"}
        )
    ) == [1]
    assert ids(
        await product_list_data(userfield_client, userfields_contains={"ai_notes": "FREEZE"})
    ) == [1]
    assert ids(
        await product_list_data(userfield_client, userfields_contains={"bilkatogo_ids": "9753"})
    ) == [1, 3]


async def test_userfield_filters_combine_and_validate(userfield_client):
    both = await product_list_data(
        userfield_client,
        userfields_match={"bilkatogo_ids": "19753"},
        userfields_contains={"ai_notes": "freeze"},
        fields=["id"],
    )
    assert both == [{"id": 1}]
    for bad in ({"bilkatogo_ids": ""}, {"": 5}, "x"):
        with pytest.raises(GrocyValidationError):
            await product_list_data(userfield_client, userfields_match=bad)


@pytest.fixture
def create_client():
    from grocy_mcp.core import products as products_module  # noqa: F401

    client = AsyncMock()

    async def get_objects(entity, query=None):
        return {
            "quantity_units": [{"id": 2, "name": "Piece"}, {"id": 3, "name": "Pack"}],
            "locations": [{"id": 2, "name": "Fridge"}, {"id": 4, "name": "Freezer"}],
            "product_groups": [{"id": 9, "name": "Dairy"}],
            "products": [
                {"id": 1, "name": "Minced beef, frozen 200g"},
                {"id": 2, "name": "Whole milk"},
            ],
        }[entity]

    client.get_objects.side_effect = get_objects
    client.create_object.return_value = 77
    return client


async def test_product_create_validates_and_creates_with_all_fields(create_client):
    from grocy_mcp.core.products import product_create_data

    result = await product_create_data(
        create_client,
        "  Skyr,   natural ",
        "pack",
        "Freezer",
        product_group="Dairy",
        default_best_before_days=14,
        min_stock_amount=2,
        userfields={"bilkatogo_ids": "19753", "high_churn": 1},
    )
    create_client.create_object.assert_called_once_with(
        "products",
        {
            "name": "Skyr, natural",
            "location_id": 4,
            "qu_id_stock": 3,
            "qu_id_purchase": 3,
            "qu_id_consume": 3,
            "qu_id_price": 3,
            "product_group_id": 9,
            "default_best_before_days": 14,
            "min_stock_amount": 2,
        },
    )
    create_client.update_userfields.assert_called_once_with(
        "products", 77, {"bilkatogo_ids": "19753", "high_churn": 1}
    )
    assert result == {
        "created": True,
        "product_id": 77,
        "name": "Skyr, natural",
        "stock_unit": "Pack",
        "location": "Freezer",
        "product_group": "Dairy",
        "userfields_set": ["bilkatogo_ids", "high_churn"],
    }


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        (
            {"stock_unit": "Litre", "location": "Fridge"},
            r"No quantity unit is named 'Litre'.*Piece \(2\), Pack \(3\)",
        ),
        (
            {"stock_unit": "Pack", "location": "Cellar"},
            r"No location is named 'Cellar'.*Fridge \(2\), Freezer \(4\)",
        ),
        (
            {"stock_unit": "Pack", "location": "2", "product_group": "Meat"},
            r"No product group is named 'Meat'.*Dairy \(9\)",
        ),
    ],
)
async def test_product_create_unknown_references_list_valid_values(create_client, kwargs, expected):
    from grocy_mcp.core.products import product_create_data

    with pytest.raises(GrocyResolveError, match=expected):
        await product_create_data(create_client, "New thing", **kwargs)
    create_client.create_object.assert_not_called()


@pytest.mark.parametrize(
    "name, reason",
    [
        ("frozen 200g Minced beef", "same name"),
        ("MINCED BEEF frozen 200G", "same name"),
        ("Milk whole", "same name"),
        ("Whole milks", "very similar"),
        ("Minced beaf frozen 200g", "very similar"),
    ],
)
async def test_product_create_flags_near_duplicates_and_force_overrides(
    create_client, name, reason
):
    from grocy_mcp.core.products import product_create_data

    result = await product_create_data(create_client, name, "Pack", "Fridge")
    assert result["created"] is False
    assert reason in result["duplicates"][0]["reason"]
    create_client.create_object.assert_not_called()

    forced = await product_create_data(create_client, name, "Pack", "Fridge", force=True)
    assert forced["created"] is True


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": "  "},
        {"name": "X", "min_stock_amount": -1},
        {"name": "X", "min_stock_amount": float("nan")},
        {"name": "X", "default_best_before_days": -5},
        {"name": "X", "userfields": ["a"]},
    ],
)
async def test_product_create_validates_inputs_before_any_request(create_client, kwargs):
    from grocy_mcp.core.products import product_create_data

    with pytest.raises(GrocyValidationError):
        await product_create_data(create_client, stock_unit="Pack", location="Fridge", **kwargs)
    create_client.get_objects.assert_not_called()
    create_client.create_object.assert_not_called()


async def test_userfield_contains_lowercases_after_url_decoding(userfield_client):
    from grocy_mcp.core.products import userfield_contains

    assert userfield_contains("https://x/?query=OKSEK%C3%98D", "oksekød")
    assert userfield_contains("https://x/?query=hakket%20OKSEK%C3%98D", "HAKKET oksekØd")
    assert userfield_contains("OKSEK%c3%98d", "oksekød")
    assert not userfield_contains("https://x/?query=mælk", "oksekød")
    assert userfield_contains("Pâté de campagne", unicodedata.normalize("NFD", "pâté"))

    userfield_client.get_objects.return_value = [
        {"id": 9, "name": "Beef", "userfields": {"bilkatogo": "https://x/?query=OKSEK%C3%98D"}}
    ]
    found = await product_list_data(userfield_client, userfields_contains={"bilkatogo": "oksekød"})
    assert [p["id"] for p in found] == [9]


@pytest.mark.parametrize(
    "name",
    ["Minced veef", "veef Minced", "MINCED BEEFF", "Mincd beef"],
)
async def test_product_create_flags_a_typo_wherever_it_sorts(name):
    from grocy_mcp.core.products import find_near_duplicates

    found = find_near_duplicates(name, [{"id": 1, "name": "Minced beef"}])
    assert [f["product_id"] for f in found] == [1]


@pytest.mark.parametrize(
    "name, existing",
    [
        ("Minced chicken", "Minced beef"),
        ("Beef", "Minced beef"),
        ("Milk", "Minced beef"),
        ("Minced beef stew", "Minced beef"),
        ("Milk chocolate", "Whole milk"),
    ],
)
async def test_product_create_does_not_flag_clearly_different_names(name, existing):
    from grocy_mcp.core.products import find_near_duplicates

    assert find_near_duplicates(name, [{"id": 1, "name": existing}]) == []


@pytest.mark.parametrize(
    "failure",
    ["GrocyNotFoundError", "GrocyServerError", "GrocyAuthError", "GrocyValidationError"],
)
async def test_product_create_keeps_the_new_id_when_the_userfield_request_fails(
    create_client, failure
):
    from grocy_mcp import exceptions
    from grocy_mcp.core.products import product_create_data

    create_client.update_userfields.side_effect = getattr(exceptions, failure)("boom")
    result = await product_create_data(
        create_client, "Butter", "Pack", "Fridge", userfields={"ai_notes": "x"}
    )
    assert result["created"] is True and result["product_id"] == 77
    assert "77" in result["warning"] and "entity_set_userfields" in result["warning"]
    assert "userfields_set" not in result


async def test_userfield_filters_treat_numeric_zero_as_a_value():
    from grocy_mcp.core.products import userfield_tokens

    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Zero", "userfields": {"code": 0}},
        {"id": 2, "name": "One", "userfields": {"code": 1}},
        {"id": 3, "name": "Unset", "userfields": {"code": None}},
        {"id": 4, "name": "Flag off", "userfields": {"code": False}},
    ]
    assert userfield_tokens(0) == ["0"] and userfield_tokens(None) == []
    matched = await product_list_data(client, userfields_match={"code": "0"})
    assert [p["id"] for p in matched] == [1]
    contained = await product_list_data(client, userfields_contains={"code": "0"})
    assert [p["id"] for p in contained] == [1]


@pytest.mark.parametrize(
    "name", ["Pepper, whole while", "Pepper, while whole", "while Pepper whole"]
)
async def test_duplicate_matching_does_not_depend_on_word_order(name):
    from grocy_mcp.core.products import find_near_duplicates

    found = find_near_duplicates(name, [{"id": 1, "name": "Pepper, whole white"}])
    assert [f["product_id"] for f in found] == [1]


async def test_an_id_wins_over_a_name_that_looks_like_it(create_client):
    from grocy_mcp.core.products import product_create_data

    async def get_objects(entity, query=None):
        return {
            "quantity_units": [{"id": 2, "name": "4"}, {"id": 4, "name": "Pack"}],
            "locations": [{"id": 2, "name": "4"}, {"id": 4, "name": "Freezer"}],
            "product_groups": [{"id": 3, "name": "7"}, {"id": 7, "name": "Dairy"}],
            "products": [],
        }[entity]

    create_client.get_objects.side_effect = get_objects
    result = await product_create_data(
        create_client, "New thing", stock_unit="4", location="4", product_group="7"
    )
    data = create_client.create_object.call_args.args[1]
    assert data["qu_id_stock"] == 4 and data["location_id"] == 4 and data["product_group_id"] == 7
    assert result["stock_unit"] == "Pack" and result["location"] == "Freezer"
    # a name still resolves when it is not also an ID
    await product_create_data(
        create_client, "Other", stock_unit="pack", location="freezer", force=True
    )
    assert create_client.create_object.call_args.args[1]["qu_id_stock"] == 4


async def test_product_create_takes_the_unit_stored_as_given_of_two_that_differ_in_case():
    from grocy_mcp.core.products import product_create_data

    client = AsyncMock()
    client.get_objects.side_effect = lambda entity: {
        "quantity_units": [{"id": 8, "name": "t"}, {"id": 9, "name": "T"}],
        "locations": [{"id": 2, "name": "Fridge"}],
        "products": [],
    }[entity]
    client.create_object.return_value = 77

    result = await product_create_data(client, "Vanilla", stock_unit="T", location="Fridge")

    assert result["stock_unit"] == "T"
    assert client.create_object.call_args.args[1]["qu_id_stock"] == 9


def test_word_matching_is_one_to_one():
    from grocy_mcp.core.products import _words_similar

    # both "whole" would pair with the single "whole"; "white" is too far from "whole" to stand in
    assert not _words_similar(["whole", "whole"], ["whole", "white"])
    assert _words_similar(["whole", "while"], ["white", "whole"])


def test_long_scrambled_names_with_typos_still_match():
    from grocy_mcp.core.products import _words_similar, find_near_duplicates

    original = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]
    scrambled = [
        "hotel",
        "golf",
        "foxtrot",
        "echoo",
        "delta",
        "charlie",
        "bravo",
        "alpha",
    ]  # one typo
    assert _words_similar(scrambled, original)
    assert _words_similar(original[::-1], original)

    existing = [{"id": 1, "name": "alpha bravo charlie delta echo foxtrot golf hotel india"}]
    assert find_near_duplicates("alpha bravo charlie delta echo foxtrot golf hotel indla", existing)
    assert not find_near_duplicates("one two three four five six seven eight nine", existing)


def test_unrelated_names_are_cheap_even_with_many_words():
    import time

    from grocy_mcp.core.products import _words_similar

    eight = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]
    unrelated = ["one", "two", "three", "four", "five", "six", "seven", "nine"]
    start = time.perf_counter()
    assert not any(_words_similar(unrelated, eight) for _ in range(2000))
    assert time.perf_counter() - start < 2.0  # a factorial search would need minutes

    # worst case for the search itself: every word resembles every word
    similar = ["aaaaa", "aaaab", "aaaac", "aaaad", "aaaae", "aaaaf", "aaaag", "aaaah"]
    start = time.perf_counter()
    assert _words_similar(similar, list(reversed(similar)))
    assert time.perf_counter() - start < 1.0


def test_names_beyond_the_dynamic_programme_limit_use_greedy_pairing():
    from grocy_mcp.core.products import _words_similar

    words = [f"word{chr(97 + i)}x" for i in range(17)]
    assert _words_similar(words, list(reversed(words)))
    assert not _words_similar(words, [f"zzz{i}" for i in range(17)])


@pytest.mark.parametrize("key", ["", "   "])
@pytest.mark.parametrize("filter_name", ["userfields_match", "userfields_contains"])
async def test_blank_userfield_names_are_rejected_in_both_filters(
    userfield_client, filter_name, key
):
    userfield_client.get_objects.reset_mock()
    with pytest.raises(GrocyValidationError, match="non-blank userfield names"):
        await product_list_data(userfield_client, **{filter_name: {key: "19753"}})
    userfield_client.get_objects.assert_not_called()


@pytest.mark.parametrize(
    "new_name, existing",
    [
        ("Organic ppeper", "Organic pepper"),
        ("Organic pepper", "Organic ppeper"),
        ("Tomaot sauce", "Tomato sauce"),
        ("Tomato sauce", "Tomaot sauce"),
    ],
)
def test_duplicate_detection_is_symmetric_for_transposed_letters(new_name, existing):
    from grocy_mcp.core.products import find_near_duplicates

    assert find_near_duplicates(new_name, [{"id": 1, "name": existing}])


@pytest.mark.parametrize("name", ["🥛", "  🥛 ", "!!!", "  ??  "])
def test_symbol_only_names_are_compared_by_their_full_text(name):
    from grocy_mcp.core.products import find_near_duplicates

    existing = [{"id": 1, "name": name.strip()}]
    assert [f["product_id"] for f in find_near_duplicates(name, existing)] == [1]


def test_different_symbol_only_names_are_not_duplicates():
    from grocy_mcp.core.products import find_near_duplicates

    assert find_near_duplicates("🥛", [{"id": 1, "name": "🍞"}, {"id": 2, "name": "Milk"}]) == []
    assert find_near_duplicates("Milk", [{"id": 1, "name": "🥛"}]) == []


async def test_product_create_does_not_create_a_second_emoji_only_product(create_client):
    from grocy_mcp.core.products import product_create_data

    async def get_objects(entity, query=None):
        return {
            "quantity_units": [{"id": 3, "name": "Pack"}],
            "locations": [{"id": 2, "name": "Fridge"}],
            "product_groups": [],
            "products": [{"id": 5, "name": "🥛"}],
        }[entity]

    create_client.get_objects.side_effect = get_objects
    result = await product_create_data(create_client, "🥛", "Pack", "Fridge")
    assert result["created"] is False and result["duplicates"][0]["product_id"] == 5
    create_client.create_object.assert_not_called()
    forced = await product_create_data(create_client, "🥛", "Pack", "Fridge", force=True)
    assert forced["created"] is True


@pytest.mark.parametrize(
    "new_name, existing",
    [
        ("Pa\u0302te\u0301", "Pâté"),  # decomposed request, composed existing
        ("Pâté", "Pa\u0302te\u0301"),  # composed request, decomposed existing
        ("Cre\u0300me bru\u0302le\u0301e", "Crème brûlée"),
        ("Å", "A\u030a"),  # symbol-free single-letter names too
    ],
)
def test_canonically_equivalent_names_are_duplicates(new_name, existing):
    from grocy_mcp.core.products import find_near_duplicates

    found = find_near_duplicates(new_name, [{"id": 1, "name": existing}])
    assert [f["product_id"] for f in found] == [1]
    assert "same name" in found[0]["reason"]


def test_unrelated_accented_names_are_still_different():
    from grocy_mcp.core.products import find_near_duplicates

    assert find_near_duplicates("Rød", [{"id": 1, "name": "Mælk"}]) == []


async def test_product_create_stores_the_composed_form(create_client):
    from grocy_mcp.core.products import product_create_data

    await product_create_data(create_client, "Cre\u0300me", "Pack", "Fridge")
    assert create_client.create_object.call_args.args[1]["name"] == "Crème"


class _SharedCatalog:
    """One Grocy: a created product only shows up in later reads (like the real catalog)."""

    def __init__(self, instance="http://grocy-a/api"):
        self.instance = instance
        self.products: list[dict] = []
        self.created: list[str] = []

    async def get_objects(self, entity, query=None):
        await asyncio.sleep(0.01)
        return {
            "quantity_units": [{"id": 3, "name": "Pack"}],
            "locations": [{"id": 2, "name": "Fridge"}],
            "product_groups": [],
            "products": list(self.products),
        }[entity]

    async def create_object(self, entity, data):
        await asyncio.sleep(0.01)
        self.products.append({"id": len(self.products) + 1, "name": data["name"]})
        self.created.append(data["name"])
        return str(len(self.products))

    async def update_userfields(self, *args):
        return None


async def test_concurrent_creates_of_duplicate_names_create_only_one_product():
    from grocy_mcp.core.products import product_create_data

    grocy = _SharedCatalog()
    first, second = await asyncio.gather(
        product_create_data(grocy, "Butter salted", "Pack", "Fridge"),
        product_create_data(grocy, "salted Butter", "Pack", "Fridge"),
    )
    assert grocy.created == ["Butter salted"]
    assert [first["created"], second["created"]] == [True, False]
    assert second["duplicates"][0]["name"] == "Butter salted"


async def test_force_still_creates_a_concurrent_duplicate():
    from grocy_mcp.core.products import product_create_data

    grocy = _SharedCatalog()
    await asyncio.gather(
        product_create_data(grocy, "Butter salted", "Pack", "Fridge"),
        product_create_data(grocy, "salted Butter", "Pack", "Fridge", force=True),
    )
    assert sorted(grocy.created) == ["Butter salted", "salted Butter"]


async def test_creates_on_different_grocy_instances_do_not_wait_for_each_other():
    from grocy_mcp.core.products import product_create_data

    a, b = _SharedCatalog("http://grocy-a/api"), _SharedCatalog("http://grocy-b/api")
    results = await asyncio.gather(
        product_create_data(a, "Butter salted", "Pack", "Fridge"),
        product_create_data(b, "Butter salted", "Pack", "Fridge"),
    )
    assert [r["created"] for r in results] == [True, True]


def test_the_create_lock_guards_the_lookup_not_just_the_post():
    # negative control: without the lock the same scenario creates both products
    import contextlib

    from grocy_mcp.core import products as products_module

    @contextlib.asynccontextmanager
    async def no_lock():
        yield

    async def scenario():
        grocy = _SharedCatalog()
        with patch.object(products_module, "keyed_lock", lambda *a: no_lock()):
            await asyncio.gather(
                products_module.product_create_data(grocy, "Butter salted", "Pack", "Fridge"),
                products_module.product_create_data(grocy, "salted Butter", "Pack", "Fridge"),
            )
        return grocy.created

    assert len(asyncio.run(scenario())) == 2  # the race really exists without the lock


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
async def test_non_finite_userfield_values_are_rejected_before_any_request(create_client, bad):
    from grocy_mcp.core.products import product_create_data

    with pytest.raises(GrocyValidationError, match="userfield 'score' must be"):
        await product_create_data(
            create_client, "Thing", "Pack", "Fridge", userfields={"score": bad}
        )
    create_client.get_objects.assert_not_called()
    create_client.create_object.assert_not_called()


@pytest.mark.parametrize("bad", [[1, 2], {"a": 1}, object()])
async def test_non_scalar_userfield_values_are_rejected_too(create_client, bad):
    from grocy_mcp.core.products import product_create_data

    with pytest.raises(GrocyValidationError, match="userfield 'x' must be"):
        await product_create_data(create_client, "Thing", "Pack", "Fridge", userfields={"x": bad})
    create_client.create_object.assert_not_called()


async def test_scalar_userfield_values_are_accepted(create_client):
    from grocy_mcp.core.products import product_create_data

    values = {"text": "a", "flag": True, "count": 3, "ratio": 1.5, "empty": None}
    result = await product_create_data(create_client, "Thing", "Pack", "Fridge", userfields=values)
    assert result["created"] is True
    # None means "not known" and is not sent
    expected = {k: v for k, v in values.items() if v is not None}
    create_client.update_userfields.assert_awaited_once_with("products", 77, expected)
    assert result["userfields_set"] == sorted(expected)


@pytest.fixture
async def grocy(base_url, api_key, mock_api, monkeypatch):
    from grocy_mcp import client as client_module
    from grocy_mcp.client import GrocyClient

    monkeypatch.setattr(client_module, "_known_versions", {})
    async with GrocyClient(base_url, api_key) as c:
        yield c


def _grocy_with_copy(mock_api, version="4.7.1", copy_name="Copy of Milk"):
    mock_api.get("/system/info").respond(200, json={"grocy_version": {"Version": version}})
    mock_api.get("/objects/products").respond(200, json=[{"id": 3, "name": "Milk"}])
    copy = mock_api.post("/stock/products/3/copy").respond(200, json={"created_object_id": 9})
    mock_api.get("/objects/products/9").respond(200, json={"id": 9, "name": copy_name})
    return copy


async def test_product_copy_copies_the_resolved_product(grocy, mock_api):
    from grocy_mcp.core.products import product_copy_data

    copy = _grocy_with_copy(mock_api)
    result = await product_copy_data(grocy, "Milk")
    assert copy.called
    assert result == {
        "copied": True,
        "source_id": 3,
        "product_id": 9,
        "name": "Copy of Milk",
        "not_copied": "stock, barcodes and userfields",
    }


async def test_product_copy_renames_the_copy(grocy, mock_api):
    from grocy_mcp.core.products import product_copy_data

    _grocy_with_copy(mock_api, copy_name="Oat milk")
    rename = mock_api.put("/objects/products/9").respond(204)
    result = await product_copy_data(grocy, "Milk", "  Oat   milk ")
    assert json.loads(rename.calls.last.request.content) == {"name": "Oat milk"}
    assert result["name"] == "Oat milk"


@pytest.mark.parametrize(
    ("readable", "title"), [(True, "'Copy of Milk' (ID 9)"), (False, "product ID 9,")]
)
async def test_product_copy_not_renamed_is_an_error_with_the_id(grocy, mock_api, readable, title):
    from grocy_mcp.core.products import product_copy_data

    _grocy_with_copy(mock_api)
    mock_api.put("/objects/products/9").respond(400, json={"error_message": "name exists"})
    if not readable:
        mock_api.get("/objects/products/9").respond(400)
    with pytest.raises(GrocyValidationError) as error:
        await product_copy_data(grocy, "Milk", "Oat milk")
    assert title in str(error.value) and "name exists" in str(error.value)
    assert "do not copy it again" in str(error.value)


async def test_product_copy_renamed_without_an_answer_succeeds(grocy, mock_api):
    from grocy_mcp.core.products import product_copy_data

    _grocy_with_copy(mock_api, copy_name="Oat milk")
    mock_api.put("/objects/products/9").mock(side_effect=httpx.ReadTimeout(""))
    assert (await product_copy_data(grocy, "Milk", "Oat milk"))["name"] == "Oat milk"


async def test_product_copy_refuses_an_older_grocy_before_copying(grocy, mock_api):
    from grocy_mcp.core.products import product_copy_data
    from grocy_mcp.exceptions import GrocyVersionError

    # only the version is answered: any further request, the copy included, is not mocked
    mock_api.get("/system/info").respond(200, json={"grocy_version": {"Version": "4.7.0"}})
    with pytest.raises(GrocyVersionError, match="needs Grocy 4.7.1 or newer.*is 4.7.0"):
        await product_copy_data(grocy, "Milk")
    assert len(mock_api.calls) == 1


async def test_product_copy_refuses_a_blank_name_before_any_request(grocy, mock_api):
    from grocy_mcp.core.products import product_copy_data

    with pytest.raises(GrocyValidationError, match="blank"):
        await product_copy_data(grocy, "Milk", "   ")
    assert not mock_api.calls


_UNITS = [{"id": 2, "name": "Piece"}, {"id": 3, "name": "Pack"}, {"id": 7, "name": "gram"}]
_LOCATIONS = [{"id": 2, "name": "Fridge"}, {"id": 3, "name": "Pantry"}]
_STORES = [{"id": 1, "name": "Local Supermarket"}, {"id": 2, "name": "Farmers Market"}]


def _product(product_id, name, **fields):
    """A product row as `GET /objects/products/{id}` gives it, in grams throughout."""
    return {
        "id": product_id,
        "name": name,
        "description": None,
        "active": 1,
        "product_group_id": None,
        "location_id": 2,
        "default_consume_location_id": None,
        "shopping_location_id": None,
        "parent_product_id": None,
        "qu_id_stock": 7,
        "qu_id_purchase": 7,
        "qu_id_consume": 7,
        "qu_id_price": 7,
        "min_stock_amount": 0,
        "due_type": 1,
        "default_best_before_days": 0,
        "default_best_before_days_after_open": 0,
        "default_best_before_days_after_freezing": 0,
        "default_best_before_days_after_thawing": 0,
        "no_own_stock": 0,
        "treat_opened_as_out_of_stock": 0,
        "should_not_be_frozen": 0,
        "cumulate_min_stock_amount_of_sub_products": 0,
        **fields,
    }


def _stock(product, **fields):
    """Grocy's stock details of an active product, which name its locations."""
    location = next(loc for loc in _LOCATIONS if loc["id"] == product["location_id"])
    consume = next(
        (loc for loc in _LOCATIONS if loc["id"] == product["default_consume_location_id"]), None
    )
    return {
        "product": product,
        "location": location,
        "default_consume_location": consume,
        "has_childs": False,
        "stock_amount": 0,
        "stock_amount_opened": 0,
        "stock_value": 0,
        "next_due_date": None,
        "last_price": None,
        "avg_price": None,
        "qu_conversion_factor_price_to_stock": 1,
        "last_purchased": None,
        "last_used": None,
        **fields,
    }


def _details_client(product, objects, stock=None, child_stock=None):
    """A client whose `get_objects` answers by entity and query, as Grocy's object API does.

    Only the entities in `objects` can be read, and only the stock of the product and of the
    children in `child_stock`, so a request for any other one fails.
    """
    client = AsyncMock()
    client.get_object.return_value = product
    stocks = {product["id"]: stock, **(child_stock or {})}

    async def get_stock_product(product_id):
        return stocks[product_id]

    client.get_stock_product.side_effect = get_stock_product
    read = []

    async def get_objects(entity, query=None):
        read.append(entity)
        if (entity, query) in objects:
            return objects[(entity, query)]
        if query is None and entity in objects:
            return objects[entity]
        if query is not None and entity in ("product_barcodes", "quantity_unit_conversions"):
            return []
        if entity == "products" and query and query.startswith("parent_product_id="):
            return []
        raise AssertionError(f"unexpected read of {entity} ({query})")

    client.get_objects.side_effect = get_objects
    client.read = read
    return client


def _section(text, heading):
    """The indented lines under a heading of the details text."""
    lines = text.splitlines()
    start = lines.index(f"  {heading}:") + 1
    end = next((i for i in range(start, len(lines)) if not lines[i].startswith("    ")), len(lines))
    return [line.strip() for line in lines[start:end]]


def _field(text, label):
    """The value after `label:` on its line of the details text."""
    prefix = f"  {label}: "
    return next(line[len(prefix) :] for line in text.splitlines() if line.startswith(prefix))


def _parent():
    return _product(
        22,
        "Flour",
        description="<p>Any <b>wheat</b> flour</p><ul><li>sifted</li></ul>",
        location_id=3,
        default_consume_location_id=2,
        shopping_location_id=1,
        min_stock_amount=500,
        due_type=2,
        default_best_before_days=30,
        default_best_before_days_after_open=4,
        default_best_before_days_after_freezing=-1,
        default_best_before_days_after_thawing=-1,
        cumulate_min_stock_amount_of_sub_products=1,
    )


def _parent_client(rye_unit=7, rye_active=1, rye_due_type=2):
    parent = _parent()
    stock = _stock(
        parent,
        has_childs=True,
        stock_amount=0,
        stock_amount_opened=0,
        stock_amount_aggregated=500 if rye_active else 300,
        stock_amount_opened_aggregated=20,
        stock_value=0,
        next_due_date=None,
        last_price=0.02,
        avg_price=0.015,
        last_purchased="2026-12-20",
    )
    children = [
        {"id": 23, "name": "Flour, wheat", "active": 1, "qu_id_stock": 7, "due_type": 2},
        {
            "id": 24,
            "name": "Flour, rye",
            "active": rye_active,
            "qu_id_stock": rye_unit,
            "due_type": rye_due_type,
        },
    ]
    objects = {
        "quantity_units": _UNITS,
        "shopping_locations": _STORES,
        ("products", "parent_product_id=22"): children,
    }
    # Grocy gives a parent the due date and value of its own stock only
    child_stock = {
        23: {"stock_amount": 300, "stock_value": 6, "next_due_date": "2027-02-01"},
        24: {"stock_amount": 200, "stock_value": 4, "next_due_date": "2027-01-15"},
    }
    if not rye_active:
        del child_stock[24]  # Grocy refuses the stock of an inactive product
    return _details_client(parent, objects, stock, child_stock)


async def test_product_details_of_a_parent_counts_and_lists_its_child_products():
    from grocy_mcp.core.products import product_details

    with patch("grocy_mcp.core.products.resolve_product", return_value=22):
        result = await product_details(_parent_client(rye_active=0), "Flour", "markdown")
    assert result.splitlines()[0] == "Product: [22] Flour"
    assert _field(result, "Default location") == "[3] Pantry"
    assert _field(result, "Default consume location") == "[2] Fridge"
    assert _field(result, "Default store") == "[1] Local Supermarket"
    assert _field(result, "Min stock amount") == "500 gram"
    assert _field(result, "In stock") == "300 gram with its child products (0 of its own)"
    assert _field(result, "Opened") == "20"
    # due type 2 is an expiration date; the date and value count the active children
    assert _field(result, "Next expiration") == "2027-02-01"
    assert _field(result, "Stock value") == "6 with its child products (0 of its own)"
    # opening never moves the date past the one the stock had; thawing applies positive days only
    assert _field(result, "Default expiration days") == "30 days"
    after_open = _field(result, "Default expiration days after opening")
    assert after_open == "4 days (never later than the date it had)"
    assert _field(result, "Default expiration days after freezing") == "never"
    assert _field(result, "Default expiration days after thawing") == "unchanged"
    settings = _field(result, "Settings for stock, minimums and freezing")
    assert "min stock amounts count towards its own" in settings
    assert _field(result, "Last price") == "0.02 per gram"
    assert _field(result, "Last used") == "never"
    assert _section(result, "Child products") == ["[23] Flour, wheat", "[24] Flour, rye (inactive)"]
    assert "another unit" not in result
    # the description is last and unindented, so that Markdown stays Markdown
    assert result.endswith("  Description:\nAny **wheat** flour\n\n- sifted")


async def test_product_details_of_a_parent_says_when_an_active_child_has_another_unit():
    from grocy_mcp.core.products import other_unit_note, product_details

    with patch("grocy_mcp.core.products.resolve_product", return_value=22):
        result = await product_details(_parent_client(rye_unit=2), "Flour")
    assert other_unit_note("gram") in result.splitlines()
    # an active child's earlier date and its value count for the parent
    assert _field(result, "Next expiration") == "2027-01-15"
    assert _field(result, "Stock value") == "10 with its child products (0 of its own)"

    with patch("grocy_mcp.core.products.resolve_product", return_value=22):
        result = await product_details(_parent_client(rye_unit=2, rye_active=0), "Flour")
    assert other_unit_note("gram") not in result.splitlines()


async def test_product_details_of_a_parent_names_a_due_date_of_mixed_type_neutrally():
    from grocy_mcp.core.products import product_details

    # the rye flour has a best-before date, the parent an expiration date
    with patch("grocy_mcp.core.products.resolve_product", return_value=22):
        result = await product_details(_parent_client(rye_due_type=1), "Flour")
    assert _field(result, "Next due date") == "2027-01-15"
    assert "Next expiration" not in result
    # an inactive child's due type does not count
    with patch("grocy_mcp.core.products.resolve_product", return_value=22):
        result = await product_details(_parent_client(rye_due_type=1, rye_active=0), "Flour")
    assert _field(result, "Next expiration") == "2027-02-01"


async def test_product_details_of_a_child_names_its_parent_barcodes_and_conversions():
    from grocy_mcp.core.products import product_details

    child = _product(
        23,
        "Flour, wheat",
        product_group_id=1,
        parent_product_id=22,
        qu_id_purchase=3,
        qu_id_price=3,
        default_best_before_days_after_freezing=90,
        should_not_be_frozen=1,
    )
    client = _details_client(
        child,
        {
            "quantity_units": _UNITS,
            "shopping_locations": _STORES,
            "product_groups": [{"id": 1, "name": "Baking"}],
            ("products", "id=22"): [{"id": 22, "name": "Flour"}],
            ("product_barcodes", "product_id=23"): [
                {"barcode": "4001", "qu_id": 3, "amount": 2, "shopping_location_id": 2},
                {"barcode": "4002", "qu_id": 7, "amount": None, "note": "loose"},
            ],
            ("quantity_unit_conversions", "product_id=23"): [
                {"from_qu_id": 3, "to_qu_id": 7, "factor": 250},
                {"from_qu_id": 7, "to_qu_id": 3, "factor": 0.004},
            ],
        },
        _stock(
            child,
            stock_amount=450,
            stock_amount_opened=50,
            last_price=0.01,
            qu_conversion_factor_price_to_stock=250,
        ),
    )
    with patch("grocy_mcp.core.products.resolve_product", return_value=23):
        result = await product_details(client, "Flour, wheat")
    assert _field(result, "Product group") == "[1] Baking"
    assert _field(result, "Parent product") == "[22] Flour"
    assert _field(result, "Default store") == "none"
    assert _field(result, "Units") == "stock gram, purchase Pack, consume gram, price Pack"
    # stock added without a date is due today with 0 base days
    assert _field(result, "Default best-before days").startswith("0 days (")
    assert _field(result, "Default best-before days after freezing") == "90 days"
    assert _field(result, "Settings for stock, minimums and freezing") == "should not be frozen"
    assert _field(result, "In stock") == "450 gram"
    assert _field(result, "Opened") == "50"
    # Grocy keeps prices per stock unit; a price unit of its own gets its price first
    assert _field(result, "Last price") == "2.5 per Pack (0.01 per gram)"
    assert _field(result, "Average price") == "unknown"
    assert _section(result, "Barcodes") == [
        "4001: 2 Pack, store [2] Farmers Market",
        "4002: unit gram, note: loose",
    ]
    assert _section(result, "Unit conversions of this product") == [
        "1 Pack = 250 gram",
        "1 gram = 0.004 Pack",
    ]
    assert "Child products" not in result and "Description" not in result


async def test_product_details_of_an_inactive_product_reads_no_stock():
    from grocy_mcp.core.products import product_details

    # Grocy answers 400 to the stock details of an inactive product
    client = _details_client(
        _product(24, "Flour, rye", active=0, product_group_id=9, shopping_location_id=5),
        {
            "quantity_units": _UNITS,
            "locations": _LOCATIONS,
            "product_groups": [],
            "shopping_locations": _STORES,
        },
    )
    with patch("grocy_mcp.core.products.resolve_product", return_value=24):
        result = await product_details(client, "24")
    client.get_stock_product.assert_not_awaited()
    assert _field(result, "Active") == "no"
    assert _field(result, "Default location") == "[2] Fridge"
    assert "In stock" not in result and "Last price" not in result
    # references to items that do not exist (any more) still show their ID
    assert _field(result, "Product group") == "[9] (not found)"
    assert _field(result, "Default store") == "[5] (not found)"


async def test_product_details_reads_groups_stores_and_locations_only_when_needed():
    from grocy_mcp.core.products import product_details_data

    product = _product(1, "Salt")
    client = _details_client(product, {"quantity_units": _UNITS}, _stock(product))
    with patch("grocy_mcp.core.products.resolve_product", return_value=1):
        data = await product_details_data(client, "Salt")
    assert data["product_group"] is None and data["store"] is None
    assert data["location"] == {"id": 2, "name": "Fridge"}
    assert not {"product_groups", "shopping_locations", "locations"} & set(client.read)


async def test_product_details_data_keeps_grocy_values_and_groups_the_stock():
    from grocy_mcp.core.products import product_details_data

    product = _product(23, "Flour", description="<p>Fine</p>", qu_id_price=3, no_own_stock=1)
    stock = _stock(product, stock_amount=450, last_price=0.01)
    stock["qu_conversion_factor_price_to_stock"] = 250
    client = _details_client(product, {"quantity_units": _UNITS}, stock)
    with patch("grocy_mcp.core.products.resolve_product", return_value=23):
        raw = await product_details_data(client, "23")
        plain = await product_details_data(client, "23", "plain")
    assert raw["description"] == "<p>Fine</p>" and plain["description"] == "Fine"
    assert raw["price_unit"] == {"id": 3, "name": "Pack"}
    assert raw["default_best_before_days"] == 0 and raw["due_type"] == 1
    assert raw["no_own_stock"] is True and raw["should_not_be_frozen"] is False
    assert raw["stock"]["stock_amount"] == 450
    assert isinstance(raw["stock"]["stock_value"], float)
    assert raw["stock"]["last_price"] == 0.01
    assert raw["stock"]["last_price_per_price_unit"] == 2.5
    assert "stock_amount_aggregated" not in raw["stock"]

    product["active"] = 0
    client = _details_client(product, {"quantity_units": _UNITS, "locations": _LOCATIONS})
    with patch("grocy_mcp.core.products.resolve_product", return_value=23):
        assert (await product_details_data(client, "23"))["stock"] is None


_OFF = {"STOCK_BARCODE_LOOKUP_PLUGIN": "OpenFoodFactsBarcodeLookupPlugin"}
_CAN = {
    "name": "330ml Can",
    "location_id": 2,
    "qu_id_purchase": 2,
    "qu_id_stock": 3,
    "__qu_factor_purchase_to_stock": 1,
    "__barcode": "5000112637922",
    "__image_url": "https://images.example/can.jpg",
}


def _grocy_with_lookup(mock_api, answer, config=_OFF, status=200):
    """Mock the config and the lookup; the names only for a found item, which needs them."""
    mock_api.get("/system/config").respond(200, json=config)
    if status == 200 and answer is not None:
        mock_api.get("/objects/locations").respond(200, json=[{"id": 2, "name": "Fridge"}])
        mock_api.get("/objects/quantity_units").respond(
            200, json=[{"id": 2, "name": "Piece"}, {"id": 3, "name": "Can"}]
        )
    return mock_api.get(url__regex=r"/stock/barcodes/external-lookup/").respond(
        status, content=json.dumps(answer), headers={"content-type": "application/json"}
    )


async def test_product_barcode_lookup_resolves_the_names_and_creates_nothing(grocy, mock_api):
    from grocy_mcp.core.products import product_barcode_lookup_data

    lookup = _grocy_with_lookup(mock_api, {**_CAN, "description": "Cola"})
    result = await product_barcode_lookup_data(grocy, "5000112637922")
    assert lookup.calls.last.request.url.params["add"] == "false"
    assert result == {
        "barcode": "5000112637922",
        "plugin": "OpenFoodFactsBarcodeLookupPlugin",
        "found": True,
        "name": "330ml Can",
        "image_url": "https://images.example/can.jpg",
        "set_by_plugin": {
            "location_id": 2,
            "location": "Fridge",
            "qu_id_purchase": 2,
            "qu_purchase": "Piece",
            "qu_id_stock": 3,
            "qu_stock": "Can",
            "qu_factor_purchase_to_stock": 1,
        },
        "grocy_presets": True,
        "fields": {"description": "Cola"},
    }


async def test_product_barcode_lookup_gives_the_plugin_barcode_only_when_it_differs(
    grocy, mock_api
):
    from grocy_mcp.core.products import product_barcode_lookup, product_barcode_lookup_data

    _grocy_with_lookup(mock_api, {**_CAN, "__barcode": "05000112637922", "__image_url": ""})
    result = await product_barcode_lookup_data(grocy, "5000112637922")
    assert result["plugin_barcode"] == "05000112637922" and result["image_url"] is None
    text = await product_barcode_lookup(grocy, "5000112637922")
    assert "05000112637922" in text and "[2] Fridge" in text and "[3] Can" in text


async def test_product_barcode_lookup_claims_grocy_presets_only_for_grocy_s_plugins(
    grocy, mock_api
):
    from grocy_mcp.core.products import product_barcode_lookup_data

    _grocy_with_lookup(mock_api, _CAN, config={"STOCK_BARCODE_LOOKUP_PLUGIN": "MyShopPlugin"})
    result = await product_barcode_lookup_data(grocy, "5000112637922")
    assert result["plugin"] == "MyShopPlugin" and result["grocy_presets"] is False


async def test_product_barcode_lookup_needs_no_names_when_nothing_is_found(grocy, mock_api):
    from grocy_mcp.core.products import product_barcode_lookup_data

    # a Grocy that does not say which plugin it has; the names are not mocked
    _grocy_with_lookup(mock_api, None, config={})
    result = await product_barcode_lookup_data(grocy, "123")
    assert result == {"barcode": "123", "plugin": None, "found": False}


async def test_product_barcode_lookup_refuses_when_no_plugin_is_configured(grocy, mock_api):
    from grocy_mcp.core.products import product_barcode_lookup_data

    mock_api.get("/system/config").respond(200, json={"STOCK_BARCODE_LOOKUP_PLUGIN": ""})
    # the lookup is not mocked: a request for it fails the test
    with pytest.raises(GrocyValidationError):
        await product_barcode_lookup_data(grocy, "123")


async def test_product_barcode_lookup_reports_a_failing_plugin_as_grocy_s_error(grocy, mock_api):
    from grocy_mcp.core.products import product_barcode_lookup_data
    from grocy_mcp.exceptions import GrocyServerError

    message = "cURL error 6: Could not resolve host: world.openfoodfacts.org"
    _grocy_with_lookup(mock_api, {"error_message": message}, status=400)
    with pytest.raises(GrocyServerError) as raised:
        await product_barcode_lookup_data(grocy, "5000112637922")
    assert message in str(raised.value) and "OpenFoodFactsBarcodeLookupPlugin" in str(raised.value)
    assert '{"error_message"' not in str(raised.value)


async def test_product_barcode_lookup_asks_a_slow_service_once(grocy, mock_api):
    from grocy_mcp.client import _MAYBE_APPLIED
    from grocy_mcp.exceptions import GrocyServerError

    lookup = mock_api.get(url__regex=r"/stock/barcodes/external-lookup/").respond(504)
    with pytest.raises(GrocyServerError) as raised:
        await grocy.get_external_barcode_lookup("5000112637922")
    assert lookup.call_count == 1
    # not retried, yet a lookup is not an action that may have been carried out
    assert _MAYBE_APPLIED not in str(raised.value)


async def test_product_barcode_lookup_refuses_a_plugin_name_grocy_does_not_have(grocy, mock_api):
    from grocy_mcp.core.products import product_barcode_lookup_data

    message = "Plugin OpenFoodFactsPlugin was not found"
    config = {"STOCK_BARCODE_LOOKUP_PLUGIN": "OpenFoodFactsPlugin"}
    _grocy_with_lookup(mock_api, {"error_message": message}, config=config, status=400)
    with pytest.raises(GrocyValidationError) as raised:
        await product_barcode_lookup_data(grocy, "5000112637922")
    # a setting to correct, not a plugin that failed
    assert "OpenFoodFactsPlugin" in str(raised.value)


async def test_product_barcode_lookup_encodes_the_barcode_in_the_path(grocy, mock_api):
    from grocy_mcp.core.products import product_barcode_lookup_data

    lookup = _grocy_with_lookup(mock_api, None)
    await product_barcode_lookup_data(grocy, "A 1?#%")
    assert lookup.calls.last.request.url.raw_path.startswith(
        b"/api/stock/barcodes/external-lookup/A%201%3F%23%25?"
    )


@pytest.mark.parametrize("barcode", ["  ", "12/34", ".", ".."])
async def test_product_barcode_lookup_refuses_a_barcode_grocy_cannot_take(grocy, mock_api, barcode):
    from grocy_mcp.core.products import product_barcode_lookup_data

    with pytest.raises(GrocyValidationError):
        await product_barcode_lookup_data(grocy, barcode)
    assert not mock_api.calls
