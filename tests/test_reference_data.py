"""Tests for first-class metadata and discovery helpers."""

from unittest.mock import AsyncMock

import pytest

from grocy_mcp.core.reference_data import (
    catalog_details_data,
    catalog_list,
    catalog_list_data,
    discover_candidates_data,
    discover_describe_data,
)
from grocy_mcp.exceptions import GrocyValidationError


async def test_list_entity_view_for_shopping_locations():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Market", "description": "Weekly shop"},
        {"id": 2, "name": "Pharmacy", "description": ""},
    ]

    result = await catalog_list(client, "shopping_locations")

    assert "Shopping locations" in result
    assert "[1] Market" in result
    assert "description=Weekly shop" in result


async def test_list_entity_records_applies_query_filter():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Pantry"},
        {"id": 2, "name": "Freezer"},
    ]

    result = await catalog_list_data(client, "shopping_lists", "pan")

    assert result == [{"id": 1, "name": "Pantry"}]


@pytest.mark.parametrize("entity", ["products", "shopping-lists"])
async def test_catalog_refuses_other_entities_and_names_the_catalog_ones(entity):
    client = AsyncMock()

    with pytest.raises(GrocyValidationError, match="Catalog entities: shopping_lists, "):
        await catalog_details_data(client, entity, 1)
    client.get_object.assert_not_called()


async def test_search_entity_candidates_data_for_products():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Whole Milk", "description": "Organic"},
        {"id": 2, "name": "Bread", "description": "Sourdough"},
    ]

    result = await discover_candidates_data(client, "products", "milk")

    assert result == [
        {"id": 1, "label": "Whole Milk", "match": "word", "summary": ["description=Organic"]}
    ]


async def test_search_ranks_by_name_before_other_fields():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Oat drink", "description": "Like milk"},
        {"id": 2, "name": "Almond milk"},
        {"id": 3, "name": "Milk"},
        {"id": 4, "name": "Milkshake"},
    ]

    result = await discover_candidates_data(client, "products", "milk")

    assert [(c["id"], c["match"]) for c in result] == [
        (3, "exact"),
        (4, "prefix"),
        (2, "word"),
        (1, "other field"),
    ]


async def test_describe_entity_data_marks_read_only_views():
    client = AsyncMock()
    client.get_objects.return_value = [{"id": 1, "product_id": 3, "avg_price": 1.29}]

    result = await discover_describe_data(client, "products_average_price")

    assert result["supports_create"] is False
    assert result["supports_update"] is False
    assert result["supports_delete"] is False
    assert "avg_price" in result["sample_fields"]


async def test_summary_shows_the_start_of_an_html_description_as_plain_text():
    client = AsyncMock()
    client.get_objects.return_value = [
        {"id": 1, "name": "Milk", "description": "<p><b>Organic</b>, " + "x" * 200 + "</p>"},
    ]

    default = await discover_candidates_data(client, "products", "milk")
    hidden = await discover_candidates_data(client, "products", "milk", 10, 0)

    assert default[0]["summary"] == ["description=Organic, " + "x" * 88 + "..."]
    assert hidden[0]["summary"] == []
