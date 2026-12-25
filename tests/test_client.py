"""Tests for GrocyClient."""

import contextlib
import json
import ssl
from datetime import UTC, datetime

import httpx
import pytest

from grocy_mcp import client as client_module
from grocy_mcp.client import GrocyClient, parse_grocy_version
from grocy_mcp.core.batteries import battery_update
from grocy_mcp.core.equipment import equipment_update
from grocy_mcp.core.recipes import recipe_update
from grocy_mcp.core.reference_data import catalog_create, catalog_update
from grocy_mcp.core.resolve import resolve_product, resolve_recipe
from grocy_mcp.core.shopping import shopping_list_update
from grocy_mcp.core.system import entity_create, entity_update
from grocy_mcp.exceptions import (
    GrocyAuthError,
    GrocyNotFoundError,
    GrocyResolveError,
    GrocyServerError,
    GrocyValidationError,
    GrocyVersionError,
)


@pytest.fixture
async def client(base_url, api_key, mock_api):
    async with GrocyClient(base_url, api_key) as c:
        yield c


@pytest.mark.parametrize(
    "write",
    [
        lambda c: battery_update(c, "1"),
        lambda c: equipment_update(c, "1"),
        lambda c: recipe_update(c, "1"),
        lambda c: catalog_update(c, "product_groups", 1, {}),
        lambda c: entity_update(c, "chores", 1, {}),
        lambda c: shopping_list_update(c, 1, {}),
        lambda c: catalog_create(c, "product_groups", {}),
        lambda c: entity_create(c, "locations", {}),
    ],
)
async def test_a_write_without_a_field_is_refused_before_any_request(client, mock_api, write):
    with pytest.raises(GrocyValidationError, match="at least one field"):
        await write(client)
    assert not mock_api.calls


async def test_create_object(client, mock_api):
    mock_api.post("/objects/products").mock(
        return_value=httpx.Response(200, json={"created_object_id": "5"})  # as Grocy sends it
    )
    result = await client.create_object("products", {"name": "Bread"})
    assert result == 5


async def test_update_userfields(client, mock_api):
    route = mock_api.put("/userfields/products/87").mock(return_value=httpx.Response(204))
    await client.update_userfields("products", 87, {"ai_notes": "Prefer paprika"})
    assert route.calls.last.request.read() == b'{"ai_notes":"Prefer paprika"}'


async def test_update_userfields_not_found(client, mock_api):
    mock_api.put("/userfields/products/87").mock(return_value=httpx.Response(404))
    with pytest.raises(GrocyNotFoundError):
        await client.update_userfields("products", 87, {"ai_notes": "x"})


async def test_get_volatile_stock(client, mock_api):
    route = mock_api.get("/stock/volatile").mock(
        return_value=httpx.Response(
            200,
            json={
                "due_products": [],
                "overdue_products": [],
                "expired_products": [],
                "missing_products": [],
            },
        )
    )
    assert "due_products" in await client.get_volatile_stock()
    assert "due_soon_days" not in route.calls[0].request.url.params
    await client.get_volatile_stock(3)
    assert route.calls[1].request.url.params["due_soon_days"] == "3"


async def test_auth_error(client, mock_api):
    mock_api.get("/objects/products").mock(return_value=httpx.Response(401))
    with pytest.raises(GrocyAuthError):
        await client.get_objects("products")


async def test_validation_error(client, mock_api):
    mock_api.post("/objects/products").mock(
        return_value=httpx.Response(400, json={"error_message": "bad"})
    )
    with pytest.raises(GrocyValidationError, match="bad"):
        await client.create_object("products", {"name": "Milk"})


async def test_not_found_error(client, mock_api):
    mock_api.get("/objects/products/999").mock(return_value=httpx.Response(404))
    with pytest.raises(GrocyNotFoundError):
        await client.get_object("products", 999)


async def test_server_error(client, mock_api):
    mock_api.get("/stock").mock(return_value=httpx.Response(500))
    with pytest.raises(GrocyServerError):
        await client.get_stock()


async def test_retry_on_502(client, mock_api, no_backoff):
    route = mock_api.get("/stock")
    route.side_effect = [
        httpx.Response(502),
        httpx.Response(200, json=[]),
    ]
    result = await client.get_stock()
    assert result == []
    assert route.call_count == 2


async def test_auth_header(client, mock_api, api_key):
    mock_api.get("/objects/products").mock(return_value=httpx.Response(200, json=[]))
    await client.get_objects("products")
    request = mock_api.calls[0].request
    assert request.headers["GROCY-API-KEY"] == api_key


# --------------------------------------------------------- Retry and transport


@pytest.fixture
def no_backoff(monkeypatch):
    monkeypatch.setattr(client_module, "_RETRY_BACKOFF", 0)


async def test_retry_on_503(client, mock_api, no_backoff):
    """503 should also trigger retry."""
    route = mock_api.get("/stock")
    route.side_effect = [
        httpx.Response(503),
        httpx.Response(200, json=[{"product_id": 1}]),
    ]
    result = await client.get_stock()
    assert result == [{"product_id": 1}]
    assert route.call_count == 2


async def test_retry_on_504(client, mock_api, no_backoff):
    """504 should also trigger retry."""
    route = mock_api.get("/stock")
    route.side_effect = [
        httpx.Response(504),
        httpx.Response(200, json=[]),
    ]
    result = await client.get_stock()
    assert result == []


async def test_retry_exhaustion_raises(client, mock_api, no_backoff):
    """All retries returning 502 should raise GrocyServerError."""
    route = mock_api.get("/stock")
    route.side_effect = [
        httpx.Response(502),
        httpx.Response(502),
        httpx.Response(502),
    ]
    with pytest.raises(GrocyServerError):
        await client.get_stock()
    assert route.call_count == 3  # initial + 2 retries


async def test_transport_error_retries(client, mock_api, no_backoff):
    """Transport errors should be retried."""
    route = mock_api.get("/stock")
    route.side_effect = [
        httpx.ConnectError("connection refused"),
        httpx.Response(200, json=[]),
    ]
    result = await client.get_stock()
    assert result == []


async def test_transport_error_exhaustion(client, mock_api, no_backoff):
    """Persistent transport errors should raise GrocyServerError."""
    route = mock_api.get("/stock")
    route.side_effect = [
        httpx.ConnectError("refused"),
        httpx.ConnectError("refused"),
        httpx.ConnectError("refused"),
    ]
    with pytest.raises(GrocyServerError, match="Connection failed"):
        await client.get_stock()


# A write that may have reached Grocy is never sent again: Grocy's writes are not idempotent.


@pytest.mark.parametrize(
    "failure",
    [httpx.ReadTimeout("timed out"), httpx.Response(502), httpx.Response(504)],
    ids=["timeout", "502", "504"],
)
async def test_write_is_not_resent_after_it_may_have_arrived(client, mock_api, no_backoff, failure):
    route = mock_api.post("/stock/products/1/add")
    route.side_effect = [failure, httpx.Response(200, json=[{"id": 1}])]
    with pytest.raises(GrocyServerError, match="may still have been carried out"):
        await client.add_stock(1, 1)
    assert route.call_count == 1


@pytest.mark.parametrize("failure", [httpx.ConnectTimeout, httpx.ReadTimeout])
async def test_a_connection_error_without_text_is_named(client, mock_api, no_backoff, failure):
    mock_api.get("/stock").side_effect = failure("")
    with pytest.raises(GrocyServerError, match=f"Connection failed: {failure.__name__}"):
        await client.get_stock()


async def test_write_is_resent_when_the_connection_was_never_made(client, mock_api, no_backoff):
    route = mock_api.post("/stock/products/1/add")
    route.side_effect = [httpx.ConnectError("refused"), httpx.Response(200, json=[{"id": 1}])]
    await client.add_stock(1, 1)
    assert route.call_count == 2


async def test_read_is_retried_after_a_timeout(client, mock_api, no_backoff):
    route = mock_api.get("/stock")
    route.side_effect = [httpx.ReadTimeout("timed out"), httpx.Response(200, json=[])]
    assert await client.get_stock() == []
    assert route.call_count == 2


async def test_printing_a_label_is_not_repeated(client, mock_api, no_backoff):
    route = mock_api.get("/stock/products/1/printlabel")
    route.side_effect = [httpx.Response(502), httpx.Response(200, json={})]
    with pytest.raises(GrocyServerError, match="may still have been carried out"):
        await client.print_stock_product_label(1)
    assert route.call_count == 1


async def test_403_raises_auth_error(client, mock_api):
    """403 should map to GrocyAuthError like 401."""
    mock_api.get("/stock").mock(return_value=httpx.Response(403))
    with pytest.raises(GrocyAuthError):
        await client.get_stock()


async def test_non_transient_error_no_retry(client, mock_api):
    """400/404 errors should not be retried."""
    route = mock_api.post("/objects/products")
    route.mock(return_value=httpx.Response(400, json={"error": "bad"}))
    with pytest.raises(GrocyValidationError):
        await client.create_object("products", {"name": "Milk"})
    assert route.call_count == 1  # no retry


async def test_url_trailing_slash_normalization(base_url, api_key):
    """URL with trailing slash should be normalized."""
    client = GrocyClient(base_url + "/", api_key)
    assert client._base == base_url + "/api"
    await client._client.aclose()


async def test_local_time_is_grocys_own(client, mock_api):
    route = mock_api.get("/system/time").mock(
        return_value=httpx.Response(
            200,
            json={
                "timezone": "Europe/Berlin",
                "time_local": "2026-12-19 18:30:00",
                "time_utc": "2026-12-19 17:30:00",
                "timestamp": 1797701400,
                "offset": 0,
            },
        )
    )
    assert await client.get_local_time() == datetime(2026, 12, 19, 18, 30)
    await client.get_local_time()
    assert route.call_count == 2  # asked every time: Grocy's time zone can change


async def test_completing_a_task_accepts_grocys_empty_answer(client, mock_api):
    mock_api.post("/tasks/5/complete").mock(return_value=httpx.Response(204))
    assert await client.complete_task(5) is None


async def test_a_chore_execution_sends_its_time_and_who_did_it(client, mock_api):
    route = mock_api.post("/chores/3/execute").mock(return_value=httpx.Response(200, json={}))

    await client.execute_chore(3, 2, "2026-12-19")

    assert json.loads(route.calls.last.request.content) == {
        "done_by": 2,
        "tracked_time": "2026-12-19",
    }


async def test_recipes_leave_out_the_meal_plan_ones(client, mock_api):
    mock_api.get("/objects/recipes").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": 1, "name": "Pancakes", "type": "normal"},
                {"id": -1, "name": "2026-12-19", "type": "mealplan-day"},
                {"id": -2, "name": "2026-51", "type": "mealplan-week"},
                {"id": -3, "name": "shadow", "type": "mealplan-shadow"},
            ],
        )
    )
    assert [r["id"] for r in await client.get_recipes()] == [1]
    assert await resolve_recipe(client, "Pancakes") == 1
    with pytest.raises(GrocyResolveError):
        await resolve_recipe(client, "shadow")


async def test_names_are_looked_up_in_a_table_read_once(client, mock_api):
    products = mock_api.get("/objects/products").respond(
        json=[{"id": 1, "name": "Milk"}, {"id": 2, "name": "Eggs"}]
    )

    assert await resolve_product(client, "Milk") == 1
    assert await resolve_product(client, "Eggs") == 2
    with pytest.raises(GrocyResolveError):
        await resolve_product(client, "Flour")
    assert products.call_count == 1


@pytest.mark.parametrize("status", [200, 500])  # a write that failed may have been saved
@pytest.mark.parametrize(
    ("resolve", "entity", "write"),
    [
        (resolve_product, "products", lambda c: c.create_object("products", {"name": "New"})),
        (resolve_product, "products", lambda c: c.update_object("products", 1, {"name": "New"})),
        (resolve_product, "products", lambda c: c.delete_object("products", 1)),
        (resolve_product, "products", lambda c: c.copy_product(1)),
        (resolve_product, "products", lambda c: c.merge_products(2, 1)),
        (resolve_recipe, "recipes", lambda c: c.copy_recipe(1)),
    ],
)
async def test_a_name_is_looked_up_anew_after_a_write(
    client, mock_api, resolve, entity, write, status
):
    table = mock_api.get(f"/objects/{entity}").respond(json=[{"id": 1, "name": "Old"}])
    mock_api.route(method__in=["POST", "PUT", "DELETE"]).respond(
        status, json={"created_object_id": "3"}
    )
    assert await resolve(client, "Old") == 1

    with contextlib.suppress(GrocyServerError):
        await write(client)
    table.respond(json=[{"id": 3, "name": "New"}])

    assert await resolve(client, "New") == 3
    with pytest.raises(GrocyResolveError):
        await resolve(client, "Old")


async def test_clients_share_one_tls_context(base_url, api_key, monkeypatch):
    """Loading the certificates happens once, not for every client."""
    built = []

    def create_ssl_context():
        built.append(1)
        return ssl.create_default_context()

    monkeypatch.setattr(httpx, "create_ssl_context", create_ssl_context)
    client_module._tls_context.cache_clear()
    try:
        for _ in range(3):
            async with GrocyClient(base_url, api_key):
                pass
        assert len(built) == 1
    finally:
        client_module._tls_context.cache_clear()


@pytest.mark.parametrize(
    ("from_location_id", "stock_id", "sent_from"),
    [
        (3, None, {"location_id_from": 3}),
        (None, None, {}),
        (3, "65b2e", {"location_id_from": 3, "stock_entry_id": "65b2e"}),
    ],
)
async def test_transfer_stock_sends_from_and_to_location(
    client, mock_api, from_location_id, stock_id, sent_from
):
    route = mock_api.post("/stock/products/6/transfer").mock(
        return_value=httpx.Response(200, json=[{"id": 28}])
    )
    await client.transfer_stock(
        6, 2.0, to_location_id=2, from_location_id=from_location_id, stock_id=stock_id
    )
    assert json.loads(route.calls.last.request.content) == {
        "amount": 2.0,
        "location_id_to": 2,
        **sent_from,
    }


async def test_add_shopping_list_item_without_product_sends_no_product_id(client, mock_api):
    route = mock_api.post("/objects/shopping_list").mock(
        return_value=httpx.Response(200, json={"created_object_id": "9"})
    )
    assert await client.add_shopping_list_item(None, 1, 1, "Spinat") == 9
    assert json.loads(route.calls.last.request.content) == {
        "amount": 1,
        "shopping_list_id": 1,
        "note": "Spinat",
    }


async def test_get_stock_entry_null_response_is_not_found(client, mock_api):
    mock_api.get("/stock/entry/999").mock(return_value=httpx.Response(200, content=b"null"))
    with pytest.raises(GrocyNotFoundError, match="may have been consumed"):
        await client.get_stock_entry(999)


async def test_unreadable_json_becomes_a_grocy_server_error(client, mock_api):
    mock_api.get("/stock").mock(return_value=httpx.Response(200, text="<html>not json</html>"))
    with pytest.raises(GrocyServerError, match="unreadable response to GET /api/stock"):
        await client.get_stock()


async def test_inventory_then_unreadable_details_reports_a_partial_not_a_crash(client, mock_api):
    from grocy_mcp.core.stock import stock_inventory_outcome

    mock_api.get("/stock/products/1/locations").mock(
        side_effect=[
            httpx.Response(200, json=[{"location_id": 2, "location_name": "Fridge", "amount": 3}]),
            httpx.Response(200, json=[{"location_id": 2, "location_name": "Fridge", "amount": 2}]),
        ]
    )
    mock_api.get("/stock/products/1").mock(
        side_effect=[
            httpx.Response(200, json={"stock_amount": 3, "stock_amount_opened": 0}),
            httpx.Response(200, text="<html>gateway hiccup</html>"),
        ]
    )
    write = mock_api.post("/stock/products/1/inventory").mock(
        return_value=httpx.Response(200, json=[{"id": 1}])
    )
    outcome = await stock_inventory_outcome(client, "1", 2.0)
    assert write.called
    assert outcome.ok is False and outcome.partial is True
    assert "stock set to 2" in outcome.message and "unreadable response" in outcome.message


async def test_unreadable_json_before_any_write_is_an_ordinary_grocy_error(client, mock_api):
    from grocy_mcp.core.stock import stock_inventory_outcome

    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, text="oops"))
    # no inventory route is registered: respx would fail the test if a write were attempted
    with pytest.raises(GrocyServerError):
        await stock_inventory_outcome(client, "1", 2.0)


@pytest.mark.parametrize(
    "call, route",
    [
        (lambda c: c.add_stock(1, 2.0), ("post", "/stock/products/1/add")),
        (lambda c: c.consume_stock(1, 1.0), ("post", "/stock/products/1/consume")),
        (lambda c: c.transfer_stock(1, 1.0, 2, 3), ("post", "/stock/products/1/transfer")),
        (lambda c: c.inventory_stock(1, 2.0), ("post", "/stock/products/1/inventory")),
        (lambda c: c.open_stock(1, 1.0), ("post", "/stock/products/1/open")),
        (lambda c: c.update_stock_entry(24, {"amount": 1}), ("put", "/stock/entry/24")),
    ],
)
async def test_acknowledged_stock_writes_survive_an_unreadable_body(client, mock_api, call, route):
    method, path = route
    sent = getattr(mock_api, method)(path).mock(
        return_value=httpx.Response(200, text="<html>gateway</html>")
    )
    assert await call(client) is None  # applied; nothing to report, nothing to retry
    assert sent.called


async def test_reads_and_create_still_require_a_readable_body(client, mock_api):
    mock_api.get("/stock/products/1/locations").mock(return_value=httpx.Response(200, text="x"))
    mock_api.post("/objects/products").mock(return_value=httpx.Response(200, text="x"))
    with pytest.raises(GrocyServerError):
        await client.get_stock_locations(1)
    with pytest.raises(GrocyServerError):  # the new id is needed, so this one stays strict
        await client.create_object("products", {"name": "x"})


async def test_acknowledged_inventory_with_unreadable_body_is_recorded_as_applied(client, mock_api):
    from grocy_mcp.core.stock import stock_inventory_outcome

    mock_api.get("/stock/products/1/locations").mock(
        side_effect=[
            httpx.Response(200, json=[{"location_id": 2, "location_name": "Fridge", "amount": 3}]),
            httpx.Response(200, json=[{"location_id": 2, "location_name": "Fridge", "amount": 2}]),
        ]
    )
    mock_api.get("/stock/products/1").mock(
        side_effect=[
            httpx.Response(200, json={"stock_amount": 3, "stock_amount_opened": 0}),
            httpx.Response(200, json={"stock_amount": 2, "stock_amount_opened": 0}),
        ]
    )
    mock_api.post("/stock/products/1/inventory").mock(
        return_value=httpx.Response(200, text="<html>no json</html>")
    )
    outcome = await stock_inventory_outcome(client, "1", 2.0)
    assert outcome.ok is True and "Inventory updated" in outcome.message


async def test_batch_does_not_report_an_applied_consume_as_failed(client, mock_api):
    from grocy_mcp.core.workflows import workflow_stock_apply_data

    mock_api.get("/stock/products/1").respond(200, json={"stock_amount": 1})
    consume = mock_api.post("/stock/products/1/consume").mock(
        return_value=httpx.Response(200, text="<html>no json</html>")
    )
    result = await workflow_stock_apply_data(
        client, [{"action": "consume", "product": "1", "amount": 1}]
    )
    assert consume.call_count == 1
    assert result["results"][0]["ok"] is True and result["applied_count"] == 1


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_a_redirect_is_an_error_not_a_success(client, mock_api, status):
    sent = mock_api.post("/stock/products/1/add").mock(
        return_value=httpx.Response(
            status, headers={"Location": "https://grocy.test/login"}, text="<html>go</html>"
        )
    )
    with pytest.raises(GrocyServerError, match=r"redirect to https://grocy.test/login.*GROCY_URL"):
        await client.add_stock(1, 2.0)
    assert sent.call_count == 1  # and nothing is retried or followed


async def test_a_redirected_read_says_redirect_not_unreadable_json(client, mock_api):
    mock_api.get("/stock").mock(
        return_value=httpx.Response(302, headers={"Location": "/login"}, text="<html/>")
    )
    with pytest.raises(GrocyServerError, match="redirect"):
        await client.get_stock()


async def test_batch_reports_a_redirected_write_as_failed(client, mock_api):
    from grocy_mcp.core.workflows import workflow_stock_apply_data

    mock_api.get("/stock/products/1").respond(200, json={"stock_amount": 1})
    mock_api.post("/stock/products/1/consume").mock(
        return_value=httpx.Response(302, headers={"Location": "https://x/login"}, text="<html/>")
    )
    result = await workflow_stock_apply_data(
        client, [{"action": "consume", "product": "1", "amount": 1}]
    )
    assert result["results"][0]["ok"] is False and result["applied_count"] == 0
    assert "redirect" in result["results"][0]["error"]


async def test_a_saved_write_is_no_failure_when_only_the_automatic_shopping_list_is_gone(
    client, mock_api, caplog
):
    gone = httpx.Response(400, json={"error_message": "Shopping list does not exist"})
    for path in ("consume", "open", "inventory"):
        mock_api.post(f"/stock/products/1/{path}").mock(return_value=gone)
    mock_api.put("/objects/products/1").mock(return_value=gone)
    for write in (
        client.consume_stock(1, 1.0),
        client.open_stock(1, 1.0),
        client.inventory_stock(1, 2.0),
        client.update_object("products", 1, {"name": "Milk"}),
    ):
        caplog.clear()
        await write
        assert "does not exist. Choose another one" in caplog.text

    # Grocy's error lacks the ID of the created product, so the newest one is read
    mock_api.post("/objects/products").mock(return_value=gone)
    mock_api.get("/objects/products").respond(200, json=[{"id": 7, "name": "Milk"}])
    assert await client.create_object("products", {"name": "Milk"}) == 7
    with pytest.raises(GrocyValidationError, match="The product was created"):
        await client.create_object("products", {"name": "Bread"})
    mock_api.get("/objects/products").respond(400)
    with pytest.raises(GrocyValidationError, match="The product was created"):
        await client.create_object("products", {"name": "Milk"})


async def test_a_missing_shopping_list_stays_an_error_where_the_request_names_it(client, mock_api):
    gone = httpx.Response(400, json={"error_message": "Shopping list does not exist"})
    mock_api.post("/stock/shoppinglist/clear").mock(return_value=gone)
    mock_api.put("/objects/shopping_list/1").mock(return_value=gone)
    with pytest.raises(GrocyValidationError, match="Shopping list does not exist"):
        await client.clear_shopping_list(9)
    with pytest.raises(GrocyValidationError, match="Shopping list does not exist"):
        await client.update_object("shopping_list", 1, {"shopping_list_id": 9})


async def test_successful_statuses_without_a_body_still_work(client, mock_api):
    mock_api.put("/userfields/products/87").mock(return_value=httpx.Response(204))
    mock_api.post("/stock/products/1/open").mock(return_value=httpx.Response(200, text=""))
    await client.update_userfields("products", 87, {"a": 1})
    assert await client.open_stock(1, 1.0) is None


@pytest.fixture
def no_known_versions(monkeypatch):
    monkeypatch.setattr(client_module, "_known_versions", {})


def _grocy_version(mock_api, *versions: str):
    return mock_api.get("/system/info").mock(
        side_effect=[
            httpx.Response(200, json={"grocy_version": {"Version": version}})
            for version in versions
        ]
    )


async def test_require_version_refuses_an_older_grocy(client, mock_api, no_known_versions):
    _grocy_version(mock_api, "4.4.1")
    with pytest.raises(GrocyVersionError) as error:
        await client.require_version("4.7.1", "Copying a product")
    assert str(error.value) == (
        "Copying a product needs Grocy 4.7.1 or newer; the connected Grocy is 4.4.1."
    )


async def test_require_version_asks_a_new_enough_grocy_once(client, mock_api, no_known_versions):
    info = _grocy_version(mock_api, "4.7.1")
    await client.require_version("4.7.1", "Copying a product")
    await client.require_version("4.7.1", "Copying a product")
    await client.require_version("4.5", "Something older")
    assert info.call_count == 1


async def test_require_version_asks_an_old_grocy_again(client, mock_api, no_known_versions):
    info = _grocy_version(mock_api, "4.4.1", "4.7.1")
    with pytest.raises(GrocyVersionError):
        await client.require_version("4.7.1", "Copying a product")
    await client.require_version("4.7.1", "Copying a product")  # upgraded in between
    assert info.call_count == 2


async def test_require_version_lets_an_unreadable_version_through(
    client, mock_api, no_known_versions
):
    _grocy_version(mock_api, "unknown")
    await client.require_version("4.7.1", "Copying a product")


async def test_require_version_needs_a_valid_key(client, mock_api, no_known_versions):
    mock_api.get("/system/info").respond(401, text="Unauthorized")
    with pytest.raises(GrocyAuthError):
        await client.require_version("4.7.1", "Copying a product")


def test_parse_grocy_version():
    assert parse_grocy_version("4.7.1") == (4, 7, 1)
    assert parse_grocy_version("4.7") == parse_grocy_version("4.7.0")
    assert parse_grocy_version("v4.8.0-beta2") == (4, 8, 0)
    assert parse_grocy_version("unknown") is None


@pytest.mark.parametrize(
    ("zone", "expected"),
    [
        ("Europe/Berlin", "2026-07-01 14:00:00+02:00"),  # by the zone's rules: summer time
        ("Not/AZone", "2026-07-01 13:00:00+01:00"),  # no rules known: Grocy's current offset
    ],
)
async def test_time_zone_is_grocys_own(client, mock_api, zone, expected):
    mock_api.get("/system/time").respond(
        200,
        json={
            "timezone": zone,
            "time_local": "2026-01-10 18:30:00",
            "time_utc": "2026-01-10 17:30:00",
        },
    )
    noon_utc = datetime(2026, 7, 1, 12, tzinfo=UTC)
    assert str(noon_utc.astimezone(await client.get_time_zone())) == expected


@pytest.mark.parametrize(
    "call",
    [
        lambda c: c.get_objects("%74asks"),
        lambda c: c.get_object("tasks?x=1", 1),
        lambda c: c.create_object("../objects/tasks", {}),
        lambda c: c.update_object("tasks/3?x=", 1, {}),
        lambda c: c.delete_object("x/../tasks", 1),
        lambda c: c.update_userfields("tasks#x", 1, {}),
        lambda c: c.download_file("../objects/tasks/3?x=", "eA=="),
        lambda c: c.upload_file("..", "eA==", b""),
        lambda c: c.delete_file("../objects/tasks/3?x=", "eA=="),
        lambda c: c.get_stock_by_barcode("../../../system/info"),
        lambda c: c.get_stock_by_barcode(".."),
    ],
)
async def test_text_that_would_change_the_path_sends_nothing(base_url, api_key, mock_api, call):
    # no route exists, so a request fails the test
    async with GrocyClient(base_url, api_key) as client:
        with pytest.raises(GrocyValidationError):
            await call(client)


@pytest.mark.parametrize("value", [{"id": 1}, {}, [1], []])
@pytest.mark.parametrize(
    "write",
    [
        lambda c, data: c.create_object("tasks", data),
        lambda c, data: c.update_object("tasks", 1, data),
        lambda c, data: c.update_object("products", 1, data),
        lambda c, data: c.update_userfields("tasks", 1, data),
    ],
)
async def test_an_object_or_a_list_as_a_value_is_refused_before_a_request(
    base_url, api_key, write, value
):
    """Grocy saves the rest of the record first, then fails or leaves the value out."""
    async with GrocyClient(base_url, api_key) as client:
        with pytest.raises(GrocyValidationError, match="'category'.*not written"):
            await write(client, {"name": "Shop", "category": value})


async def test_a_userentitys_userfields_are_still_set(base_url, api_key, mock_api):
    put = mock_api.put("/userfields/userentity-my_list2/1").mock(return_value=httpx.Response(204))
    async with GrocyClient(base_url, api_key) as client:
        await client.update_userfields("userentity-my_list2", 1, {"a": "b"})
    assert put.called


async def test_a_barcode_with_url_characters_is_looked_up_whole(base_url, api_key, mock_api):
    get = mock_api.get(url__regex=r"/stock/products/by-barcode/a%3Fb%23c%25$").mock(
        return_value=httpx.Response(200, json={})
    )
    async with GrocyClient(base_url, api_key) as client:
        await client.get_stock_by_barcode("a?b#c%")
    assert get.called


async def test_a_list_and_a_chores_log_are_filtered_by_grocy(client, mock_api):
    items = mock_api.get("/objects/shopping_list").respond(json=[])
    executions = mock_api.get("/objects/chores_log").respond(json=[])

    await client.get_shopping_list(2)
    await client.get_chore_executions(3)

    assert items.calls.last.request.url.params.get_list("query[]") == ["shopping_list_id=2"]
    assert executions.calls.last.request.url.params.get_list("query[]") == ["chore_id=3"]
