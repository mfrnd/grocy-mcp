"""Tests for the recipes core module."""

from unittest.mock import AsyncMock, patch

import pytest

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.recipes import (
    recipe_add_ingredient,
    recipe_add_to_shopping_list,
    recipe_add_to_shopping_list_preview_data,
    recipe_consume,
    recipe_consume_preview,
    recipe_copy,
    recipe_create,
    recipe_create_by_name,
    recipe_details,
    recipe_fulfillment,
    recipe_fulfillment_data,
    recipe_list,
    recipe_remove_ingredient,
    recipe_update,
)
from grocy_mcp.exceptions import GrocyResolveError, GrocyServerError, GrocyValidationError
from tests.shopping_fakes import (
    EGGS,
    FLOUR,
    PACK,
    a_line_appears_while_writing,
    fake_grocy,
    recipe_row,
    to_buy,
)

# Rows of Grocy's `recipes_pos_resolved` view, shaped as Grocy 4.7 sends them
RESOLVED = [
    {
        "recipe_id": 1,
        "product_id": 1,
        "product_name": "Flour",
        "recipe_amount": 2,
        "stock_amount": 5,
        "missing_amount": 0,
        "need_fulfilled": 1,
        "only_check_single_unit_in_stock": 0,
    },
    {
        "recipe_id": 1,
        "product_id": 2,
        "product_name": "Egg",
        "recipe_amount": 3,
        "stock_amount": 1,
        "missing_amount": 2,
        "need_fulfilled": 0,
        "only_check_single_unit_in_stock": 0,
        "amount_on_shopping_list": 2,
        "need_fulfilled_with_shopping_list": 1,
    },
    {
        "recipe_id": 1,
        "product_id": 3,
        "product_name": "Salt",
        "recipe_amount": 1,
        "stock_amount": 0,
        "missing_amount": 1,
        "need_fulfilled": 0,
        "only_check_single_unit_in_stock": 1,
        "amount_on_shopping_list": 1,
        "need_fulfilled_with_shopping_list": 1,
    },
]


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client.get_recipes.return_value = [
        {"id": 1, "name": "Pancakes", "description": "Fluffy pancakes"},
        {"id": 2, "name": "Omelette", "description": "Quick omelette"},
    ]
    client.get_recipe.return_value = {"id": 1, "name": "Pancakes", "description": "Fluffy pancakes"}
    client.get_objects.return_value = []
    client.create_object.return_value = 10
    client.consume_recipe.return_value = None
    return client


async def test_recipe_list(mock_client):
    result = await recipe_list(mock_client)
    assert "Pancakes" in result
    assert "Omelette" in result


async def test_recipe_details(mock_client):
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_details(mock_client, "Pancakes")
        mock_client.get_recipe.assert_called_once_with(1)
        assert "Pancakes" in result


async def test_recipe_fulfillment(mock_client):
    mock_client.get_objects.return_value = [_position("Flour", 2, 5)]
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_fulfillment(mock_client, "Pancakes")
    assert result == "Recipe 'Pancakes' can be fulfilled: everything is in stock."


def _position(name: str, need: float, have: float, **fields) -> dict:
    """A `recipes_pos_resolved` row as Grocy computes it for ingredient `name`."""
    row = {
        "recipe_id": 1,
        "recipe_pos_id": sum(map(ord, name)),
        "product_id": sum(map(ord, name)),
        "product_name": name,
        "recipe_amount": need,
        "stock_amount": have,
        "missing_amount": max(need - have, 0),
        "need_fulfilled": int(have >= need),
        "only_check_single_unit_in_stock": 0,
        "amount_on_shopping_list": 0,
    }
    return {**row, **fields}


def _rows(mock_client, positions: list[dict], unchecked: tuple[dict, ...] = ()) -> None:
    """Serve `positions` as the recipe's resolved ingredients; `unchecked` are set not to be
    checked for stock in Grocy."""
    ids = [{"id": position["recipe_pos_id"]} for position in unchecked]
    mock_client.get_objects.side_effect = lambda entity, *_, **__: (
        ids if entity == "recipes_pos" else positions
    )


async def test_recipe_consume_refuses_and_deducts_nothing_when_ingredients_are_short(
    mock_client,
):
    mock_client.get_objects.return_value = RESOLVED

    with (
        patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1),
        pytest.raises(GrocyValidationError) as error,
    ):
        await recipe_consume(mock_client, "Pancakes")

    assert "not consumed, as ingredients are short: Egg (short 2), Salt (not in stock)" in str(
        error.value
    )
    mock_client.consume_recipe.assert_not_called()


async def test_recipe_consume_with_allow_partial_names_what_was_short(mock_client):
    mock_client.get_objects.return_value = RESOLVED

    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_consume(mock_client, "Pancakes", allow_partial=True)

    mock_client.consume_recipe.assert_awaited_once_with(1)
    assert result == (
        "Recipe 'Pancakes' consumed with what was in stock; short: Egg (short 2), "
        "Salt (not in stock)."
    )


async def test_recipe_consume_takes_float_noise_and_unchecked_ingredients_as_in_stock(
    mock_client,
):
    salt = _position("Salt", 2, 0.5, need_fulfilled=1, missing_amount=0)
    _rows(
        mock_client,
        [_position("Milk", 0.3, 0.1 + 0.2, need_fulfilled=0, missing_amount=5.5e-17), salt],
        unchecked=(salt,),
    )

    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_consume(mock_client, "Pancakes")

    mock_client.consume_recipe.assert_awaited_once_with(1)
    assert result.splitlines() == [
        "Recipe 'Pancakes' consumed.",
        "Not checked for stock, as set in Grocy; deducted as far as the stock went: Salt.",
    ]


async def test_recipe_consume_refuses_an_ingredient_grocy_finds_short_without_an_amount(
    mock_client,
):
    mock_client.get_objects.return_value = [
        _position("Milk", 1, 0, need_fulfilled=0, missing_amount=None)
    ]

    with (
        patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1),
        pytest.raises(GrocyValidationError, match=r"short: Milk \(short\)\."),
    ):
        await recipe_consume(mock_client, "Pancakes")
    mock_client.consume_recipe.assert_not_called()


@pytest.mark.parametrize(
    ("setting", "said"),
    [({"active": 0}, "'Batter', which is inactive"), ({"no_own_stock": 1}, "no stock of its own")],
)
async def test_recipe_consume_refuses_a_product_grocy_could_not_book(mock_client, setting, said):
    mock_client.get_recipe.return_value = {"id": 1, "name": "Pancakes", "product_id": 9}
    mock_client.get_object.return_value = {"id": 9, "name": "Batter", "active": 1, **setting}
    mock_client.get_objects.return_value = [_position("Flour", 2, 5)]

    with (
        patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1),
        pytest.raises(GrocyValidationError, match=said),
    ):
        await recipe_consume(mock_client, "Pancakes")
    mock_client.consume_recipe.assert_not_called()


@pytest.mark.parametrize("error", [GrocyValidationError, GrocyServerError])
@pytest.mark.parametrize(
    ("after", "said"),
    [
        ([{"id": 8}], "ingredients of recipe 'Pancakes' were deducted, but Grocy then failed"),
        ([{"id": 7}], "nothing was deducted: Grocy could not add products"),
        (GrocyServerError("down"), "could not be checked"),
    ],
    ids=["deducted", "not deducted", "unknown"],
)
async def test_a_failed_recipe_consume_says_whether_the_ingredients_are_gone(
    mock_client, after, said, error
):
    log = iter([[{"id": 7}], after])

    async def rows(entity, *_, **__):
        found = next(log) if entity == "stock_log" else [_position("Flour", 2, 5)]
        if isinstance(found, Exception):
            raise found
        return found

    mock_client.get_objects.side_effect = rows
    mock_client.consume_recipe.side_effect = error("Shopping list does not exist")
    with (
        patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1),
        pytest.raises(error, match=said),
    ):
        await recipe_consume(mock_client, "Pancakes")


async def test_recipe_consume_reads_the_produced_product_before_it_consumes(mock_client):
    mock_client.get_recipe.return_value = {"id": 1, "name": "Pancakes", "product_id": 9}
    mock_client.get_object.side_effect = GrocyServerError("down")
    mock_client.get_objects.return_value = [_position("Flour", 2, 5)]

    with (
        patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1),
        pytest.raises(GrocyServerError),
    ):
        await recipe_consume(mock_client, "Pancakes")
    mock_client.consume_recipe.assert_not_called()


async def test_recipe_consume_says_grocy_booked_the_product_it_produces(mock_client):
    mock_client.get_recipe.return_value = {
        "id": 1,
        "name": "Pancakes",
        "type": "normal",
        "product_id": 9,
        "desired_servings": 4,
    }
    mock_client.get_object.return_value = {"id": 9, "name": "Pancake"}
    mock_client.get_objects.return_value = [_position("Flour", 2, 5)]

    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_consume(mock_client, "Pancakes")

    assert result.splitlines() == [
        "Recipe 'Pancakes' consumed.",
        "Grocy booked 4 of 'Pancake', which it produces.",
    ]
    mock_client.get_object.assert_awaited_once_with("products", 9)


async def test_recipe_create(mock_client):
    ingredients = [{"product_id": 1, "amount": 2.0}]
    result = await recipe_create(mock_client, "New Recipe", ingredients=ingredients)
    # Should create the recipe object
    mock_client.create_object.assert_any_call("recipes", {"name": "New Recipe"})
    # Should create each ingredient position
    mock_client.create_object.assert_any_call(
        "recipes_pos", {"recipe_id": 10, "product_id": 1, "amount": 2.0}
    )
    assert result


async def test_recipe_create_with_description(mock_client):
    result = await recipe_create(mock_client, "Soup", description="Hot soup")
    mock_client.create_object.assert_called_once_with(
        "recipes", {"name": "Soup", "description": "Hot soup"}
    )
    assert "'Soup'" in result


async def test_recipe_create_no_ingredients(mock_client):
    result = await recipe_create(mock_client, "Empty Recipe")
    mock_client.create_object.assert_called_once_with("recipes", {"name": "Empty Recipe"})
    assert "0 ingredient(s)" in result


async def test_recipe_create_multiple_ingredients(mock_client):
    ingredients = [
        {"product_id": 1, "amount": 2.0},
        {"product_id": 2, "amount": 1.0},
        {"product_id": 3, "amount": 0.5},
    ]
    result = await recipe_create(mock_client, "Big Meal", ingredients=ingredients)
    assert "3 ingredient(s)" in result
    assert mock_client.create_object.call_count == 4  # 1 recipe + 3 ingredients


async def test_recipe_create_names_an_ingredient_grocy_refuses_and_adds_the_others(mock_client):
    async def create(entity, data):
        if "bogus" in data:
            raise GrocyValidationError("no column named bogus")
        return 10

    mock_client.create_object.side_effect = create
    with pytest.raises(GrocyValidationError) as error:
        await recipe_create(
            mock_client,
            "Soup",
            ingredients=[
                {"product_id": 1, "amount": 2},
                {"product_id": 2, "bogus": 1},
                {"product_id": 3, "amount": 1},
            ],
        )
    assert "created (ID 10) with 2 ingredient(s)" in str(error.value)
    assert "Failed ingredients: product 2 (no column named bogus)" in str(error.value)


async def test_recipe_list_empty(mock_client):
    mock_client.get_recipes.return_value = []
    result = await recipe_list(mock_client)
    assert result == "No recipes found."


async def test_recipe_fulfillment_cannot_fulfill(mock_client):
    mock_client.get_objects.return_value = RESOLVED
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_fulfillment(mock_client, "Pancakes")
    assert result.splitlines() == [
        "Recipe 'Pancakes' cannot be fulfilled: 2 product(s) missing.",
        "  Egg (short 2)",
        "  Salt (not in stock)",
        "Everything missing is already on the shopping list.",
    ]


@pytest.mark.parametrize(
    ("on_list", "not_check_shoppinglist", "covered"),
    [(1, 0, True), ("1", "0", True), (0, 0, False), ("0", "0", False), (1, 1, False)],
)
async def test_recipe_fulfillment_says_listed_only_when_a_list_holds_the_ingredient(
    mock_client, on_list, not_check_shoppinglist, covered
):
    """Grocy calls an ingredient that only needs some in stock covered in each of these cases."""
    salt = _position("Salt", 1, 0, only_check_single_unit_in_stock=1)
    salt |= {"amount_on_shopping_list": on_list, "need_fulfilled_with_shopping_list": 1}
    _rows(mock_client, [salt])
    mock_client.get_recipe.return_value |= {"not_check_shoppinglist": not_check_shoppinglist}
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_fulfillment(mock_client, "Pancakes")
    assert "Salt (not in stock)" in result
    assert ("already on the shopping list" in result) is covered


@pytest.mark.parametrize(
    ("servings", "amount", "fulfilled"),
    [
        ({"base_servings": 0}, None, 0),
        ({}, None, 0),  # a nested one has none
        ({}, -1, 1),  # a nested one has -2
        ({"base_servings": 0}, None, 1),  # set not to be checked for stock
        ({"desired_servings": 0}, 0, 1),
        ({"desired_servings": None}, 0, 1),
        ({"base_servings": -2}, -1, 1),
    ],
)
async def test_a_recipe_with_0_servings_is_neither_fulfilled_nor_consumed(
    mock_client, servings, amount, fulfilled
):
    """The amount and verdict are Grocy's, whatever is in stock or on a list."""
    egg = _position("Egg", 2, 5) | {"recipe_amount": amount, "need_fulfilled": fulfilled}
    egg |= {"need_fulfilled_with_shopping_list": 1, "amount_on_shopping_list": 1}
    mock_client.get_objects.side_effect = lambda entity, *_, **__: (
        [dict(egg)] if entity == "recipes_pos_resolved" else []
    )
    recipe = {"id": 1, "name": "Pancakes", "base_servings": 1, "desired_servings": 1, **servings}
    mock_client.get_recipe.return_value = recipe
    mock_client.get_recipes.return_value = [recipe]
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        alone = await recipe_fulfillment(mock_client, "Pancakes")
        assert "Egg (amount unknown" in alone and "shopping list" not in alone
        everything = await recipe_fulfillment(mock_client)
        assert "[1] Pancakes" in everything.split("Cannot be made:")[1]
        assert "shopping list" not in everything
        assert "cannot be consumed" in await recipe_consume_preview(mock_client, "Pancakes")
        with pytest.raises(GrocyValidationError, match="nothing was deducted.*base_servings"):
            await recipe_consume(mock_client, "Pancakes", allow_partial=True)
        mock_client.consume_recipe.assert_not_called()

        # one that only needs some in stock has no amount either, but is never deducted
        _rows(mock_client, [egg | {"need_fulfilled": 1, "only_check_single_unit_in_stock": 1}])
        assert "consumed" in await recipe_consume(mock_client, "Pancakes")


async def test_recipe_fulfillment_without_a_recipe_agrees_with_each_recipe_alone(
    base_url, api_key, mock_api
):
    """The rows are shaped as Grocy sends them: a real shortfall, float noise, no ingredients."""
    names = {1: "Stew", 2: "Toast", 3: "Tea", 4: "Water", 5: "Soup", 6: "Broth"}
    recipes = [{"id": i, "name": name, "type": "normal"} for i, name in names.items()]
    recipes.append({"id": -8, "name": "2026-12-25", "type": "mealplan-day"})
    covered = {"need_fulfilled_with_shopping_list": 1}
    listed = {**covered, "amount_on_shopping_list": 2}
    rows = [
        _position("Beef", 2, 0, recipe_id=1),
        _position("Leek", 2, 0, recipe_id=1, **listed),
        _position("Bread", 0.1 * 3, 0.3, recipe_id=2, **covered),
        _position("Leaves", 1, 4, recipe_id=3, **covered),
        _position("Leek", 2, 0, recipe_id=5, **listed),
        _position("Salt", 1, 0, recipe_id=6, only_check_single_unit_in_stock=1, **covered),
        _position("Beef", 2, 0, recipe_id=-8, recipe_type="mealplan-day"),
    ]
    assert rows[2]["need_fulfilled"] == 0
    records = []
    for recipe in recipes:
        own = [r for r in rows if r["recipe_id"] == recipe["id"]]
        records.append(
            {
                "recipe_id": recipe["id"],
                "need_fulfilled": int(all(r["need_fulfilled"] for r in own)),
                "need_fulfilled_with_shopping_list": int(
                    all(r.get("need_fulfilled_with_shopping_list") for r in own)
                ),
            }
        )
        if recipe["id"] < 0:
            continue
        mock_api.get(f"/objects/recipes/{recipe['id']}").respond(json=recipe)
    mock_api.get("/objects/recipes").respond(json=recipes)
    mock_api.get("/objects/recipes_pos").respond(json=[])
    mock_api.get("/objects/recipes_pos_resolved").respond(json=rows)
    mock_api.get("/recipes/fulfillment").respond(json=records)

    async with GrocyClient(base_url, api_key) as client:
        everything = await recipe_fulfillment(client)
        alone = {i: await recipe_fulfillment(client, str(i)) for i in names}
        data = await recipe_fulfillment_data(client)

    assert everything.splitlines() == [
        "Can be made:",
        "  [2] Toast",
        "  [3] Tea",
        "  [4] Water — no ingredients to check",
        "Cannot be made:",
        "  [5] Soup — 1 product(s) missing, covered by the shopping list",
        "  [6] Broth — 1 product(s) missing",
        "  [1] Stew — 2 product(s) missing",
    ]
    assert [i for i, text in alone.items() if "can be fulfilled" in text] == [2, 3, 4]
    assert "2 product(s) missing" in alone[1] and "shopping list" not in alone[1]
    assert "1 product(s) missing" in alone[5] and "shopping list" in alone[5]
    assert "1 product(s) missing" in alone[6] and "shopping list" not in alone[6]
    assert [(r["recipe_id"], r["name"]) for r in data] == list(names.items())


async def test_recipe_list_shows_a_short_plain_description(mock_client):
    mock_client.get_recipes.return_value = [
        {"id": 1, "name": "Pizza", "description": "<h1>Dough</h1><p>" + "word " * 100 + "</p>"}
    ]
    line = (await recipe_list(mock_client)).splitlines()[1]
    assert line.startswith("  [1] Pizza — Dough word") and line.endswith("...")
    assert len(line) < 130


async def test_recipe_details_shows_units_servings_and_positions(mock_client):
    mock_client.get_recipe.return_value = {
        "id": 1,
        "name": "Pancakes",
        "base_servings": 4,
        "description": "<p>Mix.</p><p>Fry.</p>",
    }
    mock_client.get_objects.side_effect = [
        [
            {"id": 7, "recipe_id": 1, "product_id": 1, "amount": 200, "qu_id": 3, "note": "sifted"},
            {
                "id": 8,
                "recipe_id": 1,
                "product_id": 3,
                "amount": 1,
                "qu_id": 4,
                "only_check_single_unit_in_stock": 1,
            },
            {"id": 9, "recipe_id": 2, "product_id": 1, "amount": 50},
        ],
        [{"id": 1, "name": "Flour", "qu_id_stock": 2}, {"id": 3, "name": "Salt", "qu_id_stock": 2}],
        [{"id": 2, "name": "g"}, {"id": 3, "name": "cup"}, {"id": 4, "name": "pinch"}],
    ]
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_details(mock_client, "Pancakes")
    assert result.splitlines() == [
        "Recipe: Pancakes",
        "  Servings: 4",
        "  Ingredients:",
        "    - Flour: 200 g (sifted) [position 7]",
        "    - Salt: 1 pinch [position 8]",
        "  Description:",
        "Mix.",
        "Fry.",
    ]


async def test_recipe_create_by_name(mock_client):
    mock_client.create_object.return_value = 10
    ingredients = [{"product": "Flour", "amount": 2}, {"product": "Egg", "amount": 3}]
    with patch("grocy_mcp.core.recipes.resolve_product", side_effect=[1, 2]):
        result = await recipe_create_by_name(mock_client, "Cake", ingredients=ingredients)
    assert "2 ingredient(s)" in result
    mock_client.create_object.assert_any_call("recipes", {"name": "Cake"})
    mock_client.create_object.assert_any_call(
        "recipes_pos", {"recipe_id": 10, "product_id": 1, "amount": 2}
    )
    mock_client.create_object.assert_any_call(
        "recipes_pos", {"recipe_id": 10, "product_id": 2, "amount": 3}
    )


async def test_recipe_create_by_name_creates_nothing_when_an_ingredient_is_not_found(
    mock_client,
):
    ingredients = [{"product": "Nope", "amount": 1}, {"product": "Egg", "amount": 3}]
    with (
        patch(
            "grocy_mcp.core.recipes.resolve_product",
            side_effect=[GrocyResolveError("no match"), 2],
        ),
        pytest.raises(GrocyResolveError, match=r"No recipe was created: .*Nope \(no match\)"),
    ):
        await recipe_create_by_name(mock_client, "Cake", ingredients=ingredients)
    mock_client.create_object.assert_not_called()


async def test_an_ingredient_given_by_a_numeric_id_resolves_its_digits(mock_client):
    mock_client.create_object.return_value = 10
    with patch("grocy_mcp.core.recipes.resolve_product", return_value=5) as resolve:
        await recipe_create_by_name(mock_client, "Cake", ingredients=[{"product": 5.0}])
    resolve.assert_awaited_once_with(mock_client, "5")


async def test_an_ingredient_given_as_true_creates_nothing(mock_client):
    with (
        patch("grocy_mcp.core.recipes.resolve_product", return_value=5) as resolve,
        pytest.raises(GrocyResolveError),
    ):
        await recipe_create_by_name(mock_client, "Cake", ingredients=[{"product": True}])
    resolve.assert_not_awaited()
    mock_client.create_object.assert_not_called()


async def test_recipe_create_by_name_stops_at_an_ingredient_it_cannot_confirm(mock_client):
    mock_client.create_object.side_effect = [10, 98, GrocyServerError("timed out"), 99]
    ingredients = [{"product": name, "amount": 2} for name in ("Flour", "Egg", "Milk")]
    with (
        patch("grocy_mcp.core.recipes.resolve_product", side_effect=[1, 2, 3]),
        pytest.raises(GrocyValidationError) as error,
    ):
        await recipe_create_by_name(mock_client, "Cake", ingredients=ingredients)
    assert "with 1 ingredient(s)" in str(error.value)
    assert "Not confirmed: Egg (timed out). See recipe_details" in str(error.value)
    assert "Not tried: Milk." in str(error.value)
    assert mock_client.create_object.await_count == 3


async def test_recipe_create_by_name_propagates_unrelated_exceptions(mock_client):
    mock_client.create_object.return_value = 10
    with (
        patch("grocy_mcp.core.recipes.resolve_product", side_effect=KeyError("bug")),
        pytest.raises(KeyError),
    ):
        await recipe_create_by_name(
            mock_client, "Cake", ingredients=[{"product": "Flour", "amount": 2}]
        )


async def test_recipe_update(mock_client):
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_update(mock_client, "Pancakes", name="Super Pancakes")
    mock_client.update_object.assert_called_once_with("recipes", 1, {"name": "Super Pancakes"})
    assert "updated" in result.lower()


async def test_recipe_update_no_fields(mock_client):
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_update(mock_client, "Pancakes")
    assert "No fields" in result


async def test_recipe_add_ingredient(mock_client):
    mock_client.create_object.return_value = 20
    with (
        patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1),
        patch("grocy_mcp.core.recipes.resolve_product", return_value=5),
    ):
        result = await recipe_add_ingredient(mock_client, "Pancakes", "Flour", 2.0)
    mock_client.create_object.assert_called_once_with(
        "recipes_pos", {"recipe_id": 1, "product_id": 5, "amount": 2.0}
    )
    assert "'Flour'" in result
    assert "'Pancakes'" in result


async def test_recipe_remove_ingredient(mock_client):
    result = await recipe_remove_ingredient(mock_client, 42)
    mock_client.delete_object.assert_called_once_with("recipes_pos", 42)
    assert "42" in result


async def test_recipe_consume_preview(mock_client):
    mock_client.get_objects.return_value = RESOLVED
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_consume_preview(mock_client, "Pancakes")
    assert result.splitlines()[1:] == [
        "  Flour: 2 — OK",
        "  Egg: 3 — SHORT (have 1)",
        "  Salt: 1 — nothing deducted, NOT IN STOCK",
        (
            "Short: Egg (short 2), Salt (not in stock). Consuming is refused unless "
            "allow_partial is set (--allow-partial in the CLI); with it, Grocy deducts what is "
            "in stock and skips the rest."
        ),
    ]


# Adding a recipe to a shopping list: worked out as for the meal plan, at desired servings


def _recipe(**fields) -> list[dict]:
    return [{"id": 7, "name": "Pancakes", "base_servings": 1, "desired_servings": 1, **fields}]


async def test_a_product_in_two_rows_is_netted_once_against_stock():
    # 2 + 1 eggs and 2 in stock: Grocy's own button checks each row alone and orders none
    client = fake_grocy(
        [], [recipe_row(7, EGGS, 2), recipe_row(7, EGGS, 1, recipe_pos_id=799)], {EGGS: 2}
    )

    preview = await recipe_add_to_shopping_list_preview_data(client, "7")

    assert to_buy(preview) == {"Eggs": 1.0}
    client.add_shopping_list_item.assert_not_called()


async def test_the_amounts_go_to_the_list_asked_for_and_raise_its_open_line():
    lines = [{"id": 40, "product_id": FLOUR, "amount": 1, "shopping_list_id": 2, "done": 0}]
    rows = [recipe_row(7, EGGS, 3), recipe_row(7, FLOUR, 4)]
    client = fake_grocy([], rows, stock={FLOUR: 1}, shopping=lines)

    result = await recipe_add_to_shopping_list(client, "7", list_id=2)

    assert result.splitlines() == [
        "Put on shopping list 2 for 'Pancakes' at 1 serving:",
        "  Eggs: 3 pieces",
        "  Flour: 2 pieces",
    ]
    client.add_shopping_list_item.assert_awaited_once_with(EGGS, 3.0, 2, qu_id=PACK)
    client.update_shopping_list_item.assert_awaited_once_with(40, {"amount": 3.0})


@pytest.mark.parametrize(
    ("setting", "first", "second"), [(0, {}, {}), (1, {"Eggs": 2.0}, {"Eggs": 2.0})]
)
async def test_a_recipe_not_checked_against_the_list_orders_its_shortfall_each_run(
    setting, first, second
):
    # 3 eggs needed, 1 in stock, 2 on the list: counted, they cover it; not counted, each run
    # raises the line by the shortfall again, as Grocy's own button does
    lines = [{"id": 40, "product_id": EGGS, "amount": 2, "shopping_list_id": 1, "done": 0}]
    client = fake_grocy(
        [],
        [recipe_row(7, EGGS, 3)],
        {EGGS: 1},
        lines,
        recipes=_recipe(not_check_shoppinglist=setting),
    )
    client.update_shopping_list_item.side_effect = lambda item_id, data: lines[0].update(data)

    preview = await recipe_add_to_shopping_list_preview_data(client, "7")
    await recipe_add_to_shopping_list(client, "7")

    assert to_buy(preview) == first
    assert preview["lists_counted"] is not bool(setting)
    assert bool(preview["warnings"]) is bool(setting)
    assert to_buy(await recipe_add_to_shopping_list_preview_data(client, "7")) == second


async def test_the_rows_count_at_the_recipes_desired_servings():
    # Grocy resolves the rows at the desired servings already: nothing is scaled again
    client = fake_grocy(
        [], [recipe_row(7, EGGS, 6)], recipes=_recipe(base_servings=2, desired_servings=4)
    )

    preview = await recipe_add_to_shopping_list_preview_data(client, "7")

    assert to_buy(preview) == {"Eggs": 6.0}


@pytest.mark.parametrize(
    ("servings", "amount"),
    [
        ({"base_servings": 0}, None),
        ({"desired_servings": 0}, 0),
        ({"desired_servings": None}, 0),
        ({}, None),  # a nested one has no base servings
        ({}, -1),  # a nested one has -2
    ],
)
async def test_a_recipe_with_0_servings_is_not_called_covered(servings, amount):
    client = fake_grocy([], [recipe_row(7, EGGS, amount)], recipes=_recipe(**servings))

    preview = await recipe_add_to_shopping_list_preview_data(client, "7")
    result = await recipe_add_to_shopping_list(client, "7")

    assert preview["not_counted"] == [
        {"recipe_id": 7, "recipe_name": "Pancakes", "products": ["Eggs"]}
    ]
    assert preview["products"] == []
    assert "cover" not in result and "no ingredients" not in result
    assert "Eggs" in result and "base_servings" in result


@pytest.mark.parametrize(
    ("recipe", "list_id", "message"),
    [("7", 9, "no shopping list with ID 9"), ("8", 1, "no recipe with ID 8")],
)
async def test_an_unknown_list_or_recipe_is_refused(recipe, list_id, message):
    client = fake_grocy([], [recipe_row(7, EGGS, 3)])

    with pytest.raises(GrocyValidationError, match=message):
        await recipe_add_to_shopping_list(client, recipe, list_id)
    client.add_shopping_list_item.assert_not_called()


@pytest.mark.parametrize(("setting", "advice"), [(0, "Run it again"), (1, "Check the list")])
async def test_a_one_step_recipe_write_that_stops_advises_by_its_list_setting(setting, advice):
    # a recipe that does not count the lists would add what it added once more
    lines: list[dict] = []
    rows = [recipe_row(7, EGGS, 2), recipe_row(7, FLOUR, 1)]
    client = fake_grocy([], rows, shopping=lines, recipes=_recipe(not_check_shoppinglist=setting))
    a_line_appears_while_writing(client, lines, FLOUR)

    with pytest.raises(GrocyValidationError) as refused:
        await recipe_add_to_shopping_list(client, "7")

    assert f"Already added: add 2 of product {EGGS} to list 1. {advice}" in str(refused.value)


def _copying_grocy(mock_client, ids, positions=()):
    """A client whose newest recipe IDs are `ids` in turn; recipe 9 is the copy of recipe 1."""
    newest = iter(ids)  # an exception among them is that read failing

    async def get_objects(entity, query=None, order=None, limit=None):
        if entity == "recipes":
            found = next(newest)
            if isinstance(found, Exception):
                raise found
            return [{"id": found}]
        return [p for p in positions if query == f"recipe_id={p['recipe_id']}"]

    mock_client.get_objects.side_effect = get_objects
    mock_client.copy_recipe.return_value = 9
    mock_client.get_recipe.return_value = {"id": 9, "name": "Copy of Pancakes"}


async def test_recipe_copy_rounds_up_the_ingredients_the_original_rounds_up(mock_client):
    # one product three times: the ingredients differ in more than it, and two are alike
    original = [(11, 1, 1, 0), (12, 1, 3, 1), (13, 1, 3, 1)]
    copied = [(21, 9, 1, 0), (22, 9, 3, 0), (23, 9, 3, 0)]
    positions = [
        {"id": i, "recipe_id": recipe, "product_id": 1, "amount": amount, "round_up": up}
        for i, recipe, amount, up in original + copied
    ]
    _copying_grocy(mock_client, [8], positions)

    await recipe_copy(mock_client, "Pancakes")

    assert [c.args for c in mock_client.update_object.call_args_list] == [
        ("recipes_pos", 22, {"round_up": 1}),
        ("recipes_pos", 23, {"round_up": 1}),
    ]


async def test_recipe_copy_that_cannot_round_up_is_an_error_with_the_copys_id(mock_client):
    positions = [
        {"id": 11, "recipe_id": 1, "product_id": 1, "amount": 1, "round_up": 1},
        {"id": 21, "recipe_id": 9, "product_id": 1, "amount": 1, "round_up": 0},
    ]
    _copying_grocy(mock_client, [8], positions)
    mock_client.update_object.side_effect = GrocyServerError("timed out")

    with pytest.raises(GrocyValidationError, match=r"\(ID 9\)(.|\n)*round_up"):
        await recipe_copy(mock_client, "Pancakes")


async def test_recipe_copy_that_fails_after_creating_a_recipe_gives_its_id(mock_client):
    _copying_grocy(mock_client, [8, 9])
    mock_client.copy_recipe.side_effect = GrocyValidationError("no conversion")

    with pytest.raises(GrocyValidationError, match="newest recipe is now ID 9"):
        await recipe_copy(mock_client, "Pancakes")


async def test_recipe_copy_that_creates_nothing_gives_grocys_error(mock_client):
    _copying_grocy(mock_client, [8, 8])
    mock_client.copy_recipe.side_effect = GrocyValidationError("Recipe does not exist")

    with pytest.raises(GrocyValidationError) as error:
        await recipe_copy(mock_client, "99")
    assert str(error.value) == "Recipe does not exist"


async def test_recipe_copy_whose_rename_fails_is_an_error_with_the_copys_id(mock_client):
    _copying_grocy(mock_client, [8])
    mock_client.update_object.side_effect = GrocyServerError("timed out")

    with pytest.raises(GrocyValidationError) as error:
        await recipe_copy(mock_client, "Pancakes", "Waffles")
    assert "'Copy of Pancakes' (ID 9)" in str(error.value)
    assert "Do not copy it again" in str(error.value)


async def test_recipe_copy_that_times_out_without_a_new_recipe_says_to_look_first(mock_client):
    _copying_grocy(mock_client, [8, 8])
    mock_client.copy_recipe.side_effect = GrocyServerError("timed out")

    with pytest.raises(GrocyServerError, match="No new recipe is there yet"):
        await recipe_copy(mock_client, "Pancakes")


async def test_recipe_copy_says_when_it_cannot_check_for_a_copy(mock_client):
    _copying_grocy(mock_client, [8, GrocyServerError("still down")])
    mock_client.copy_recipe.side_effect = GrocyServerError("timed out")

    with pytest.raises(GrocyServerError, match="could not be checked"):
        await recipe_copy(mock_client, "Pancakes")


async def test_recipe_copy_counts_a_rename_that_was_saved_although_its_reply_was_lost(mock_client):
    _copying_grocy(mock_client, [8])
    mock_client.update_object.side_effect = GrocyServerError("timed out")
    mock_client.get_recipe.return_value = {"id": 9, "name": "Waffles"}

    assert "'Waffles' (ID 9)" in await recipe_copy(mock_client, "Pancakes", "Waffles")
