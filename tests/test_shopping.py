"""Tests for the shopping list core module."""

from unittest.mock import AsyncMock, patch

import pytest

from grocy_mcp.core.shopping import (
    shopping_list_add,
    shopping_list_add_below_min_stock,
    shopping_list_clear,
    shopping_list_remove,
    shopping_list_set_amount,
    shopping_list_update,
    shopping_list_view,
)


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client.get_shopping_list.return_value = [
        {"id": 1, "product_id": 1, "amount": 2, "shopping_list_id": 1, "note": None},
        {"id": 2, "product_id": 2, "amount": 1, "shopping_list_id": 1, "note": "fresh"},
    ]
    client.get_objects.return_value = [
        {"id": 1, "name": "Milk"},
        {"id": 2, "name": "Bread"},
    ]
    client.add_shopping_list_item.return_value = 3
    client.update_shopping_list_item.return_value = None
    client.remove_shopping_list_item.return_value = None
    client.clear_shopping_list.return_value = None
    client.add_missing_products_to_shopping_list.return_value = None
    return client


async def test_shopping_list_view(mock_client):
    result = await shopping_list_view(mock_client)
    assert "Milk" in result
    assert "Bread" in result
    assert "2" in result


async def test_shopping_list_view_hides_float_residue(mock_client):
    mock_client.get_shopping_list.return_value = [
        {"id": 1, "product_id": 1, "amount": 0.30000000000000004, "note": None},
        {"id": 2, "product_id": None, "amount": 2.7755575615629e-17, "note": "fresh"},
    ]
    result = await shopping_list_view(mock_client)
    assert "[1] Milk — 0.3\n  [2] fresh — 0 (note)" in result


async def test_shopping_list_add(mock_client):
    with patch("grocy_mcp.core.shopping.resolve_product", return_value=1):
        result = await shopping_list_add(mock_client, "Milk", 2.0, list_id=3, note="organic")
        mock_client.add_shopping_list_item.assert_called_once_with(1, 2.0, 3, "organic")
        assert result


async def test_shopping_list_update(mock_client):
    result = await shopping_list_update(mock_client, 1, {"amount": 5})
    mock_client.update_shopping_list_item.assert_called_once_with(1, {"amount": 5})
    assert result


async def test_shopping_list_remove(mock_client):
    result = await shopping_list_remove(mock_client, 1)
    mock_client.remove_shopping_list_item.assert_called_once_with(1)
    assert result


async def test_shopping_list_clear(mock_client):
    result = await shopping_list_clear(mock_client)
    mock_client.clear_shopping_list.assert_called_once()
    assert result


async def test_shopping_list_add_below_min_stock(mock_client):
    result = await shopping_list_add_below_min_stock(mock_client)
    mock_client.add_missing_products_to_shopping_list.assert_called_once()
    assert result


async def test_shopping_list_view_empty(mock_client):
    mock_client.get_shopping_list.return_value = []
    result = await shopping_list_view(mock_client)
    assert result == "No shopping list items found."


async def test_shopping_list_view_with_list_id(mock_client):
    result = await shopping_list_view(mock_client, list_id=5)
    mock_client.get_shopping_list.assert_called_once_with(5)
    assert "Shopping list #5:" in result


async def test_shopping_list_view_shows_note(mock_client):
    result = await shopping_list_view(mock_client)
    assert "(fresh)" in result


async def test_shopping_list_view_format(mock_client):
    result = await shopping_list_view(mock_client)
    # Uses em-dash separator
    assert "[1] Milk" in result
    assert "—" in result


async def test_shopping_list_add_default_params(mock_client):
    with patch("grocy_mcp.core.shopping.resolve_product", return_value=1):
        result = await shopping_list_add(mock_client, "Milk")
        mock_client.add_shopping_list_item.assert_called_once_with(1, 1.0, 1, None)
        assert "'Milk'" in result


async def test_shopping_list_clear_with_list_id(mock_client):
    result = await shopping_list_clear(mock_client, list_id=3)
    mock_client.clear_shopping_list.assert_called_once_with(3)
    assert "#3" in result


async def test_shopping_list_add_below_min_stock_with_list_id(mock_client):
    result = await shopping_list_add_below_min_stock(mock_client, list_id=2)
    mock_client.add_missing_products_to_shopping_list.assert_called_once_with(2)
    assert "#2" in result


async def test_shopping_list_set_amount(mock_client):
    result = await shopping_list_set_amount(mock_client, 5, 3.0)
    mock_client.update_shopping_list_item.assert_called_once_with(5, {"amount": 3.0})
    assert "5" in result
    assert "3.0" in result


async def test_shopping_list_add_note_only_line(mock_client):
    mock_client.add_shopping_list_item.return_value = 11
    result = await shopping_list_add(mock_client, note="  Spinat 300 g (Tue) ")
    mock_client.add_shopping_list_item.assert_called_once_with(None, 1.0, 1, "Spinat 300 g (Tue)")
    assert "item ID 11" in result and "Spinat 300 g (Tue)" in result


async def test_shopping_list_add_requires_product_or_note(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    for kwargs in ({}, {"note": "   "}):
        with pytest.raises(GrocyValidationError, match="product, or a note"):
            await shopping_list_add(mock_client, **kwargs)
    mock_client.add_shopping_list_item.assert_not_called()


async def test_shopping_list_add_skips_identical_note_ignoring_case_and_spacing(mock_client):
    mock_client.get_shopping_list.return_value = [
        {"id": 8, "product_id": None, "amount": 1, "note": "Spinat 300 g (Tue)"},
        {"id": 2, "product_id": 2, "amount": 1, "note": "spinat 300 g (tue)"},
    ]
    result = await shopping_list_add(mock_client, note="spinat  300 G (tue)", skip_if_present=True)
    mock_client.add_shopping_list_item.assert_not_called()
    assert "Skipped" in result and "item ID 8" in result


async def test_shopping_list_add_skip_if_present_adds_when_not_listed(mock_client):
    mock_client.add_shopping_list_item.return_value = 12
    mock_client.get_shopping_list.return_value = []
    result = await shopping_list_add(mock_client, note="Basilikum", skip_if_present=True)
    mock_client.add_shopping_list_item.assert_called_once()
    assert "item ID 12" in result


async def test_shopping_list_add_skips_product_already_on_list(mock_client):
    mock_client.get_shopping_list.return_value = [
        {"id": 5, "product_id": 1, "amount": 2, "note": None}
    ]
    with patch("grocy_mcp.core.shopping.resolve_product", return_value=1):
        result = await shopping_list_add(mock_client, "Milk", skip_if_present=True)
    mock_client.add_shopping_list_item.assert_not_called()
    assert "already on the list (item ID 5, amount 2)" in result


async def test_shopping_list_add_without_skip_flag_never_checks_the_list(mock_client):
    with patch("grocy_mcp.core.shopping.resolve_product", return_value=1):
        await shopping_list_add(mock_client, "Milk")
    mock_client.get_shopping_list.assert_not_called()


async def test_shopping_list_view_shows_the_quantity_of_note_only_lines(mock_client):
    mock_client.get_shopping_list.return_value = [
        {"id": 8, "product_id": None, "amount": 5, "note": "Spinat"},
        {"id": 9, "product_id": None, "amount": 1, "note": "Basilikum"},
    ]
    result = await shopping_list_view(mock_client)
    assert "[8] Spinat — 5 (note)" in result
    assert "[9] Basilikum — 1 (note)" in result
    assert "Product None" not in result
