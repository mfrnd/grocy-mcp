"""Tests for the system core module."""

from unittest.mock import AsyncMock

import httpx
import pytest

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.system import (
    entity_create,
    entity_delete,
    entity_details,
    entity_details_data,
    entity_list,
    entity_list_data,
    entity_set_userfields,
    entity_update,
    system_info,
    system_user_list_data,
)
from grocy_mcp.exceptions import (
    GrocyAuthError,
    GrocyNotFoundError,
    GrocyServerError,
    GrocyValidationError,
)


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


# ------------------------------------------------- Entity list conditions and details


@pytest.fixture
async def grocy(base_url, api_key, mock_api):
    async with GrocyClient(base_url, api_key) as c:
        yield c


async def test_entity_list_sends_each_condition_as_a_query_parameter_of_its_own(grocy, mock_api):
    route = mock_api.get("/objects/product_barcodes").mock(
        return_value=httpx.Response(200, json=[{"id": 3, "product_id": 12, "barcode": "400"}])
    )

    rows = await entity_list_data(
        grocy,
        "product_barcodes",
        ["product_id=12", "amount>1", "note§^Brø.*d$"],
        order="id:desc",
        limit=5,
        offset=10,
    )

    params = route.calls.last.request.url.params
    assert params.get_list("query[]") == ["product_id=12", "amount>1", "note§^Brø.*d$"]
    assert (params["order"], params["limit"], params["offset"]) == ("id:desc", "5", "10")
    assert rows == [{"id": 3, "product_id": 12, "barcode": "400"}]


async def test_entity_list_without_conditions_keeps_its_request_and_its_text(grocy, mock_api):
    route = mock_api.get("/objects/products").mock(
        return_value=httpx.Response(
            200, json=[{"id": 1, "name": "Item A"}, {"id": 2, "name": "Item B"}]
        )
    )

    result = await entity_list(grocy, "products")

    assert not route.calls.last.request.url.params
    assert result == "products (2 item(s)):\n  [1] Item A\n  [2] Item B"


async def test_entity_list_names_the_conditions_nothing_met(grocy, mock_api):
    mock_api.get("/objects/stock_log").mock(return_value=httpx.Response(200, json=[]))

    result = await entity_list(grocy, "stock_log", ["product_id=5", "amount>1"])

    assert result == "No stock_log found matching product_id=5, amount>1."


@pytest.mark.parametrize(
    "condition",
    [
        "product_id",  # no operator
        "x=1",  # Grocy's field names have two characters at least
        "1name=Milk",  # Grocy would filter on name=Milk
        "id!<3",  # Grocy would filter on nothing
        "id!§3",
        "name==Milk",  # a typo guard: Grocy would compare with "=Milk"
        "name=",
        "name=Milk{x",  # Grocy would compare with "Milk"
        "note~50°",
        "parent_product_id!=null",  # Grocy would match every record
        "name~%",  # % and _ are wildcards in Grocy's ~ and !~
        "name!~M_lk",
    ],
)
async def test_entity_list_refuses_a_condition_grocy_would_misread(grocy, condition):
    # No route is mocked: a request would fail with another error than the one expected.
    with pytest.raises(GrocyValidationError, match="Condition"):
        await entity_list_data(grocy, "products", [condition])


@pytest.mark.parametrize(
    "condition",
    [
        "name~mi",
        "name!~Milk",
        "id>=5",
        "id<=2",
        "name§^O.*k$",
        "name=Brød",
        "parent_product_id=null",
    ],
)
async def test_entity_list_passes_a_condition_grocy_reads_whole(grocy, mock_api, condition):
    route = mock_api.get("/objects/products").mock(return_value=httpx.Response(200, json=[]))

    await entity_list_data(grocy, "products", [condition])

    assert route.calls.last.request.url.params.get_list("query[]") == [condition]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"order": "name:up"}, "order"),
        ({"order": "name; DROP"}, "order"),
        ({"limit": 0}, "limit"),
        ({"offset": -1}, "offset"),
    ],
)
async def test_entity_list_refuses_a_malformed_order_limit_or_offset(grocy, kwargs, message):
    with pytest.raises(GrocyValidationError, match=message):
        await entity_list_data(grocy, "products", **kwargs)


@pytest.mark.parametrize(
    ("grocy_error", "query", "order"),
    [
        ("no such column: colour", ["Colour=red"], None),
        ("no such column: colour", [], "colour:desc"),
    ],
)
async def test_entity_list_names_a_field_the_entity_does_not_have(
    grocy, mock_api, grocy_error, query, order
):
    mock_api.get("/objects/products").mock(
        return_value=httpx.Response(
            500, json={"error_message": f"SQLSTATE[HY000]: General error: 1 {grocy_error}"}
        )
    )

    with pytest.raises(GrocyValidationError):
        await entity_list_data(grocy, "products", query, order)


async def test_entity_list_keeps_a_grocy_error_about_a_field_not_asked_for(grocy, mock_api):
    mock_api.get("/objects/products").mock(
        return_value=httpx.Response(
            500, json={"error_message": "SQLSTATE[HY000]: General error: 1 no such column: x_id"}
        )
    )

    with pytest.raises(GrocyServerError):
        await entity_list_data(grocy, "products", ["name~Milk"], "name")


@pytest.mark.parametrize(
    ("query", "order"), [(["group=1"], None), (["Select=1"], None), ([], "order:desc")]
)
async def test_entity_list_refuses_a_field_named_after_a_word_of_sql(grocy, query, order):
    # No route is mocked: a request would fail with another error than the one expected.
    with pytest.raises(GrocyValidationError, match="word of SQL"):
        await entity_list_data(grocy, "products", query, order)


async def test_entity_details_returns_the_whole_record(grocy, mock_api):
    record = {
        "id": 3,
        "product_id": 12,
        "barcode": "5000112637922",
        "amount": None,
        "userfields": None,
    }
    mock_api.get("/objects/product_barcodes/3").mock(return_value=httpx.Response(200, json=record))

    assert await entity_details_data(grocy, "product_barcodes", 3) == record
    text = await entity_details(grocy, "product_barcodes", 3)
    assert text == "product_barcodes 3:\n  id: 3\n  product_id: 12\n  barcode: 5000112637922"


@pytest.mark.parametrize(
    ("entity", "points_to_a_query"),
    [("stock_current_locations", True), ("recipes_pos_resolved", True), ("stock_log", False)],
)
async def test_entity_details_points_to_a_query_only_for_a_view(
    grocy, mock_api, entity, points_to_a_query
):
    mock_api.get(f"/objects/{entity}/1").mock(
        return_value=httpx.Response(404, json={"error_message": "Object not found"})
    )

    with pytest.raises(GrocyNotFoundError) as raised:
        await entity_details_data(grocy, entity, 1)
    assert ("with a query" in str(raised.value)) is points_to_a_query


# ------------------------------------------------------------------ Users


async def test_user_list_keeps_nothing_private_of_a_user(grocy, mock_api):
    mock_api.get("/users").respond(
        200,
        json=[
            {
                "id": 2,
                "username": "nora",
                "first_name": "Nora",
                "last_name": "Perm",
                "display_name": "Nora Perm",
                "picture_file_name": "nora.png",
                "row_created_timestamp": "2026-12-25 13:03:51",
            }
        ],
    )

    users = await system_user_list_data(grocy)

    assert users == [{"id": 2, "username": "nora", "display_name": "Nora Perm"}]


@pytest.mark.parametrize(
    ("answer", "said", "unsaid"),
    [
        # Grocy's own refusal: the permission is named, the stack trace dropped
        (
            {"error_message": "Permission missing: USERS_READ", "error_details": "#0 User.php"},
            "needs the permission USERS_READ",
            "User.php",
        ),
        # another 403, such as a proxy's, is not blamed on the permission
        ({"error_message": "Blocked by proxy"}, "Blocked by proxy", "USERS_READ"),
    ],
)
async def test_user_list_names_the_missing_permission(grocy, mock_api, answer, said, unsaid):
    mock_api.get("/users").respond(403, json=answer)

    with pytest.raises(GrocyAuthError) as raised:
        await system_user_list_data(grocy)

    assert said in str(raised.value) and unsaid not in str(raised.value)
