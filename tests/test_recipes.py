"""Tests for the recipes core module."""

from unittest.mock import AsyncMock, patch

import pytest

from grocy_mcp.core.recipes import (
    recipe_add_ingredient,
    recipe_add_to_shopping,
    recipe_consume,
    recipe_consume_preview,
    recipe_create,
    recipe_create_by_name,
    recipe_details,
    recipe_fulfillment,
    recipe_remove_ingredient,
    recipe_update,
    recipes_list,
)
from grocy_mcp.exceptions import GrocyResolveError, GrocyServerError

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
    client.get_recipe_fulfillment.return_value = {
        "recipe_id": 1,
        "need_fulfilled": 1,
        "need_fulfilled_with_shopping_list": 1,
        "missing_products_count": 0,
    }
    client.get_objects.return_value = []
    client.create_object.return_value = 10
    client.consume_recipe.return_value = None
    client.add_recipe_to_shopping_list.return_value = None
    return client


async def test_recipes_list(mock_client):
    result = await recipes_list(mock_client)
    assert "Pancakes" in result
    assert "Omelette" in result


async def test_recipe_details(mock_client):
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_details(mock_client, "Pancakes")
        mock_client.get_recipe.assert_called_once_with(1)
        assert "Pancakes" in result


async def test_recipe_fulfillment(mock_client):
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_fulfillment(mock_client, "Pancakes")
        mock_client.get_recipe_fulfillment.assert_called_once_with(1)
        assert result == "Recipe 'Pancakes' can be fulfilled: everything is in stock."


async def test_recipe_consume(mock_client):
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_consume(mock_client, "Pancakes")
        mock_client.consume_recipe.assert_called_once_with(1)
        assert result


async def test_recipe_add_to_shopping(mock_client):
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_add_to_shopping(mock_client, "Pancakes")
        mock_client.add_recipe_to_shopping_list.assert_called_once_with(1)
        assert result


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


async def test_recipes_list_empty(mock_client):
    mock_client.get_recipes.return_value = []
    result = await recipes_list(mock_client)
    assert result == "No recipes found."


async def test_recipe_fulfillment_cannot_fulfill(mock_client):
    mock_client.get_recipe_fulfillment.return_value = {
        "recipe_id": 1,
        "need_fulfilled": 0,
        "need_fulfilled_with_shopping_list": 1,
        "missing_products_count": 2,
    }
    mock_client.get_objects.return_value = RESOLVED
    with patch("grocy_mcp.core.recipes.resolve_recipe", return_value=1):
        result = await recipe_fulfillment(mock_client, "Pancakes")
    mock_client.get_objects.assert_called_once_with("recipes_pos_resolved", "recipe_id=1")
    assert result.splitlines() == [
        "Recipe 'Pancakes' cannot be fulfilled: 2 product(s) missing.",
        "  Egg (short 2)",
        "  Salt (short 1)",
        "Everything missing is already on the shopping list.",
    ]


async def test_recipes_list_shows_a_short_plain_description(mock_client):
    mock_client.get_recipes.return_value = [
        {"id": 1, "name": "Pizza", "description": "<h1>Dough</h1><p>" + "word " * 100 + "</p>"}
    ]
    line = (await recipes_list(mock_client)).splitlines()[1]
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


async def test_recipe_create_by_name_reports_grocy_errors_and_continues(mock_client):
    mock_client.create_object.return_value = 10
    ingredients = [{"product": "Nope", "amount": 1}, {"product": "Egg", "amount": 3}]
    with patch(
        "grocy_mcp.core.recipes.resolve_product",
        side_effect=[GrocyResolveError("no match"), 2],
    ):
        result = await recipe_create_by_name(mock_client, "Cake", ingredients=ingredients)
    assert "1 ingredient(s)" in result
    assert "Failed ingredients: Nope (no match)" in result
    mock_client.create_object.assert_any_call(
        "recipes_pos", {"recipe_id": 10, "product_id": 2, "amount": 3}
    )


async def test_recipe_create_by_name_reports_api_errors_on_ingredient(mock_client):
    mock_client.create_object.side_effect = [10, GrocyServerError("boom"), 99]
    ingredients = [{"product": "Flour", "amount": 2}, {"product": "Egg", "amount": 3}]
    with patch("grocy_mcp.core.recipes.resolve_product", side_effect=[1, 2]):
        result = await recipe_create_by_name(mock_client, "Cake", ingredients=ingredients)
    assert "1 ingredient(s)" in result
    assert "Flour (boom)" in result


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
    ]
