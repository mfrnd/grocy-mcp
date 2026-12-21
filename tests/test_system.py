"""Tests for the system core module."""

from unittest.mock import AsyncMock

import pytest

from grocy_mcp.core.system import (
    entity_create,
    entity_delete,
    entity_list,
    entity_set_userfields,
    entity_update,
    system_info,
)
from grocy_mcp.exceptions import GrocyValidationError


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client.get_system_info.return_value = {
        "grocy_version": {"Version": "3.3.2"},
        "php_version": "8.1.0",
        "sqlite_version": "3.39.0",
    }
    client.get_system_time.return_value = {
        "timezone": "Europe/Berlin",
        "time_local": "2026-12-20 18:30:00",
    }
    client.get_objects.return_value = [
        {"id": 1, "name": "Item A"},
        {"id": 2, "name": "Item B"},
    ]
    client.create_object.return_value = 42
    client.update_object.return_value = None
    client.delete_object.return_value = None
    client.update_userfields.return_value = None
    return client


async def test_system_info(mock_client):
    result = await system_info(mock_client)
    assert "3.3.2" in result
    assert "Time zone: Europe/Berlin\n  Local time: 2026-12-20 18:30:00" in result


async def test_entity_list(mock_client):
    result = await entity_list(mock_client, "products")
    assert "Item A" in result
    assert "Item B" in result
    mock_client.get_objects.assert_called_once_with("products")


async def test_entity_list_empty(mock_client):
    mock_client.get_objects.return_value = []
    result = await entity_list(mock_client, "products")
    assert "no" in result.lower() or "empty" in result.lower() or "0" in result


async def test_entity_create(mock_client):
    result = await entity_create(mock_client, "products", data={"name": "Cheese"})
    mock_client.create_object.assert_called_once_with("products", {"name": "Cheese"})
    assert "42" in result or "created" in result.lower()


async def test_entity_update(mock_client):
    result = await entity_update(mock_client, "products", 1, {"name": "New"})
    mock_client.update_object.assert_called_once_with("products", 1, {"name": "New"})
    assert result


async def test_entity_delete(mock_client):
    result = await entity_delete(mock_client, "products", 1)
    mock_client.delete_object.assert_called_once_with("products", 1)
    assert result


async def test_entity_create_with_no_data_sends_an_empty_object(mock_client):
    result = await entity_create(mock_client, "products")
    mock_client.create_object.assert_called_once_with("products", {})
    assert "42" in result


async def test_entity_set_userfields(mock_client):
    result = await entity_set_userfields(
        mock_client, "products", 87, {"ai_notes": "Prefer paprika"}
    )
    mock_client.update_userfields.assert_called_once_with(
        "products", 87, {"ai_notes": "Prefer paprika"}
    )
    assert "87" in result


async def test_entity_set_userfields_refuses_empty_data(mock_client):
    with pytest.raises(GrocyValidationError, match="non-empty object"):
        await entity_set_userfields(mock_client, "products", 87, {})
    mock_client.update_userfields.assert_not_called()


async def test_entity_set_userfields_refuses_a_list(mock_client):
    with pytest.raises(GrocyValidationError, match="non-empty object"):
        await entity_set_userfields(mock_client, "products", 87, ["not", "a", "dict"])
    mock_client.update_userfields.assert_not_called()


async def test_entity_update_rejects_userfields_without_request(mock_client):
    with pytest.raises(GrocyValidationError, match="entity_set_userfields"):
        await entity_update(mock_client, "products", 1, {"userfields": {"ai_notes": "x"}})
    mock_client.update_object.assert_not_called()


async def test_entity_create_not_null_error_is_translated(mock_client):
    mock_client.create_object.side_effect = GrocyValidationError(
        'Validation error: {"error_message":"SQLSTATE[23000]: Integrity constraint violation: '
        '19 NOT NULL constraint failed: products.location_id"}'
    )
    with pytest.raises(GrocyValidationError) as exc:
        await entity_create(mock_client, "products", data={"name": "X"})
    message = str(exc.value)
    assert "required field 'location_id'" in message
    assert "SQLSTATE" not in message


async def test_entity_create_unique_error_is_translated(mock_client):
    mock_client.create_object.side_effect = GrocyValidationError(
        "Validation error: UNIQUE constraint failed: products.name"
    )
    with pytest.raises(GrocyValidationError, match="already exists"):
        await entity_create(mock_client, "products", data={"name": "X"})


async def test_entity_update_foreign_key_error_is_translated(mock_client):
    mock_client.update_object.side_effect = GrocyValidationError(
        "Validation error: FOREIGN KEY constraint failed"
    )
    with pytest.raises(GrocyValidationError, match="does not exist"):
        await entity_update(mock_client, "products", 1, {"location_id": 99})


async def test_entity_create_other_validation_errors_pass_through(mock_client):
    mock_client.create_object.side_effect = GrocyValidationError("Validation error: other")
    with pytest.raises(GrocyValidationError, match="other"):
        await entity_create(mock_client, "products", data={"name": "X"})


async def test_entity_create_qu_id_field_gets_lookup_hint(mock_client):
    mock_client.create_object.side_effect = GrocyValidationError(
        "NOT NULL constraint failed: products.qu_id_stock"
    )
    with pytest.raises(GrocyValidationError, match="qu_id_stock.*find a valid ID"):
        await entity_create(mock_client, "products", data={"name": "X"})


async def test_entity_create_composite_unique_error_names_all_columns(mock_client):
    mock_client.create_object.side_effect = GrocyValidationError(
        "UNIQUE constraint failed: product_barcodes.barcode, product_barcodes.shopping_location_id"
    )
    with pytest.raises(GrocyValidationError) as exc:
        await entity_create(mock_client, "product_barcodes", data={})
    assert "combination of 'barcode', 'shopping_location_id'" in str(exc.value)


@pytest.mark.parametrize(
    "write",
    [
        lambda c: entity_create(c, "stock", {"location_id": 7}),
        lambda c: entity_update(c, "stock", 3, {"location_id": 7}),
        lambda c: entity_delete(c, "stock", 3),
    ],
    ids=["create", "update", "delete"],
)
async def test_entity_write_to_stock_is_rejected_with_pointer_to_stock_tools(mock_client, write):
    with pytest.raises(GrocyValidationError, match="read-only view.*stock_transfer"):
        await write(mock_client)
    mock_client.create_object.assert_not_called()
    mock_client.update_object.assert_not_called()
    mock_client.delete_object.assert_not_called()


async def test_entity_write_to_other_read_only_view_is_rejected(mock_client):
    with pytest.raises(GrocyValidationError, match="'stock_log'.*read-only"):
        await entity_update(mock_client, "stock_log", 1, {})


async def test_entity_list_current_locations_rounds_and_hides_phantom_rows(mock_client):
    mock_client.get_objects.return_value = [
        {"id": 1, "product_id": 5, "amount": 4.4408920985006e-16, "location_name": "Pantry"},
        {"id": 1, "product_id": 5, "amount": 1.0000000000000002, "location_name": "Kitchen"},
    ]
    result = await entity_list(mock_client, "stock_current_locations")
    assert "Kitchen" in result
    assert "Pantry" not in result
    assert "'amount': 1.0" in result
    assert "e-16" not in result
    assert "(1 zero-amount row hidden)" in result
    assert "(1 item(s))" in result


async def test_entity_list_other_entities_are_not_filtered(mock_client):
    mock_client.get_objects.return_value = [{"id": 1, "name": "A", "amount": 0}]
    result = await entity_list(mock_client, "products")
    assert "hidden" not in result


def test_format_amount_never_shows_negative_zero():
    from grocy_mcp.core.utils import format_amount

    assert format_amount(-2.2204460492503e-16) == "0"
    assert format_amount(4.4408920985006e-16) == "0"
    assert format_amount(-0.0) == "0"
    assert format_amount(1.0000000000000007) == "1"
    assert format_amount(-1.5) == "-1.5"
    assert format_amount(12.345678) == "12.345678"
    assert format_amount(1234567) == "1234567"
