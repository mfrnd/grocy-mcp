"""Tests for the stock core module."""

import asyncio
import json
import unicodedata
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from grocy_mcp.client import GrocyClient
from grocy_mcp.core.stock import (
    stock_add,
    stock_barcode,
    stock_consume,
    stock_expiring,
    stock_info,
    stock_inventory,
    stock_inventory_outcome,
    stock_open,
    stock_open_outcome,
    stock_overview,
    stock_search,
    stock_transfer,
)
from grocy_mcp.exceptions import (
    GrocyNotFoundError,
    GrocyResolveError,
    GrocyServerError,
    GrocyValidationError,
)


@pytest.fixture
def mock_client():
    client = AsyncMock()
    client.get_stock.return_value = [
        {"product_id": 1, "amount": 3, "product": {"id": 1, "name": "Milk", "location_id": 1}}
    ]
    client.get_volatile_stock.return_value = {
        "due_products": [{"product_id": 1, "amount": 3, "product": {"id": 1, "name": "Milk"}}],
        "overdue_products": [],
        "expired_products": [],
        "missing_products": [],
    }
    client.get_objects.return_value = [
        {"id": 1, "name": "Milk"},
        {"id": 2, "name": "Bread"},
    ]
    client.get_stock_product.return_value = _info(0, 0)  # adding reads it for a tare weight
    client.add_stock.return_value = [{"id": 10}]
    client.consume_stock.return_value = [{"id": 10}]
    return client


async def test_stock_overview(mock_client):
    result = await stock_overview(mock_client)
    assert "Milk" in result
    assert "3" in result


async def test_stock_expiring_lists_each_kind_of_due_date_once(mock_client):
    def row(pid, name, amount, due):
        return {
            "product_id": pid,
            "amount": amount,
            "best_before_date": due,
            "product": {"id": pid, "name": name},
        }

    mock_client.get_volatile_stock.return_value = {
        "due_products": [row(1, "Milk", 2, "2026-12-21")],
        # Grocy lists an expired product as overdue as well
        "overdue_products": [
            row(2, "Bread", 1, "2026-12-17"),
            row(3, "Chicken", 0.5, "2026-12-18"),
        ],
        "expired_products": [row(3, "Chicken", 0.5, "2026-12-18")],
        "missing_products": [
            {"id": 4, "name": "Rice", "amount_missing": 2, "is_partly_in_stock": 0}
        ],
    }
    result = await stock_expiring(mock_client, days=3)
    mock_client.get_volatile_stock.assert_awaited_once_with(3)
    assert result.splitlines() == [
        "Expired (use-by date passed):",
        "  [3] Chicken — 0.5 in stock, due 2026-12-18",
        "Overdue (best-before date passed):",
        "  [2] Bread — 1 in stock, due 2026-12-17",
        "Due soon:",
        "  [1] Milk — 2 in stock, due 2026-12-21",
        "Missing (below min stock):",
        "  [4] Rice — 2 short",
    ]


async def test_stock_expiring_refuses_less_than_one_day(mock_client):
    with pytest.raises(GrocyValidationError, match="at least 1"):
        await stock_expiring(mock_client, days=0)
    mock_client.get_volatile_stock.assert_not_called()


async def test_stock_add(mock_client):
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1) as mock_resolve:
        result = await stock_add(mock_client, "Milk", 2.0)
        mock_resolve.assert_called_once_with(mock_client, "Milk")
        mock_client.add_stock.assert_called_once_with(1, 2.0)
        assert "added" in result.lower() or "milk" in result.lower()


async def test_stock_consume(mock_client):
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_consume(mock_client, "Milk", 1.0)
        mock_client.consume_stock.assert_called_once_with(1, 1.0, exact_amount=True)
        assert result


@pytest.mark.parametrize(
    ("amount", "taken"), [(1.0, True), (1.5, False)], ids=["its own", "more than its own"]
)
async def test_stock_consume_of_a_parent_takes_no_more_than_its_own_stock(
    mock_client, amount, taken
):
    # Grocy accepts up to the 11 it counts with the children, and then takes only the parent's 1;
    # the residue below 1 is what repeated bookings leave
    mock_client.get_stock_product.return_value = {
        "stock_amount": 0.9999999999999998,
        "stock_amount_aggregated": 11,
        "has_childs": True,
    }
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        if taken:
            await stock_consume(mock_client, "Cheese", amount)
        else:
            with pytest.raises(GrocyValidationError, match="holds 1 of its own"):
                await stock_consume(mock_client, "Cheese", amount)
    assert mock_client.consume_stock.called is taken


async def test_stock_search(mock_client):
    result = await stock_search(mock_client, "Milk")
    assert "Milk" in result


async def test_stock_search_finds_a_name_typed_with_separate_accents(mock_client):
    mock_client.get_objects.side_effect = [[{"id": 5, "name": "Pâté"}], []]
    assert "[5] Pâté" in await stock_search(mock_client, unicodedata.normalize("NFD", "pâté"))


async def test_stock_transfer(mock_client):
    mock_client.transfer_stock.return_value = [{"id": 10}]
    mock_client.get_stock_locations.return_value = [
        {"location_id": 5, "location_name": "Pantry", "amount": 3}
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=2),
    ):
        result = await stock_transfer(mock_client, "Milk", 1.0, "Fridge")
        mock_client.transfer_stock.assert_called_once_with(1, 1.0, 2, 5)
        assert result


async def test_stock_open(mock_client):
    mock_client.get_stock_product.return_value = {"product": {"name": "Milk"}, "stock_amount": 3}
    mock_client.open_stock.return_value = [{"id": 10}]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_open(mock_client, "Milk", 1.0)
        mock_client.open_stock.assert_called_once_with(1, 1.0)
        assert result


async def test_stock_barcode(mock_client):
    mock_client.get_stock_by_barcode.return_value = {
        "product": {"id": 1, "name": "Milk"},
        "stock_amount": 3,
    }
    result = await stock_barcode(mock_client, "1234567890")
    mock_client.get_stock_by_barcode.assert_called_once_with("1234567890")
    assert "Milk" in result


async def test_stock_overview_empty(mock_client):
    mock_client.get_stock.return_value = []
    result = await stock_overview(mock_client)
    assert result == "No stock found."


async def test_stock_overview_format(mock_client):
    result = await stock_overview(mock_client)
    assert "Current stock:" in result
    assert "[1] Milk" in result


async def test_stock_add_quotes_name(mock_client):
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_add(mock_client, "Milk", 2.0)
        assert "'Milk'" in result


async def test_stock_consume_quotes_name(mock_client):
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_consume(mock_client, "Milk", 1.0)
        assert "'Milk'" in result


async def test_stock_search_uses_bracket_ids(mock_client):
    mock_client.get_objects.side_effect = [
        [{"id": 1, "name": "Milk"}, {"id": 2, "name": "Bread"}],
        [],
    ]
    result = await stock_search(mock_client, "Milk")
    assert "[1] Milk" in result


def _info(stock, opened, name="Minced beef"):
    return {
        "product": {"id": 7, "name": name},
        "stock_amount": stock,
        "stock_amount_opened": opened,
        "quantity_unit_stock": {"name": "Pack"},
        "location": {"name": "Freezer"},
        "next_due_date": "2026-12-01",
    }


async def test_stock_info_includes_unit_location_and_opened(mock_client):
    mock_client.get_stock_product.return_value = _info(4, 1)
    mock_client.get_stock_locations.return_value = [
        {"location_name": "Freezer", "amount": 3},
        {"location_name": "Fridge", "amount": 1},
        {"location_name": "Pantry", "amount": 4.4408920985006e-16},
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=7):
        result = await stock_info(mock_client, "Minced beef")
    assert "In stock: 4 Pack" in result
    assert "Unopened: 3" in result
    assert "Opened: 1" in result
    assert "Stock locations: Freezer 3, Fridge 1" in result
    assert "Pantry" not in result
    assert "Default location (where new stock goes, not necessarily where it is): Freezer" in result
    assert "Next best before: 2026-12-01" in result


@pytest.mark.parametrize(
    ("stock", "due", "shown"),
    [(2, "2999-12-31", "never"), (2, None, "unknown"), (0, "2026-12-01", "nothing in stock")],
)
async def test_stock_info_next_due_date_in_words(mock_client, stock, due, shown):
    info = _info(stock, 0)
    info["next_due_date"] = due
    mock_client.get_stock_product.return_value = info
    mock_client.get_stock_locations.return_value = []
    with patch("grocy_mcp.core.stock.resolve_product", return_value=7):
        result = await stock_info(mock_client, "Minced beef")
    assert result.endswith(f"Next best before: {shown}")


async def test_stock_open_already_open_is_refused_without_calling_api(mock_client):
    mock_client.get_stock_product.return_value = _info(1, 1)
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=7),
        pytest.raises(GrocyValidationError, match="unopened amount is 0"),
    ):
        await stock_open(mock_client, "Minced beef", 1.0)
    mock_client.open_stock.assert_not_called()


async def test_a_product_without_own_stock_is_refused_before_grocy_logs_a_booking(mock_client):
    info = _info(0, 0)
    info["product"]["no_own_stock"] = 1
    mock_client.get_stock_product.return_value = info
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        for attempt in (
            stock_add(mock_client, "Cheese", 1),
            stock_inventory(mock_client, "Cheese", 2),
        ):
            with pytest.raises(GrocyValidationError, match="no stock of its own"):
                await attempt
    mock_client.add_stock.assert_not_called()
    mock_client.inventory_stock.assert_not_called()


@pytest.mark.parametrize(
    ("amount", "moved"), [(5, True), (2, True), (1, False), (3, False), (4, False)]
)
async def test_part_of_a_product_without_own_stock_is_not_moved_as_grocy_would_lose_it(
    mock_client, amount, moved
):
    info = _info(5, 0)
    info["product"]["no_own_stock"] = 1
    mock_client.get_stock_product.return_value = info
    mock_client.get_stock_locations.return_value = [
        {"location_id": 2, "location_name": "Fridge", "amount": 5}
    ]
    mock_client.get_stock_entries.return_value = [
        {"id": 7, "location_id": 4, "amount": 1},
        {"id": 8, "location_id": 2, "amount": 2},
        {"id": 9, "location_id": 2, "amount": 3},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=3),
    ):
        if moved:
            await stock_transfer(mock_client, "Cheese", amount, "Freezer")
        else:
            with pytest.raises(GrocyValidationError, match="move all 5"):
                await stock_transfer(mock_client, "Cheese", amount, "Freezer")
    assert mock_client.transfer_stock.called is moved


async def test_stock_open_says_what_grocy_opened_before_it_failed(mock_client):
    mock_client.get_stock_product.side_effect = [_info(5, 1), _info(5, 2)]
    mock_client.open_stock.side_effect = GrocyValidationError("Destination location is gone")
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        outcome = await stock_open_outcome(mock_client, "Milk", 3)
    assert (outcome.ok, outcome.partial) == (False, True)
    assert "Opened 1 of" in outcome.message and "Destination location is gone" in outcome.message


@pytest.mark.parametrize("error", [GrocyValidationError, GrocyServerError])
async def test_stock_inventory_says_when_it_cannot_check_what_was_opened(mock_client, error):
    mock_client.get_stock_product.side_effect = [_info(5, 1), _info(5, 1), GrocyServerError("down")]
    mock_client.open_stock.side_effect = error("Destination location is gone")
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        pytest.raises(error, match="is gone Whether it opened some of the 2 all the same could"),
    ):
        await stock_inventory(mock_client, "Milk", 5, opened_amount=3)


@pytest.mark.parametrize("error", [GrocyValidationError, GrocyServerError])
async def test_stock_inventory_says_what_grocy_opened_before_it_failed(mock_client, error):
    mock_client.get_stock_product.side_effect = [_info(5, 1), _info(5, 1), _info(5, 3)]
    mock_client.open_stock.side_effect = error("Destination location is gone")
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        outcome = await stock_inventory_outcome(mock_client, "Milk", 5, opened_amount=3)
    assert (outcome.ok, outcome.partial) == (False, True)
    assert "Of the 2 to open, 2 were opened before Grocy failed: Destination" in outcome.message


async def test_stock_open_refused_by_grocy_gives_its_reason(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_stock_product.return_value = _info(2, 0)
    mock_client.open_stock.side_effect = GrocyValidationError("Product can't be opened")
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=7),
        pytest.raises(GrocyValidationError) as refused,
    ):
        await stock_open(mock_client, "Minced beef", 1.0)
    assert "refused to open 1 of 'Minced beef'" in str(refused.value)
    assert "Product can't be opened" in str(refused.value)


async def test_stock_levels_includes_zero_stock_and_filters(mock_client):
    from grocy_mcp.core.stock import stock_levels_data

    mock_client.get_stock.return_value = [{"product_id": 1, "amount": 3, "amount_aggregated": 3}]

    async def get_objects(entity, query=None):
        return {
            "products": [
                {
                    "id": 1,
                    "name": "Milk",
                    "qu_id_stock": 1,
                    "location_id": 1,
                    "product_group_id": 5,
                    "userfields": {"high_churn": "1"},
                },
                {
                    "id": 2,
                    "name": "Cooking cream",
                    "qu_id_stock": 1,
                    "location_id": 2,
                    "product_group_id": 6,
                    "userfields": {"high_churn": "0"},
                },
                {"id": 3, "name": "Old", "active": 0, "qu_id_stock": 1},
            ],
            "quantity_units": [{"id": 1, "name": "Pack"}],
            "locations": [{"id": 1, "name": "Fridge"}, {"id": 2, "name": "Pantry"}],
            "product_groups": [{"id": 5, "name": "Dairy"}, {"id": 6, "name": "Cooking"}],
        }[entity]

    mock_client.get_objects.side_effect = get_objects

    rows = await stock_levels_data(mock_client)
    cream = next(r for r in rows if r["name"] == "Cooking cream")
    assert cream["amount"] == 0
    assert cream["stock_unit"] == "Pack"
    assert cream["default_location"] == "Pantry"
    assert all(r["name"] != "Old" for r in rows)

    assert [r["name"] for r in await stock_levels_data(mock_client, high_churn=True)] == ["Milk"]
    by_group = await stock_levels_data(mock_client, product_group="cooking")
    assert [r["name"] for r in by_group] == ["Cooking cream"]


async def test_stock_levels_reports_aggregated_amount_for_parent(mock_client):
    from grocy_mcp.core.stock import stock_levels_data

    mock_client.get_stock.return_value = [
        {"product_id": 10, "amount": 0, "amount_aggregated": 4},
        {"product_id": 11, "amount": 4, "amount_aggregated": 4},
    ]

    async def get_objects(entity, query=None):
        return {
            "products": [
                {"id": 10, "name": "Pasta", "qu_id_stock": 1},
                {"id": 11, "name": "Penne", "qu_id_stock": 1, "parent_product_id": 10},
                {"id": 12, "name": "Empty", "qu_id_stock": 1},
            ],
            "quantity_units": [{"id": 1, "name": "Pack"}],
            "locations": [],
        }[entity]

    mock_client.get_objects.side_effect = get_objects

    rows = {r["name"]: r for r in await stock_levels_data(mock_client)}
    assert rows["Pasta"]["amount"] == 0
    assert rows["Pasta"]["amount_aggregated"] == 4
    assert rows["Penne"]["amount_aggregated"] == 4
    assert rows["Empty"]["amount_aggregated"] == 0


@pytest.mark.parametrize("price", [float("nan"), float("inf"), -0.5])
async def test_stock_add_rejects_non_finite_or_negative_price(mock_client, price):
    from grocy_mcp.exceptions import GrocyValidationError

    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1) as resolve,
        pytest.raises(GrocyValidationError, match="price"),
    ):
        await stock_add(mock_client, "Beef", 1.0, price=price)
    resolve.assert_not_called()
    mock_client.add_stock.assert_not_called()


@pytest.mark.parametrize("value", ["20270131", "2027-W04-7", "2027-1-31", "31/01/2027"])
async def test_stock_add_rejects_non_strict_dates(mock_client, value):
    from grocy_mcp.exceptions import GrocyValidationError

    with pytest.raises(GrocyValidationError, match="YYYY-MM-DD"):
        await stock_add(mock_client, "Beef", 1.0, best_before_date=value)
    mock_client.add_stock.assert_not_called()


async def test_stock_add_passes_purchased_date_store_and_location_name(mock_client):
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=4) as resolve_loc,
    ):
        await stock_add(
            mock_client,
            "Beef",
            1.0,
            location="Freezer",
            purchased_date="2026-11-07",
            shopping_location_id=2,
        )
    resolve_loc.assert_called_once_with(mock_client, "Freezer")
    mock_client.add_stock.assert_called_once_with(
        1, 1.0, location_id=4, purchased_date="2026-11-07", shopping_location_id=2
    )


@pytest.mark.parametrize(
    ("note", "sent"), [(" from the market ", {"note": "from the market"}), ("  ", {})]
)
async def test_stock_add_stores_a_note_and_leaves_a_blank_one_out(mock_client, note, sent):
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        await stock_add(mock_client, "Beef", 1.0, note=note)

    mock_client.add_stock.assert_called_once_with(1, 1.0, **sent)


async def test_stock_add_rejects_location_and_location_id_together(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    with pytest.raises(GrocyValidationError, match="either location or location_id"):
        await stock_add(mock_client, "Beef", 1.0, location="Freezer", location_id=4)
    mock_client.add_stock.assert_not_called()


async def test_stock_add_rejects_store_and_store_id_together(mock_client):
    with pytest.raises(GrocyValidationError, match="either shopping_location or"):
        await stock_add(
            mock_client, "Beef", 1.0, shopping_location="Market", shopping_location_id=2
        )
    mock_client.add_stock.assert_not_called()


async def test_stock_add_rejects_bad_purchased_date(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    with pytest.raises(GrocyValidationError, match="purchased_date"):
        await stock_add(mock_client, "Beef", 1.0, purchased_date="20261107")
    mock_client.add_stock.assert_not_called()


async def test_stock_transfer_uses_explicit_from_location(mock_client):
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", side_effect=[2, 7]),
    ):
        await stock_transfer(mock_client, "Milk", 1.0, "Fridge", from_location="Pantry")
    mock_client.get_stock_locations.assert_not_called()
    mock_client.transfer_stock.assert_called_once_with(1, 1.0, 2, 7)


async def test_stock_transfer_does_not_count_a_location_with_only_float_residue(mock_client):
    mock_client.get_stock_locations.return_value = [
        {"location_id": 2, "location_name": "Fridge", "amount": 2.2e-16},
        {"location_id": 4, "location_name": "Freezer", "amount": 5},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=3),
    ):
        await stock_transfer(mock_client, "Milk", 1.0, "Pantry")
    mock_client.transfer_stock.assert_awaited_once_with(1, 1.0, 3, 4)


async def test_stock_transfer_ambiguous_source_asks_for_from_location(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_stock_locations.return_value = [
        {"location_id": 5, "location_name": "Pantry", "amount": 3},
        {"location_id": 6, "location_name": "Freezer", "amount": 1},
        {"location_id": 7, "location_name": "Empty", "amount": 0},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=2),
        pytest.raises(GrocyValidationError, match=r"Pantry \(3\), Freezer \(1\).*from_location"),
    ):
        await stock_transfer(mock_client, "Milk", 1.0, "Fridge")
    mock_client.transfer_stock.assert_not_called()


async def test_stock_transfer_without_stock_is_a_clear_error(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_stock_locations.return_value = []
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=2),
        pytest.raises(GrocyValidationError, match="no stock to transfer"),
    ):
        await stock_transfer(mock_client, "Milk", 1.0, "Fridge")


async def test_stock_transfer_of_one_entry_names_it_as_grocy_does(mock_client):
    mock_client.get_stock_entries.return_value = [
        _entry(id=24, location_id=2, stock_id="65a1f"),
        _entry(id=25, location_id=4, amount=3, stock_id="65b2e"),
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=6),
    ):
        result = await stock_transfer(mock_client, "Beef", 2.0, "Cellar", entry_id=25)

    # the entry's own location is the source, and Grocy takes its string stock_id
    mock_client.transfer_stock.assert_awaited_once_with(1, 2.0, 6, 4, "65b2e")
    mock_client.get_stock_locations.assert_not_called()
    assert result == "Transferred 2.0 of 'Beef' (stock entry 25) to location 'Cellar'."


@pytest.mark.parametrize(
    ("entry_id", "amount", "from_location", "message"),
    [
        (99, 1.0, None, "Stock entry 99 is not stock of 'Beef' any more"),
        (25, 1.0, "Fridge", "Stock entry 25 is not in location 'Fridge'"),
        (25, 3.5, None, "Stock entry 25 holds 3, less than 3.5"),
        (26, 1.0, None, "Grocy cannot move stock entry 26 alone: entries 26, 27 share"),
    ],
)
async def test_stock_transfer_of_one_entry_refuses_what_grocy_would_not_do(
    mock_client, entry_id, amount, from_location, message
):
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_stock_entries.return_value = [
        _entry(id=25, location_id=4, amount=3, stock_id="a"),
        # a part moved away and back, or an undo, keeps the stock_id of its entry
        _entry(id=26, location_id=4, stock_id="b"),
        _entry(id=27, location_id=4, stock_id="b"),
        _entry(id=28, location_id=6, stock_id="a"),  # elsewhere: Grocy does not take it
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", side_effect=[6, 2]),
        pytest.raises(GrocyValidationError, match=message),
    ):
        await stock_transfer(
            mock_client, "Beef", amount, "Cellar", from_location=from_location, entry_id=entry_id
        )
    mock_client.transfer_stock.assert_not_called()


async def test_stock_inventory_reports_split(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 3, "stock_amount_opened": 1},
        {"stock_amount": 2, "stock_amount_opened": 1},
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Milk", 2.0)
    mock_client.inventory_stock.assert_called_once_with(1, 2.0)
    assert "unopened 1, opened 1" in result
    mock_client.open_stock.assert_not_called()


async def test_stock_inventory_opens_missing_units_to_match_opened_amount(mock_client):
    # Grocy dropped the opened unit first: 2 in stock, none opened
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 3, "stock_amount_opened": 1},
        {"stock_amount": 2, "stock_amount_opened": 0},
        {"stock_amount": 2, "stock_amount_opened": 1},
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Milk", 2.0, opened_amount=1)
    mock_client.open_stock.assert_called_once_with(1, 1)
    assert "unopened 1, opened 1" in result


async def test_stock_inventory_cannot_unopen(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 3, "stock_amount_opened": 2},
        {"stock_amount": 2, "stock_amount_opened": 2},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        pytest.raises(GrocyValidationError) as error,
    ):
        await stock_inventory(mock_client, "Milk", 2.0, opened_amount=1)
    mock_client.open_stock.assert_not_called()
    assert "cannot un-open" in str(error.value)


@pytest.mark.parametrize("opened", [-1, 3, float("nan")])
async def test_stock_inventory_rejects_bad_opened_amount_before_any_request(mock_client, opened):
    from grocy_mcp.exceptions import GrocyValidationError

    with pytest.raises(GrocyValidationError, match="opened_amount"):
        await stock_inventory(mock_client, "Milk", 2.0, opened_amount=opened)
    mock_client.inventory_stock.assert_not_called()


async def test_stock_inventory_skips_inventory_when_amount_unchanged(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 2, "stock_amount_opened": 0},
        {"stock_amount": 2, "stock_amount_opened": 0},
        {"stock_amount": 2, "stock_amount_opened": 1},
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Milk", 2.0, opened_amount=1)
    mock_client.inventory_stock.assert_not_called()
    mock_client.open_stock.assert_called_once_with(1, 1)
    assert "unopened 1, opened 1" in result


async def test_stock_inventory_books_the_stock_it_adds_with_the_details_given(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 1, "stock_amount_opened": 0},
        {"stock_amount": 3, "stock_amount_opened": 0},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=4) as resolve_loc,
    ):
        result = await stock_inventory(
            mock_client,
            "Milk",
            3.0,
            price=2.25,
            best_before_date="2027-05-05",
            location="Freezer",
            purchased_date="2026-12-10",
            note=" found in the cellar ",
        )
    resolve_loc.assert_called_once_with(mock_client, "Freezer")
    mock_client.inventory_stock.assert_called_once_with(
        1,
        3.0,
        price=2.25,
        best_before_date="2027-05-05",
        location_id=4,
        purchased_date="2026-12-10",
        note="found in the cellar",
    )
    assert "Inventory updated" in result and "not used" not in result


@pytest.mark.parametrize(
    ("before", "written"), [(3, True), (2, False)], ids=["lowered", "unchanged"]
)
async def test_stock_inventory_says_the_details_were_not_used_unless_it_adds_stock(
    mock_client, before, written
):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": before, "stock_amount_opened": 0},
        {"stock_amount": 2, "stock_amount_opened": 0},
    ]
    mock_client.get_stock_locations.return_value = []
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Milk", 2.0, price=1.5, shopping_location_id=2)
    assert mock_client.inventory_stock.called is written
    assert (
        "The price and store given were not used: they apply only to stock an inventory adds."
        in result
    )


@pytest.mark.parametrize(
    ("details", "message"),
    [
        ({"price": -0.5}, "price"),
        ({"price": float("nan")}, "price"),
        ({"best_before_date": "2027-1-31"}, "best_before_date must be formatted as YYYY-MM-DD"),
        ({"purchased_date": "10.12.2026"}, "purchased_date must be formatted as YYYY-MM-DD"),
        ({"location": "Freezer", "location_id": 4}, "either location or location_id"),
        (
            {"shopping_location": "Market", "shopping_location_id": 2},
            "either shopping_location or shopping_location_id",
        ),
    ],
)
async def test_stock_inventory_refuses_bad_details_before_any_request(
    mock_client, details, message
):
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1) as resolve,
        pytest.raises(GrocyValidationError, match=message),
    ):
        await stock_inventory(mock_client, "Milk", 2.0, **details)
    resolve.assert_not_called()
    mock_client.inventory_stock.assert_not_called()


@pytest.mark.parametrize(
    ("book", "unknown", "message"),
    [
        (
            lambda c: stock_add(c, "1", 1.0, best_before_date="2027-01-01", location="999"),
            "/objects/locations/999",
            "Location 999 does not exist",
        ),
        (
            lambda c: stock_add(c, "1", 1.0, location=" 999 "),
            "/objects/locations/999",
            "Location 999 does not exist",
        ),
        (
            lambda c: stock_add(c, "1", 1.0, shopping_location_id=999),
            "/objects/shopping_locations/999",
            r"Store \(shopping location\) 999 does not exist",
        ),
        (
            lambda c: stock_inventory(c, "1", 5.0, best_before_date="2027-01-01", location_id=999),
            "/objects/locations/999",
            "Location 999 does not exist",
        ),
        (
            lambda c: stock_inventory(c, "1", 5.0, shopping_location_id=999),
            "/objects/shopping_locations/999",
            r"Store \(shopping location\) 999 does not exist",
        ),
        (
            lambda c: stock_inventory(c, "1", 5.0, shopping_location=" 999 "),
            "/objects/shopping_locations/999",
            r"Store \(shopping location\) 999 does not exist",
        ),
    ],
    ids=[
        "add-location",
        "add-location-as-spaced-digits",
        "add-store",
        "inventory-location",
        "inventory-store",
        "inventory-store-as-spaced-digits",
    ],
)
async def test_new_stock_is_not_booked_to_a_location_or_store_that_does_not_exist(
    base_url, api_key, mock_api, book, unknown, message
):
    # Grocy would store either ID as given; no write route exists, so a write fails the test
    mock_api.get(unknown).mock(
        return_value=httpx.Response(404, json={"error_message": "Object not found"})
    )
    async with GrocyClient(base_url, api_key) as client:
        with (
            patch("grocy_mcp.core.stock.resolve_product", return_value=1),
            pytest.raises(GrocyNotFoundError, match=message),
        ):
            await book(client)


async def test_a_location_found_by_name_is_not_looked_up_again(base_url, api_key, mock_api):
    # no route for /objects/locations/4: a second lookup would fail the test
    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, json=_info(0, 0)))
    add = mock_api.post("/stock/products/1/add").mock(return_value=httpx.Response(200, json=[]))
    async with GrocyClient(base_url, api_key) as client:
        with (
            patch("grocy_mcp.core.stock.resolve_product", return_value=1),
            patch("grocy_mcp.core.stock.resolve_location", return_value=4),
        ):
            await stock_add(client, "1", 1.0, location="Freezer")
    assert add.called


_STORES = [{"id": 1, "name": "Local Supermarket"}, {"id": 2, "name": "Farmers Market"}]


@pytest.mark.parametrize(
    ("book", "route", "amounts"),
    [
        (
            lambda c: stock_add(c, "1", 1.0, shopping_location="farmers  market"),
            "/stock/products/1/add",
            [0],
        ),
        (
            lambda c: stock_inventory(c, "1", 5.0, shopping_location="Farmers Market"),
            "/stock/products/1/inventory",
            [3, 5],
        ),
    ],
    ids=["add", "inventory"],
)
async def test_a_store_found_by_name_is_booked_by_its_id_and_not_looked_up_again(
    base_url, api_key, mock_api, book, route, amounts
):
    # no route for /objects/shopping_locations/2: a second lookup would fail the test
    mock_api.get("/objects/shopping_locations").mock(return_value=httpx.Response(200, json=_STORES))
    if amounts:  # the add reads the amount before, the inventory before and after
        mock_api.get("/stock/products/1").mock(
            side_effect=[
                httpx.Response(200, json={"stock_amount": a, "stock_amount_opened": 0})
                for a in amounts
            ]
        )
    write = mock_api.post(route).mock(return_value=httpx.Response(200, json=[]))
    async with GrocyClient(base_url, api_key) as client:
        with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
            await book(client)
    assert json.loads(write.calls.last.request.content)["shopping_location_id"] == 2


async def test_a_store_name_that_matches_none_is_refused_with_candidates(
    base_url, api_key, mock_api
):
    mock_api.get("/objects/shopping_locations").mock(return_value=httpx.Response(200, json=_STORES))
    async with GrocyClient(base_url, api_key) as client:
        with (
            patch("grocy_mcp.core.stock.resolve_product", return_value=1),
            pytest.raises(GrocyResolveError, match=r"No store is named 'Farmers'.*\(2\)"),
        ):
            await stock_add(client, "1", 1.0, shopping_location="Farmers")


class _FakeStockClient:
    """Tiny stateful stand-in for Grocy: one product with a total and an opened count."""

    def __init__(self, total, opened):
        self.total, self.opened = total, opened
        self.open_calls = []

    async def get_stock_product(self, product_id):
        await asyncio.sleep(0)
        return {"stock_amount": self.total, "stock_amount_opened": self.opened}

    async def inventory_stock(self, product_id, new_amount):
        await asyncio.sleep(0)
        removed = self.total - new_amount
        self.opened = max(self.opened - removed, 0)
        self.total = new_amount

    async def get_stock_locations(self, product_id):
        await asyncio.sleep(0)
        return [{"location_id": 2, "location_name": "Fridge", "amount": self.total}]

    async def open_stock(self, product_id, amount):
        await asyncio.sleep(0)
        self.open_calls.append(amount)
        self.opened += amount


async def test_stock_inventory_overlapping_calls_do_not_double_open():
    client = _FakeStockClient(total=3, opened=0)
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        results = await asyncio.gather(
            stock_inventory(client, "Milk", 2.0, opened_amount=1),
            stock_inventory(client, "Milk", 2.0, opened_amount=1),
        )
    assert client.opened == 1
    assert client.open_calls == [1]
    assert all("unopened 1, opened 1" in r for r in results)


async def test_stock_inventory_reports_actual_split_when_opening_fails(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 3, "stock_amount_opened": 1},
        {"stock_amount": 2, "stock_amount_opened": 0},
        {"stock_amount": 2, "stock_amount_opened": 0},
    ]
    mock_client.open_stock.side_effect = GrocyValidationError("Validation error: boom")
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        pytest.raises(GrocyValidationError) as error,
    ):
        await stock_inventory(mock_client, "Milk", 2.0, opened_amount=1)
    assert "unopened 2, opened 0" in str(error.value)
    assert "inventory was applied" in str(error.value)
    assert "boom" in str(error.value)


async def test_stock_inventory_rereads_split_after_opening(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 3, "stock_amount_opened": 0},
        {"stock_amount": 2, "stock_amount_opened": 0},
        {"stock_amount": 2, "stock_amount_opened": 2},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        pytest.raises(GrocyValidationError) as error,
    ):
        await stock_inventory(mock_client, "Milk", 2.0, opened_amount=1)
    assert "unopened 0, opened 2" in str(error.value)
    assert "cannot un-open" in str(error.value)


def test_stock_inventory_locks_work_across_successive_event_loops():
    def run_once():
        client = _FakeStockClient(total=3, opened=0)

        async def both():
            with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
                return await asyncio.gather(
                    stock_inventory(client, "Milk", 2.0, opened_amount=1),
                    stock_inventory(client, "Milk", 2.0, opened_amount=1),
                )

        asyncio.run(both())
        return client

    assert run_once().opened == 1
    assert run_once().opened == 1


def test_stock_inventory_locks_are_not_retained_after_use():
    import gc

    from grocy_mcp.core import stock as stock_module

    client = _FakeStockClient(total=3, opened=0)

    async def both():
        with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
            await asyncio.gather(
                stock_inventory(client, "Milk", 2.0, opened_amount=1),
                stock_inventory(client, "Milk", 2.0, opened_amount=1),
            )

    asyncio.run(both())
    gc.collect()
    assert all(len(locks) == 0 for locks in stock_module._product_locks.values())


async def test_stock_overview_rounds_and_hides_float_noise_rows(mock_client):
    mock_client.get_stock.return_value = [
        {"product_id": 1, "amount": 1.0000000000000007, "product": {"name": "Paper towel"}},
        {"product_id": 2, "amount": 4.4408920985006e-16, "product": {"name": "Phantom"}},
        {"product_id": 3, "amount": 12.345678, "product": {"name": "Flour"}},
    ]
    result = await stock_overview(mock_client)
    assert "Paper towel — 1" in result
    assert "1.0000000" not in result
    assert "Phantom" not in result
    assert "Flour — 12.345678" in result
    assert "(1 zero-amount row hidden)" in result


async def test_stock_levels_rounds_amounts(mock_client):
    from grocy_mcp.core.stock import stock_levels_data

    mock_client.get_stock.return_value = [
        {"product_id": 1, "amount": 1.0000000000000007, "amount_aggregated": 1.0000000000000007}
    ]

    async def get_objects(entity, query=None):
        return {
            "products": [{"id": 1, "name": "Paper towel", "qu_id_stock": 1}],
            "quantity_units": [{"id": 1, "name": "Roll"}],
            "locations": [],
        }[entity]

    mock_client.get_objects.side_effect = get_objects
    rows = await stock_levels_data(mock_client)
    assert rows[0]["amount"] == 1.0
    assert rows[0]["amount_aggregated"] == 1.0


async def test_stock_info_does_not_cut_significant_digits(mock_client):
    mock_client.get_stock_product.return_value = {
        "product": {"name": "Flour"},
        "stock_amount": 1234567.0,
        "stock_amount_opened": 0,
    }
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_info(mock_client, "Flour")
    assert "In stock: 1234567 " in result
    assert "e+" not in result


def _location_client(mock_client):
    async def get_objects(entity, query=None):
        return {
            "stock_current_locations": [
                {
                    "product_id": 1,
                    "amount": 3,
                    "location_id": 4,
                    "location_name": "Freezer",
                    "location_is_freezer": 1,
                },
                {
                    "product_id": 1,
                    "amount": 1.0000000000000002,
                    "location_id": 2,
                    "location_name": "Fridge",
                    "location_is_freezer": 0,
                },
                {
                    "product_id": 2,
                    "amount": 2,
                    "location_id": 2,
                    "location_name": "Fridge",
                    "location_is_freezer": 0,
                },
                {
                    "product_id": 2,
                    "amount": 4.4408920985006e-16,
                    "location_id": 3,
                    "location_name": "Pantry",
                    "location_is_freezer": 0,
                },
            ],
            "products": [
                {"id": 1, "name": "Minced beef", "qu_id_stock": 7},
                {"id": 2, "name": "Milk", "qu_id_stock": 7},
            ],
            "quantity_units": [{"id": 7, "name": "Pack"}],
            "locations": [
                {"id": 2, "name": "Fridge"},
                {"id": 3, "name": "Pantry"},
                {"id": 4, "name": "Freezer"},
            ],
        }[entity]

    mock_client.get_objects.side_effect = get_objects
    return mock_client


async def test_stock_by_location_lists_names_amounts_and_skips_noise(mock_client):
    from grocy_mcp.core.stock import stock_by_location_data

    rows = await stock_by_location_data(_location_client(mock_client))
    assert [(r["location"], r["name"], r["amount"]) for r in rows] == [
        ("Freezer", "Minced beef", 3.0),
        ("Fridge", "Milk", 2.0),
        ("Fridge", "Minced beef", 1.0),
    ]
    assert rows[0]["stock_unit"] == "Pack"
    assert rows[0]["is_freezer"] is True


async def test_stock_by_location_filters_by_name_and_freezer(mock_client):
    from grocy_mcp.core.stock import stock_by_location_data

    client = _location_client(mock_client)
    fridge = await stock_by_location_data(client, location="Fridge")
    assert {r["location"] for r in fridge} == {"Fridge"}
    freezer = await stock_by_location_data(client, freezer_only=True)
    assert [r["name"] for r in freezer] == ["Minced beef"]


async def test_stock_levels_location_filter_adds_amount_in_location(mock_client):
    from grocy_mcp.core.stock import stock_levels_data

    client = _location_client(mock_client)
    mock_client.get_stock.return_value = [
        {"product_id": 1, "amount": 4, "amount_aggregated": 4},
        {"product_id": 2, "amount": 2, "amount_aggregated": 2},
    ]
    rows = await stock_levels_data(client, location="Freezer")
    assert [(r["name"], r["amount"], r["amount_in_location"]) for r in rows] == [
        ("Minced beef", 4.0, 3.0)
    ]


async def test_stock_consume_from_location_passes_location_id(mock_client):
    mock_client.get_stock_locations.return_value = [
        {"location_id": 4, "location_name": "Freezer", "amount": 2},
        {"location_id": 2, "location_name": "Fridge", "amount": 1},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=4),
    ):
        result = await stock_consume(mock_client, "Beef", 2.0, from_location="Freezer")
    mock_client.consume_stock.assert_called_once_with(1, 2.0, exact_amount=True, location_id=4)
    assert "from 'Freezer'" in result


async def test_stock_consume_from_location_with_too_little_lists_where_stock_is(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_stock_locations.return_value = [
        {"location_id": 4, "location_name": "Freezer", "amount": 1},
        {"location_id": 2, "location_name": "Fridge", "amount": 3},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=4),
        pytest.raises(GrocyValidationError, match=r"holds 1\. Stock is at: Freezer 1, Fridge 3"),
    ):
        await stock_consume(mock_client, "Beef", 2.0, from_location="Freezer")
    mock_client.consume_stock.assert_not_called()


async def test_stock_consume_from_location_without_stock_there(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_stock_locations.return_value = [
        {"location_id": 2, "location_name": "Fridge", "amount": 3}
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=4),
        pytest.raises(GrocyValidationError, match=r"holds 0\. Stock is at: Fridge 3"),
    ):
        await stock_consume(mock_client, "Beef", 1.0, from_location="Freezer")


async def test_stock_consume_spoiled_flag(mock_client):
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_consume(mock_client, "Milk", 1.0, spoiled=True)
    mock_client.consume_stock.assert_called_once_with(1, 1.0, exact_amount=True, spoiled=True)
    assert "spoiled" in result


def _entry(**over):
    entry = {
        "id": 24,
        "product_id": 1,
        "amount": 2,
        "best_before_date": "2026-11-07",
        "purchased_date": "2026-11-07",
        "price": None,
        "open": 0,
        "location_id": 2,
        "shopping_location_id": None,
    }
    entry.update(over)
    return entry


async def test_stock_edit_entry_sends_full_entry_with_changes(mock_client):
    from grocy_mcp.core.stock import stock_edit_entry

    mock_client.get_stock_entry.return_value = _entry(shopping_location_id=2, note="from market")
    mock_client.get_objects.return_value = [{"id": 4, "name": "Freezer"}]
    with patch("grocy_mcp.core.stock.resolve_location", return_value=4):
        result = await stock_edit_entry(
            mock_client, 24, price=15.5, best_before_date="2027-01-31", location="Freezer"
        )
    mock_client.update_stock_entry.assert_called_once_with(
        24,
        {
            "amount": 2,
            "best_before_date": "2027-01-31",
            "purchased_date": "2026-11-07",
            "location_id": 4,
            "open": 0,
            "shopping_location_id": 2,
            "note": "from market",
            "price": 15.5,
        },
    )
    assert "price None -> 15.5" in result
    assert "best_before_date 2026-11-07 -> 2027-01-31" in result


async def test_stock_edit_entry_open_flag(mock_client):
    from grocy_mcp.core.stock import stock_edit_entry

    mock_client.get_stock_entry.return_value = _entry()
    await stock_edit_entry(mock_client, 24, open=True)
    assert mock_client.update_stock_entry.call_args.args[1]["open"] == 1


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({}, "at least one field"),
        ({"amount": 0}, "greater than 0"),
        ({"amount": float("nan")}, "greater than 0"),
        ({"price": -1}, "price"),
        ({"price": float("inf")}, "price"),
        ({"best_before_date": "20270131"}, "best_before_date"),
        ({"purchased_date": "tomorrow"}, "purchased_date"),
    ],
)
async def test_stock_edit_entry_validates_before_any_request(mock_client, kwargs, message):
    from grocy_mcp.core.stock import stock_edit_entry
    from grocy_mcp.exceptions import GrocyValidationError

    with pytest.raises(GrocyValidationError, match=message):
        await stock_edit_entry(mock_client, 24, **kwargs)
    mock_client.get_stock_entry.assert_not_called()
    mock_client.update_stock_entry.assert_not_called()


async def test_stock_undo_calls_client_and_explains_failure(mock_client):
    from grocy_mcp.core.stock import stock_undo
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_object.return_value = {"id": 17, "product_id": 1}
    assert "Undid booking 17" in await stock_undo(mock_client, 17)
    mock_client.get_object.assert_called_once_with("stock_log", 17)
    mock_client.undo_booking.assert_called_once_with(17)

    mock_client.undo_booking.side_effect = GrocyValidationError("Validation error: gone")
    with pytest.raises(GrocyValidationError, match="may already be undone"):
        await stock_undo(mock_client, 17)


@pytest.mark.parametrize(
    ("left", "said"),
    [
        ([1.0], None),
        ([2.0], "removed 2 from stock, not the 1"),  # a second, equal add went to the same entry
        ([0.25, 0.5], "removed 0.75 from stock, not the 1"),  # partly consumed, the rest split
        ([], "removed 0 from stock, not the 1"),
    ],
)
async def test_stock_undo_of_an_add_names_the_amount_grocy_really_removes(mock_client, left, said):
    from grocy_mcp.core.stock import stock_undo

    mock_client.get_object.return_value = {
        "id": 17,
        "product_id": 1,
        "transaction_type": "purchase",
        "amount": 1,
        "stock_id": "6b2bd39798394",
    }
    # read before the undo: afterwards the entry is gone
    mock_client.get_objects.side_effect = lambda *_: (
        [] if mock_client.undo_booking.called else [{"amount": amount} for amount in left]
    )
    result = await stock_undo(mock_client, 17)
    mock_client.undo_booking.assert_called_once_with(17)
    if said is None:
        assert result == "Undid booking 17."
    else:
        assert said in result


async def test_stock_undo_of_an_unknown_booking_is_a_clear_error(mock_client):
    from grocy_mcp.core.stock import stock_undo
    from grocy_mcp.exceptions import GrocyNotFoundError, GrocyValidationError

    mock_client.get_object.side_effect = GrocyNotFoundError("Not found: x")
    with pytest.raises(GrocyValidationError, match="does not exist"):
        await stock_undo(mock_client, 999)
    mock_client.undo_booking.assert_not_called()


class _FakeTransactionClient:
    """Bookings that Grocy undoes newest first, one by one, until one in `blocked`."""

    def __init__(self, *rows, stock=(), left=(), blocked=(), error=None, unreadable_after=False):
        self.rows = [
            {"undone": 0, "transaction_id": "6b2e", "transaction_type": "consume", **row}
            for row in rows
        ]
        self.stock, self.left, self.blocked, self.error = stock, left, blocked, error
        self.unreadable = False
        self.unreadable_after = unreadable_after
        self.reads: list[str] = []
        self.running: set[int] = set()

    async def get_object(self, entity, obj_id):
        return next(dict(row) for row in self.rows if row["id"] == obj_id)

    async def get_objects(self, entity, query=None):
        from grocy_mcp.core.stock import _product_lock

        await asyncio.sleep(0)
        self.reads.append(entity)
        if entity == "products":
            return [{"id": 1, "name": "Flour"}, {"id": 9, "name": "Milk"}]
        if entity == "locations":
            names = {2: "Fridge", 4: "Freezer", 5: "Cellar", 6: "Garage"}
            return [{"id": key, "name": name} for key, name in names.items()]
        if entity == "stock":
            assert _product_lock(int(query.removeprefix("product_id="))).locked()
            if any(row["undone"] for row in self.rows):
                if self.unreadable_after:
                    raise GrocyServerError("Connection failed")
                return [dict(row) for row in self.left]
        if self.unreadable:
            raise GrocyServerError("Connection failed")
        field, value = query.split("=")
        rows = self.rows if entity == "stock_log" else self.stock
        return [dict(row) for row in rows if str(row[field]) == value]

    async def undo_booking(self, booking_id):
        booking = await self.get_object("stock_log", booking_id)
        for row in self.rows:
            pair = booking.get("correlation_id")
            if row["id"] == booking_id or (pair and row.get("correlation_id") == pair):
                row["undone"] = 1

    async def undo_transaction(self, transaction_id):
        todo = [r for r in self.rows if r["transaction_id"] == transaction_id and not r["undone"]]
        products = {row["product_id"] for row in todo}
        assert not products & self.running, "two undos of one product overlap"
        self.running |= products
        await asyncio.sleep(0.01)
        self.running -= products
        for row in sorted(todo, key=lambda r: -r["id"]):
            if row["id"] in self.blocked:
                if self.error:
                    raise GrocyServerError("timed out")
                raise GrocyValidationError("subsequent dependent bookings")
            row["undone"] = 1
        if self.error:
            self.unreadable = self.error == "unreadable"
            raise GrocyServerError("timed out")


_RECIPE = (
    {"id": 20, "product_id": 1, "amount": -1, "recipe_id": 4},
    {"id": 21, "product_id": 9, "amount": -2, "recipe_id": 4},
    {"id": 22, "product_id": 9, "amount": -0.5, "recipe_id": 4},
)


async def test_undo_of_a_transaction_lists_every_booking_it_undid():
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient({**_RECIPE[0], "undone": 1}, *_RECIPE[1:])
    # by a booking undone before: the others of its transaction are still undone
    lines = (await stock_undo(client, 20, whole_transaction=True)).splitlines()
    assert lines[1:3] == ["  [22] Milk — consume -0.5", "  [21] Milk — consume -2"]
    assert "Undone already before this: 20." in lines
    with pytest.raises(GrocyValidationError, match="undone already"):
        await stock_undo(client, 20, whole_transaction=True)


async def test_undo_of_a_transaction_that_stops_says_what_was_and_was_not_undone():
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient(*_RECIPE, blocked={21})
    with pytest.raises(GrocyValidationError) as error:
        await stock_undo(client, 20, whole_transaction=True)
    undone, missing = str(error.value).split("Not undone:")
    assert "[22]" in undone and "[21]" not in undone and "[20]" not in undone
    assert "[21]" in missing and "[20]" in missing and "[22]" not in missing
    assert "stopped at booking 21" in missing


async def test_undo_of_a_transaction_cut_off_halfway_does_not_say_that_grocy_stopped():
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient(*_RECIPE, blocked={21}, error="timeout")
    with pytest.raises(GrocyServerError) as error:
        await stock_undo(client, 20, whole_transaction=True)
    undone, missing = str(error.value).split("Not undone:")
    assert "[22]" in undone and "[21]" in missing and "[20]" in missing
    assert "may still be undoing" in missing and "stopped at" not in missing


@pytest.mark.parametrize(
    ("error", "said"),
    [("timeout", "All bookings of the transaction are undone"), ("unreadable", "not be checked")],
)
async def test_undo_of_a_transaction_without_an_answer_is_read_again(error, said):
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient(*_RECIPE, error=error)
    with pytest.raises(GrocyServerError, match=said):
        await stock_undo(client, 20, whole_transaction=True)


async def test_undo_of_a_transaction_names_the_amount_removed_for_each_add():
    from grocy_mcp.core.stock import stock_undo

    add = {"product_id": 1, "amount": 1, "transaction_type": "purchase"}
    client = _FakeTransactionClient(
        {**add, "id": 30, "stock_id": "xa"},
        {**add, "id": 31, "stock_id": "xb"},
        {**add, "id": 32, "stock_id": "xc"},
        stock=[
            {"product_id": 1, "stock_id": "xa", "amount": 1},
            {"product_id": 1, "stock_id": "xb", "amount": 0.25},
            {"product_id": 1, "stock_id": "xb", "amount": 0.5},
        ],
    )
    lines = (await stock_undo(client, 30, whole_transaction=True)).splitlines()
    assert lines[1].endswith("(Grocy removed 0 from stock)")
    assert lines[2].endswith("(Grocy removed 0.75 from stock)")
    assert lines[3] == "  [30] Flour — purchase 1"


def _transfer(first_id, amount, source, target, **fields):
    """The two bookings of one transfer, undone together."""
    row = {"product_id": 9, "stock_id": "x1", "correlation_id": f"c{first_id}", **fields}
    return (
        {**row, "id": first_id, "transaction_type": "transfer_from", "amount": -amount}
        | {"location_id": source},
        {**row, "id": first_id + 1, "transaction_type": "transfer_to", "amount": amount}
        | {"location_id": target},
    )


def _left(entry_id, amount, location_id, **fields):
    row = {"product_id": 9, "stock_id": "x1", "open": 0, "opened_date": None, **fields}
    return {**row, "id": entry_id, "amount": amount, "location_id": location_id}


_OPENING = {"product_id": 9, "stock_id": "x1", "transaction_type": "product-opened"}
_OPENING |= {"id": 39, "amount": 2, "location_id": 4}


# `before` and `after` are what Grocy 4.7.1 and 4.4.1 hold around each undo; 2 is the product's
# default location
@pytest.mark.parametrize("whole_transaction", [False, True])
@pytest.mark.parametrize(
    ("rows", "before", "after", "said"),
    [
        pytest.param(
            _transfer(40, 2, 4, 5),
            [_left(7, 2, 5)],
            [_left(8, 2, 2)],
            [
                "be 2 unopened at 'Freezer' (ID 4), but",
                "entry 8 with 2 unopened at 'Fridge' (ID 2)",
            ],
            id="whole entry",
        ),
        pytest.param(
            _transfer(40, 2, 4, 5, opened_date="2026-12-25"),
            [_left(7, 2, 5, open=1, opened_date="2026-12-25")],
            [_left(8, 2, 2, opened_date="2026-12-25")],
            ["be 2 opened at 'Freezer' (ID 4), but", "entry 8 with 2 unopened at 'Fridge'"],
            id="whole opened entry",
        ),
        pytest.param(
            _transfer(40, 2, 2, 5, opened_date="2026-12-25"),
            [_left(7, 2, 5, opened_date="2026-12-25")],
            [_left(8, 2, 2, opened_date="2026-12-25")],
            [],
            id="unopened entry that kept its opened date from an earlier undo",
        ),
        pytest.param(
            _transfer(40, 3, 4, 5),
            [_left(7, 2, 5)],
            [_left(7, -1, 5), _left(8, 3, 2)],
            ["be 2 unopened at 'Freezer' (ID 4), but", "entry 7 with -1", "An amount is negative"],
            id="whole entry, consumed since",
        ),
        pytest.param(
            _transfer(40, 3, 4, 5),
            [_left(6, 1, 4), _left(7, 2, 5)],
            [_left(6, 4, 4), _left(7, -1, 5)],
            ["be 3 unopened at 'Freezer' (ID 4), but", "entry 7 with -1 unopened at 'Cellar'"],
            id="part of an entry, consumed since",
        ),
        pytest.param(
            _transfer(40, 2, 4, 5),
            [_left(7, 2, 5, open=1, opened_date="2026-12-25")],
            [_left(8, 2, 2)],
            ["be 2 opened at 'Freezer' (ID 4), but"],
            id="whole entry, opened since",
        ),
        pytest.param(
            _transfer(40, 2, 4, 5),
            [
                _left(6, 3, 4, open=1, opened_date="2026-12-25"),
                _left(7, 2, 5, open=1, opened_date="2026-12-25"),
            ],
            [_left(6, 5, 4, open=1, opened_date="2026-12-25")],
            [],
            id="part of an entry, all opened since",
        ),
        pytest.param(
            _transfer(40, 0.1, 4, 5),
            [_left(6, 0.2, 4), _left(7, 0.1, 5)],
            [_left(6, 0.3, 4)],
            [],
            id="fractions",
        ),
        pytest.param(
            _transfer(40, 2, 2, 5),
            [_left(7, 2, 5)],
            [_left(8, 2, 2)],
            [],
            id="from the default location",
        ),
        pytest.param(
            _transfer(40, 1, 2, 4),
            [_left(5, 1, 4), _left(6, 2, 2), _left(7, 1, 4, open=1, opened_date="2026-12-25")],
            [_left(5, 1, 4), _left(6, 3, 2)],
            ["1 opened at 'Freezer'", "3 unopened at 'Fridge'", "entry 5 with 1 unopened"],
            id="an opened part taken for the unopened one",
        ),
        pytest.param(
            _transfer(40, 1, 2, 4, opened_date="2026-12-25"),
            [
                _left(5, 2, 4),
                _left(6, 2, 2, open=1, opened_date="2026-12-25"),
                _left(7, 1, 4, open=1, opened_date="2026-12-25"),
            ],
            [
                _left(5, 1, 4),
                _left(6, 3, 2, open=1, opened_date="2026-12-25"),
                _left(7, 1, 4, open=1, opened_date="2026-12-25"),
            ],
            ["be 2 unopened at 'Freezer' (ID 4), 3 opened at 'Fridge' (ID 2), but"],
            id="an amount taken from the unopened part",
        ),
        pytest.param(
            [_OPENING],
            [_left(7, 1, 4, open=1)],
            [_left(7, 1, 4, open=1)],
            ["be 1 unopened at 'Freezer'", "entry 7 with 1 opened at 'Freezer'"],
            id="opening, consumed since",
        ),
        pytest.param(
            [_OPENING],
            [_left(7, 2, 4, open=1), _left(8, 1, 5, open=1)],
            [_left(7, 2, 4), _left(8, 1, 5, open=1)],
            [],
            id="opening, another part opened apart",
        ),
        pytest.param(
            [_OPENING],
            [_left(8, 1, 5, open=1)],
            [_left(8, 1, 5, open=1)],
            [],
            id="opening, used up, another part opened apart",
        ),
    ],
)
async def test_undo_says_what_grocy_did_not_bring_back(
    rows, before, after, said, whole_transaction
):
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient(*rows, stock=before, left=after)
    listed = len(rows) if whole_transaction else 0
    for row in rows:
        for fake in client.rows:
            fake["undone"] = 0
        notes = (await stock_undo(client, row["id"], whole_transaction)).splitlines()[1 + listed :]
        assert bool(notes) == bool(said)
        assert all(text in " ".join(notes) for text in said)


async def test_undo_of_many_transfers_gives_one_note_per_stock_and_reads_a_product_twice():
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient(
        *_transfer(40, 1, 4, 5),
        *_transfer(42, 2, 4, 5),
        # an opening that moved the units: undone as well, so they are rightly unopened
        {**_OPENING, "stock_id": "x2", "amount": 3, "location_id": 5},
        *_transfer(44, 3, 5, 6, stock_id="x2", opened_date="2026-12-25"),
        *_transfer(46, 4, 2, 6, stock_id="x3"),
        stock=[
            *(
                _left(5, 1, 5),
                _left(6, 2, 5),
                _left(7, 3, 6, stock_id="x2", open=1, opened_date="2026-12-25"),
            ),
            _left(8, 4, 6, stock_id="x3"),
        ],
        left=[
            *(_left(9, 3, 2), _left(10, 3, 2, stock_id="x2"), _left(11, 4, 2, stock_id="x3")),
        ],
    )
    notes = (await stock_undo(client, 40, whole_transaction=True)).splitlines()[10:]
    assert client.reads.count("stock") == 2
    first, second = sorted(notes, key=lambda note: "entry 10 " in note)
    assert "be 3 unopened at 'Freezer' (ID 4), but there is stock entry 9 " in first
    assert "be 3 unopened at 'Cellar' (ID 5), but there is stock entry 10 " in second


@pytest.mark.parametrize("whole_transaction", [False, True])
async def test_undo_is_no_error_when_the_stock_cannot_be_read_after_it(whole_transaction):
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient(*_transfer(40, 2, 4, 5), unreadable_after=True)
    result = await stock_undo(client, 41, whole_transaction)
    assert result.startswith("Undid ")
    assert "could not be checked" in result and "stock_entries" in result


async def test_undo_reads_no_stock_when_nothing_was_transferred_or_opened():
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient(*_RECIPE)
    assert await stock_undo(client, 20) == "Undid booking 20."
    assert "stock" not in client.reads


async def test_undo_of_a_booking_without_a_transaction_does_not_reach_others_without_one():
    from grocy_mcp.core.stock import stock_undo

    client = _FakeTransactionClient(*({**row, "transaction_id": None} for row in _RECIPE))
    with pytest.raises(GrocyValidationError, match="without whole_transaction"):
        await stock_undo(client, 20, whole_transaction=True)
    assert not any(row["undone"] for row in client.rows)


async def test_undos_of_two_transactions_of_the_same_products_do_not_block_each_other():
    from grocy_mcp.core.stock import _product_lock, stock_undo

    other = [{**row, "id": row["id"] + 10, "transaction_id": "6b2f"} for row in _RECIPE]
    client = _FakeTransactionClient(*_RECIPE, *reversed(other))  # the products in another order
    # both start while another tool holds one product: each could then take one lock of the two
    async with _product_lock(1):
        calls = asyncio.gather(
            *(stock_undo(client, booking, whole_transaction=True) for booking in (20, 30))
        )
        await asyncio.sleep(0.05)
        assert not any(row["undone"] for row in client.rows)
    await asyncio.wait_for(calls, timeout=5)
    assert all(row["undone"] for row in client.rows)


async def test_stock_entries_lists_ids_and_location_names(mock_client):
    from grocy_mcp.core.stock import stock_entries_data

    mock_client.get_stock_entries.return_value = [
        _entry(id=24, location_id=2, note=""),
        _entry(id=25, location_id=4, open=1, price=4.5, note="from the market"),
    ]

    async def get_objects(entity, query=None):
        return {"locations": [{"id": 2, "name": "Fridge"}, {"id": 4, "name": "Freezer"}]}[entity]

    mock_client.get_objects.side_effect = get_objects
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        rows = await stock_entries_data(mock_client, "Beef")
        freezer = None
        with patch("grocy_mcp.core.stock.resolve_location", return_value=4):
            freezer = await stock_entries_data(mock_client, "Beef", location="Freezer")
    assert [(r["entry_id"], r["location"], r["opened"], r["note"]) for r in rows] == [
        (24, "Fridge", False, None),
        (25, "Freezer", True, "from the market"),
    ]
    assert [r["entry_id"] for r in freezer] == [25]


async def test_stock_search_matches_userfields_when_asked(mock_client):
    async def get_objects(entity, query=None):
        return {
            "products": [
                {
                    "id": 1,
                    "name": "Minced beef",
                    "userfields": {
                        "bilkatogo": "https://x/search?query=hakket%20oksek%C3%B8d",
                        "ai_notes": "",
                    },
                },
                {"id": 2, "name": "Milk", "userfields": {"ai_notes": "mælk"}},
            ],
            "product_barcodes": [],
        }[entity]

    mock_client.get_objects.side_effect = get_objects
    assert "No products found" in await stock_search(mock_client, "hakket")
    result = await stock_search(mock_client, "hakket", include_userfields=True)
    assert "[1] Minced beef (userfield: bilkatogo)" in result
    assert "Milk" not in result
    assert "[1] Minced beef" in await stock_search(mock_client, "oksekød", include_userfields=True)
    # name matches are not tagged and are not duplicated
    both = await stock_search(mock_client, "minced", include_userfields=True)
    assert both.count("Minced beef") == 1 and "userfield" not in both


async def test_an_unknown_id_to_filter_on_is_an_error_not_an_empty_result(mock_client):
    from grocy_mcp.core.stock import stock_by_location_data, stock_levels_data
    from grocy_mcp.exceptions import GrocyResolveError

    client = _location_client(mock_client)
    for call in (
        lambda: stock_by_location_data(client, location="999"),
        lambda: stock_levels_data(client, location="999"),
    ):
        with pytest.raises(GrocyResolveError, match=r"No location has the ID 999.*Fridge \(2\)"):
            await call()
    client.get_objects.side_effect = lambda entity: (
        [{"id": 9, "name": "Dairy"}] if entity == "product_groups" else []
    )
    with pytest.raises(GrocyResolveError, match=r"No product group has the ID 99\..*Dairy \(9\)"):
        await stock_levels_data(client, product_group="99")


@pytest.mark.parametrize(
    "held, requested, allowed",
    [
        (0.1234564, 0.1234564, True),  # exactly what is held is never refused
        (1.9999996, 2.0, False),  # a shortfall is not rounded away
        (0.9999999999999999, 1.0, True),  # float residue below the request is tolerated
        (1.0, 1.0000001, False),
        (0.0000004, 0.0000004, True),  # a tiny but real balance is not discarded as noise
        (0.0000004, 0.0000005, False),
    ],
)
async def test_stock_consume_from_location_compares_the_real_balance(
    mock_client, held, requested, allowed
):
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_stock_locations.return_value = [
        {"location_id": 4, "location_name": "Freezer", "amount": held}
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=4),
    ):
        if allowed:
            await stock_consume(mock_client, "Beef", requested, from_location="Freezer")
            mock_client.consume_stock.assert_called_once()
        else:
            with pytest.raises(GrocyValidationError, match="holds"):
                await stock_consume(mock_client, "Beef", requested, from_location="Freezer")
            mock_client.consume_stock.assert_not_called()


class _FakeEntryClient:
    """Stateful stand-in: a PUT replaces the entry with exactly what it was sent."""

    def __init__(self):
        self.entry = _entry(amount=1, price=None)

    async def get_stock_entry(self, entry_id):
        await asyncio.sleep(0)
        return dict(self.entry)

    async def update_stock_entry(self, entry_id, payload):
        await asyncio.sleep(0)
        self.entry = {**self.entry, **payload}


async def test_stock_edit_entry_overlapping_edits_do_not_overwrite_each_other():
    from grocy_mcp.core.stock import stock_edit_entry

    client = _FakeEntryClient()
    await asyncio.gather(
        stock_edit_entry(client, 24, amount=5),
        stock_edit_entry(client, 24, price=9.5),
    )
    assert client.entry["amount"] == 5 and client.entry["price"] == 9.5


async def test_stock_search_finds_encoded_uppercase_in_userfields(mock_client):
    async def get_objects(entity, query=None):
        return {
            "products": [
                {
                    "id": 1,
                    "name": "Beef",
                    "userfields": {"bilkatogo": "https://x/?query=OKSEK%C3%98D"},
                }
            ],
            "product_barcodes": [],
        }[entity]

    mock_client.get_objects.side_effect = get_objects
    assert "[1] Beef (userfield: bilkatogo)" in await stock_search(
        mock_client, "oksekød", include_userfields=True
    )


async def test_stock_consume_error_hides_noise_rows_but_lists_real_ones(mock_client):
    from grocy_mcp.exceptions import GrocyValidationError

    mock_client.get_stock_locations.return_value = [
        {"location_id": 4, "location_name": "Freezer", "amount": 1},
        {"location_id": 3, "location_name": "Pantry", "amount": 4.4408920985006e-16},
        {"location_id": 2, "location_name": "Fridge", "amount": 3},
    ]
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=4),
        pytest.raises(GrocyValidationError) as exc,
    ):
        await stock_consume(mock_client, "Beef", 2.0, from_location="Freezer")
    assert "Freezer 1, Fridge 3" in str(exc.value) and "Pantry" not in str(exc.value)


async def test_entries_and_edit_reject_unknown_numeric_locations(mock_client):
    from grocy_mcp.core.stock import stock_edit_entry, stock_entries_data
    from grocy_mcp.exceptions import GrocyResolveError

    async def get_objects(entity, query=None):
        return {"locations": [{"id": 2, "name": "Fridge"}, {"id": 4, "name": "Freezer"}]}[entity]

    mock_client.get_objects.side_effect = get_objects
    mock_client.get_stock_entry.return_value = _entry()
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        pytest.raises(GrocyResolveError, match=r"No location has the ID 999.*Fridge \(2\)"),
    ):
        await stock_entries_data(mock_client, "Beef", location="999")
    with pytest.raises(GrocyResolveError, match=r"No location has the ID 999"):
        await stock_edit_entry(mock_client, 24, location="999")
    mock_client.update_stock_entry.assert_not_called()


class _FakeProductClient:
    """Stateful stand-in with one entry; a consume lowers it, an edit PUT replaces fields."""

    def __init__(self, amount=2):
        self.entry = _entry(amount=amount, price=None)

    async def get_stock_entry(self, entry_id):
        await asyncio.sleep(0)
        return dict(self.entry)

    async def update_stock_entry(self, entry_id, payload):
        await asyncio.sleep(0)
        self.entry = {**self.entry, **payload}

    async def get_stock_locations(self, product_id):
        await asyncio.sleep(0)
        return [{"location_id": 2, "location_name": "Fridge", "amount": self.entry["amount"]}]

    async def consume_stock(self, product_id, amount, **kwargs):
        await asyncio.sleep(0)
        self.entry["amount"] -= amount


async def test_consume_overlapping_a_price_only_edit_is_not_undone():
    from grocy_mcp.core.stock import stock_edit_entry

    client = _FakeProductClient(amount=2)
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=2),
    ):
        await asyncio.gather(
            stock_edit_entry(client, 24, price=9.5),
            stock_consume(client, "Beef", 1.0, from_location="Fridge"),
        )
    assert client.entry["amount"] == 1  # the consumed unit stays consumed
    assert client.entry["price"] == 9.5


async def test_edit_started_first_still_sees_the_consume_that_ran_before_its_write():
    from grocy_mcp.core.stock import stock_edit_entry

    client = _FakeProductClient(amount=2)
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=2),
    ):
        await asyncio.gather(
            stock_consume(client, "Beef", 1.0, from_location="Fridge"),
            stock_edit_entry(client, 24, price=9.5),
        )
    assert client.entry["amount"] == 1 and client.entry["price"] == 9.5


class _FakeUndoClient(_FakeProductClient):
    """A consume booking that an overlapping undo and price-only edit both touch."""

    async def get_object(self, entity, obj_id):
        await asyncio.sleep(0)
        return {"id": obj_id, "product_id": 1}

    async def undo_booking(self, booking_id):
        await asyncio.sleep(0)
        self.entry["amount"] += 1  # reverses a consume of one unit


async def test_undo_overlapping_an_edit_is_not_overwritten():
    from grocy_mcp.core.stock import stock_edit_entry, stock_undo

    client = _FakeUndoClient(amount=1)
    await asyncio.gather(
        stock_edit_entry(client, 24, price=9.5),
        stock_undo(client, 17),
    )
    assert client.entry["amount"] == 2 and client.entry["price"] == 9.5


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -1.0])
async def test_stock_inventory_rejects_a_non_finite_or_negative_target_before_any_request(
    mock_client, bad
):
    from grocy_mcp.exceptions import GrocyValidationError

    for kwargs in ({}, {"opened_amount": 0}):
        with pytest.raises(GrocyValidationError, match="new_amount"):
            await stock_inventory(mock_client, "Milk", bad, **kwargs)
    mock_client.get_stock_product.assert_not_called()
    mock_client.inventory_stock.assert_not_called()


class _FakeOpenClient(_FakeProductClient):
    """One unopened pack; opening flips the entry to opened, like Grocy does."""

    async def get_stock_product(self, product_id):
        await asyncio.sleep(0)
        return {
            "product": {"name": "Beef"},
            "stock_amount": self.entry["amount"],
            "stock_amount_opened": self.entry["amount"] if self.entry["open"] else 0,
        }

    async def open_stock(self, product_id, amount):
        await asyncio.sleep(0)
        self.entry["open"] = 1


async def test_opening_overlapping_a_price_only_edit_is_not_silently_undone():
    from grocy_mcp.core.stock import stock_edit_entry, stock_open

    for first in ("edit", "open"):
        client = _FakeOpenClient(amount=1)
        with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
            calls = {
                "edit": stock_edit_entry(client, 24, price=9.5),
                "open": stock_open(client, "Beef", 1.0),
            }
            order = ["edit", "open"] if first == "edit" else ["open", "edit"]
            await asyncio.gather(*(calls[name] for name in order))
        assert client.entry["open"] == 1, f"open was undone (started with {first})"
        assert client.entry["price"] == 9.5


async def test_stock_edit_entry_refuses_to_write_an_entry_changed_since_it_was_read(mock_client):
    from grocy_mcp.core.stock import stock_edit_entry
    from grocy_mcp.exceptions import GrocyValidationError

    # reads: the product lookup, the read under the lock, then the check just before writing;
    # e.g. a recipe consumption lowered the entry after the read under the lock
    mock_client.get_stock_entry.side_effect = [_entry(amount=2), _entry(amount=2), _entry(amount=1)]
    with pytest.raises(GrocyValidationError, match="changed while it was being edited"):
        await stock_edit_entry(mock_client, 24, price=9.5)
    mock_client.update_stock_entry.assert_not_called()


async def test_stock_search_with_many_userfield_matches_keeps_order_and_has_no_duplicates(
    mock_client,
):
    products = [
        {"id": i, "name": f"Item {i}", "userfields": {"bilkatogo": "https://shop/x"}}
        for i in range(1, 2001)
    ]
    products[4]["name"] = "https cheese"  # matched by name and by userfield
    barcodes = [{"product_id": 7, "barcode": "https-123"}]  # matched by barcode and userfield

    async def get_objects(entity, query=None):
        return {"products": products, "product_barcodes": barcodes}[entity]

    mock_client.get_objects.side_effect = get_objects
    result = await stock_search(mock_client, "https", include_userfields=True)
    ids = [int(line.split("]")[0].split("[")[1]) for line in result.splitlines()[1:]]
    assert len(ids) == len(set(ids)) == 2000
    assert ids[0] == 5  # the name match comes first, then the rest in product order
    assert result.count("[7] Item 7") == 1


async def test_stock_search_userfield_scan_is_linear_not_quadratic(mock_client):
    import time

    products = [
        {"id": i, "name": f"P{i}", "userfields": {"link": "https://shop"}} for i in range(1, 6001)
    ]

    async def get_objects(entity, query=None):
        return {"products": products, "product_barcodes": []}[entity]

    mock_client.get_objects.side_effect = get_objects
    start = time.perf_counter()
    result = await stock_search(mock_client, "https", include_userfields=True)
    assert result.count("\n") == 6000
    assert time.perf_counter() - start < 3.0  # ~18 million dict comparisons would not fit


def _rows(**amounts):
    ids = {"Fridge": 2, "Pantry": 3, "Freezer": 4}
    return [
        {"location_id": ids[name], "location_name": name, "amount": amount}
        for name, amount in amounts.items()
    ]


async def test_inventory_decrease_across_locations_names_where_stock_was_removed(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 4, "stock_amount_opened": 0},
        {"stock_amount": 3, "stock_amount_opened": 0},
    ]
    mock_client.get_stock_locations.side_effect = [
        _rows(Fridge=1, Freezer=3),
        _rows(Freezer=3),
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Beef", 3.0)
    assert "Stock removed from: Fridge 1." in result
    assert "Grocy chose these units itself" in result
    assert "default consume location first" in result
    assert "stock_consume with from_location" in result


async def test_inventory_decrease_within_one_location_names_it_without_the_long_hint(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 4, "stock_amount_opened": 0},
        {"stock_amount": 3, "stock_amount_opened": 0},
    ]
    mock_client.get_stock_locations.side_effect = [_rows(Fridge=4), _rows(Fridge=3)]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Beef", 3.0)
    assert "Stock removed from: Fridge 1." in result
    assert "Grocy chose" not in result


async def test_inventory_that_removes_from_several_locations_lists_all_of_them(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 5, "stock_amount_opened": 0},
        {"stock_amount": 2, "stock_amount_opened": 0},
    ]
    mock_client.get_stock_locations.side_effect = [
        _rows(Fridge=2, Pantry=1, Freezer=2),
        _rows(Freezer=2),
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Beef", 2.0)
    assert "Stock removed from: Fridge 2, Pantry 1." in result


async def test_inventory_increase_or_no_change_reports_nothing_removed_and_skips_the_lookup(
    mock_client,
):
    for total, new in ((2, 5.0), (3, 3.0)):
        mock_client.reset_mock()
        mock_client.get_stock_product.side_effect = [
            {"stock_amount": total, "stock_amount_opened": 0},
            {"stock_amount": new, "stock_amount_opened": 0},
        ]
        with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
            result = await stock_inventory(mock_client, "Beef", new)
        assert "removed" not in result
        mock_client.get_stock_locations.assert_not_called()


async def test_inventory_removal_report_ignores_float_noise_rows(mock_client):
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 2, "stock_amount_opened": 0},
        {"stock_amount": 1, "stock_amount_opened": 0},
    ]
    mock_client.get_stock_locations.side_effect = [
        _rows(Fridge=2, Pantry=4.4408920985006e-16),
        _rows(Fridge=1, Pantry=2.2204460492503e-16),
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Beef", 1.0)
    assert "Stock removed from: Fridge 1." in result and "Pantry" not in result
    assert "Grocy chose" not in result  # only one real location


async def test_failing_location_read_after_the_write_keeps_the_confirmed_inventory(mock_client):
    from grocy_mcp.core.stock import stock_inventory_outcome
    from grocy_mcp.exceptions import GrocyServerError

    mock_client.get_stock_product.return_value = {"stock_amount": 3, "stock_amount_opened": 0}
    mock_client.get_stock_locations.side_effect = [
        _rows(Fridge=3),
        GrocyServerError("Server error (500): down"),
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        outcome = await stock_inventory_outcome(mock_client, "Beef", 2.0)
    mock_client.inventory_stock.assert_awaited_once()
    assert outcome.ok is False and outcome.partial is True and "stock set to 2" in outcome.message


async def test_failing_location_read_before_any_write_is_an_ordinary_failure(mock_client):
    from grocy_mcp.core.stock import stock_inventory_outcome
    from grocy_mcp.exceptions import GrocyServerError

    mock_client.get_stock_product.return_value = {"stock_amount": 3, "stock_amount_opened": 0}
    mock_client.get_stock_locations.side_effect = GrocyServerError("Server error (500): down")
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        pytest.raises(GrocyServerError),
    ):
        await stock_inventory_outcome(mock_client, "Beef", 2.0)
    mock_client.inventory_stock.assert_not_called()


async def test_inventory_report_follows_location_ids_not_names(mock_client):
    # location 2 is renamed between the two reads; nothing was removed there
    mock_client.get_stock_product.side_effect = [
        {"stock_amount": 4, "stock_amount_opened": 0},
        {"stock_amount": 3, "stock_amount_opened": 0},
    ]
    mock_client.get_stock_locations.side_effect = [
        [
            {"location_id": 2, "location_name": "Fridge", "amount": 1},
            {"location_id": 4, "location_name": "Freezer", "amount": 3},
        ],
        [
            {"location_id": 2, "location_name": "Cold room", "amount": 1},
            {"location_id": 4, "location_name": "Freezer", "amount": 2},
        ],
    ]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
        result = await stock_inventory(mock_client, "Beef", 3.0)
    assert "Stock removed from: Freezer 1." in result
    assert "Fridge" not in result and "Cold room" not in result


class _RacingStock:
    """Stateful stock for one product, with await points so calls can really interleave."""

    def __init__(self):
        self.stock = {2: ["Fridge", 1.0], 4: ["Freezer", 3.0]}  # id -> [name, amount]
        self.removed = asyncio.Event()

    @property
    def total(self):
        return sum(a for _, a in self.stock.values())

    async def get_stock_product(self, product_id):
        await asyncio.sleep(0)
        return {"product": {"name": "Beef"}, "stock_amount": self.total, "stock_amount_opened": 0}

    async def get_stock_locations(self, product_id):
        await asyncio.sleep(0)
        return [
            {"location_id": i, "location_name": n, "amount": a}
            for i, (n, a) in self.stock.items()
            if a
        ]

    async def inventory_stock(self, product_id, new_amount):
        await asyncio.sleep(0)
        self.stock[2][1] = 0.0  # Grocy picks the Fridge unit
        self.removed.set()
        # give an unlocked add the chance to land right here, before the second snapshot
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    async def add_stock(self, product_id, amount, **kwargs):
        await self.removed.wait()  # the add arrives just after the removal
        self.stock[kwargs.get("location_id", 2)][1] += amount

    async def get_object(self, entity, obj_id):
        return {"id": obj_id}


async def test_a_concurrent_add_cannot_hide_the_inventory_removal_report():
    grocy = _RacingStock()
    with (
        patch("grocy_mcp.core.stock.resolve_product", return_value=1),
        patch("grocy_mcp.core.stock.resolve_location", return_value=2),
    ):
        result, _ = await asyncio.gather(
            stock_inventory(grocy, "Beef", 3.0),
            stock_add(grocy, "Beef", 1.0, location_id=2),
        )
    assert "Stock removed from: Fridge 1." in result
    assert grocy.stock[2][1] == 1.0  # the add really happened, after the inventory


def test_the_add_lock_is_what_keeps_the_report_intact():
    # negative control: without the lock the add lands between the snapshots and the report vanishes
    import contextlib

    from grocy_mcp.core import stock as stock_module

    @contextlib.asynccontextmanager
    async def no_lock():
        yield

    async def scenario():
        grocy = _RacingStock()
        with (
            patch("grocy_mcp.core.stock.resolve_product", return_value=1),
            patch("grocy_mcp.core.stock.resolve_location", return_value=2),
            patch.object(stock_module, "_product_lock", lambda pid: no_lock()),
        ):
            result, _ = await asyncio.gather(
                stock_inventory(grocy, "Beef", 3.0),
                stock_add(grocy, "Beef", 1.0, location_id=2),
            )
        return result

    assert "Stock removed from" not in asyncio.run(scenario())  # the race really exists


async def test_intake_apply_adds_under_the_product_lock():
    from grocy_mcp.core import stock as stock_module
    from grocy_mcp.core.workflows import workflow_stock_intake_apply_data

    events = []

    class Client:
        async def get_stock_product(self, product_id):
            return _info(0, 0)

        async def add_stock(self, product_id, amount, **kwargs):
            events.append(("add", stock_module._product_lock(product_id).locked()))

    await workflow_stock_intake_apply_data(Client(), [{"product_id": 7, "amount": 1}])
    assert events == [("add", True)]  # the lock was held while the add ran


def _parent_and_children(mock_client, own=0, own_due=None, oat_unit=1):
    """A parent product "Milk" with three active child products and an inactive one."""
    parent = {
        **_info(own, 0, name="Milk"),
        "product": {"id": 7, "name": "Milk", "qu_id_stock": 1},
        "has_childs": True,
        "stock_amount_aggregated": own + 5,
        "stock_amount_opened_aggregated": 1,
        "next_due_date": own_due,
    }
    whole = {**_info(2, 0, name="Whole milk"), "next_due_date": "2026-12-30"}
    oat = {**_info(3, 1, name="Oat milk"), "next_due_date": "2026-12-27"}
    empty = {**_info(0, 0, name="Goat milk"), "next_due_date": None}
    details = {7: parent, 11: whole, 12: oat, 13: empty}
    mock_client.get_stock_product.side_effect = lambda product_id: details[product_id]
    mock_client.get_stock_by_barcode.return_value = parent
    mock_client.get_stock_locations.return_value = []
    mock_client.get_objects.return_value = [
        {"id": 11, "name": "Whole milk", "active": 1, "qu_id_stock": 1},
        {"id": 12, "name": "Oat milk", "active": 1, "qu_id_stock": oat_unit},
        {"id": 13, "name": "Goat milk", "active": 1, "qu_id_stock": 1},
        # Grocy refuses the stock of an inactive product and leaves it out of the total
        {"id": 14, "name": "Old milk", "active": 0, "qu_id_stock": 1},
    ]


async def test_stock_overview_counts_a_parent_with_its_child_products(mock_client):
    mock_client.get_stock.return_value = [
        {"product_id": 11, "amount": 2, "product": {"name": "Whole milk"}},
        {
            "product_id": 7,
            "amount": 0,
            "amount_aggregated": 5,
            "is_aggregated_amount": 1,
            "product": {"name": "Milk"},
        },
    ]
    result = await stock_overview(mock_client)
    assert "[7] Milk — 5 with its child products (0 of its own)" in result
    assert "[11] Whole milk — 2" in result
    assert "hidden" not in result


async def test_stock_info_of_a_parent_counts_and_lists_its_active_child_products(mock_client):
    _parent_and_children(mock_client)
    with patch("grocy_mcp.core.stock.resolve_product", return_value=7):
        result = await stock_info(mock_client, "Milk")
    assert "In stock: 5 Pack with its child products (0 of its own)" in result
    assert "Unopened: 4" in result
    assert "Opened: 1" in result
    assert "Stock locations of its own: none" in result
    assert "Next best before: 2026-12-27" in result
    assert result.endswith(
        "  Child products:\n"
        "    [11] Whole milk: 2 Pack, next best before 2026-12-30\n"
        "    [12] Oat milk: 3 Pack (1 opened), next best before 2026-12-27\n"
        "    [13] Goat milk: 0 Pack"
    )


@pytest.mark.parametrize(
    ("own_due", "shown"), [("2026-12-20", "2026-12-20"), ("2027-01-15", "2026-12-27")]
)
async def test_stock_info_of_a_parent_takes_the_earliest_date_of_its_own_and_its_children(
    mock_client, own_due, shown
):
    _parent_and_children(mock_client, own=1, own_due=own_due)
    with patch("grocy_mcp.core.stock.resolve_product", return_value=7):
        result = await stock_info(mock_client, "Milk")
    assert "In stock: 6 Pack with its child products (1 of its own)" in result
    assert f"Next best before: {shown}" in result


async def test_stock_info_of_a_parent_says_when_a_child_counts_in_another_unit(mock_client):
    _parent_and_children(mock_client, oat_unit=2)
    with patch("grocy_mcp.core.stock.resolve_product", return_value=7):
        result = await stock_info(mock_client, "Milk")
    assert result.endswith(
        "  A child product in another unit counts in the total in Pack only where a unit "
        "conversion applies to the child (the parent's own do not); without one, Grocy adds "
        "its amount as it is."
    )


async def test_stock_barcode_of_a_parent_counts_and_lists_its_child_products(mock_client):
    _parent_and_children(mock_client)
    result = await stock_barcode(mock_client, "4006381333931")
    assert result.startswith(
        "Barcode 4006381333931: Milk — 5 Pack in stock with its child products (0 of its own).\n"
        "  Child products:\n"
        "    [11] Whole milk: 2 Pack, next best before 2026-12-30\n"
    )
    assert "Old milk" not in result
    assert "another unit" not in result


async def test_stock_info_of_a_child_product_names_its_parent(mock_client):
    mock_client.get_stock_product.return_value = {
        **_info(2, 0, name="Whole milk"),
        "product": {"id": 11, "name": "Whole milk", "parent_product_id": 7},
    }
    mock_client.get_stock_locations.return_value = []
    mock_client.get_objects.return_value = [{"id": 7, "name": "Milk"}]
    with patch("grocy_mcp.core.stock.resolve_product", return_value=11):
        result = await stock_info(mock_client, "Whole milk")
    assert result.splitlines()[:3] == [
        "Product: [11] Whole milk",
        "  Parent product: [7] Milk",
        "  In stock: 2 Pack",
    ]


async def test_stock_info_of_a_product_without_parent_names_none(mock_client):
    mock_client.get_stock_product.return_value = {
        **_info(2, 0),
        "product": {"id": 7, "name": "Minced beef", "parent_product_id": None},
    }
    mock_client.get_stock_locations.return_value = []
    with patch("grocy_mcp.core.stock.resolve_product", return_value=7):
        result = await stock_info(mock_client, "Minced beef")
    assert "Parent product" not in result
    mock_client.get_objects.assert_not_awaited()


def _tare_info(stock, handling=1, tare=0.25, opened=0):
    """Stock details of a product weighed in its container, as Grocy reports them (net)."""
    return {
        "product": {
            "id": 1,
            "name": "Flour",
            "enable_tare_weight_handling": handling,
            "tare_weight": tare,
        },
        "stock_amount": stock,
        "stock_amount_opened": opened,
    }


@pytest.mark.parametrize(
    ("info", "sent"),
    [
        (_tare_info(1.5), 1.5 + 0.25 + 0.5),  # Grocy reads it as the new gross weight
        (_tare_info(1.5, handling="1"), 1.5 + 0.25 + 0.5),
        (_tare_info(1.5, handling=0), 0.5),  # a tare weight without handling counts for nothing
        ({"product": {"id": 1, "name": "Milk"}, "stock_amount": 1.5}, 0.5),
    ],
    ids=["tare", "tare-as-string", "tare-weight-without-handling", "plain"],
)
async def test_stock_add_books_the_net_amount(base_url, api_key, mock_api, info, sent):
    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, json=info))
    add = mock_api.post("/stock/products/1/add").mock(return_value=httpx.Response(200, json=[]))
    async with GrocyClient(base_url, api_key) as client:
        with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
            result = await stock_add(client, "Flour", 0.5)
    assert json.loads(add.calls.last.request.content)["amount"] == pytest.approx(sent)
    assert "Added 0.5 of 'Flour'" in result


@pytest.mark.parametrize("amount", [0.0, -1.0])
async def test_stock_add_of_no_amount_sends_nothing(base_url, api_key, mock_api, amount):
    # no route at all: the amount is refused before any request
    async with GrocyClient(base_url, api_key) as client:
        with (
            patch("grocy_mcp.core.stock.resolve_product", return_value=1),
            pytest.raises(GrocyValidationError, match="greater than 0"),
        ):
            await stock_add(client, "Flour", amount)


async def test_intake_apply_books_the_net_amount_of_a_tare_product(base_url, api_key, mock_api):
    from grocy_mcp.core.workflows import workflow_stock_intake_apply_data

    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, json=_tare_info(2)))
    add = mock_api.post("/stock/products/1/add").mock(return_value=httpx.Response(200, json=[]))
    async with GrocyClient(base_url, api_key) as client:
        await workflow_stock_intake_apply_data(client, [{"product_id": 1, "amount": 1}])
    assert json.loads(add.calls.last.request.content)["amount"] == pytest.approx(3.25)


@pytest.mark.parametrize(("new_amount", "sent"), [(2.0, 2.25), (0.0, 0.25)], ids=["up", "to-zero"])
async def test_stock_inventory_of_a_tare_product_sends_the_gross_weight(
    base_url, api_key, mock_api, new_amount, sent
):
    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, json=_tare_info(1)))
    if new_amount < 1:  # a decrease reads where the stock was taken from
        mock_api.get("/stock/products/1/locations").mock(return_value=httpx.Response(200, json=[]))
    inventory = mock_api.post("/stock/products/1/inventory").mock(
        return_value=httpx.Response(200, json=[])
    )
    async with GrocyClient(base_url, api_key) as client:
        with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
            await stock_inventory(client, "Flour", new_amount)
    assert json.loads(inventory.calls.last.request.content)["new_amount"] == pytest.approx(sent)


async def test_stock_inventory_of_a_tare_product_to_its_net_amount_sends_nothing(
    base_url, api_key, mock_api
):
    # no inventory route: a write fails the test
    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, json=_tare_info(1)))
    async with GrocyClient(base_url, api_key) as client:
        with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
            result = await stock_inventory(client, "Flour", 1.0)
    assert result.startswith("No inventory change needed")


async def test_stock_inventory_of_a_tare_product_refuses_an_opened_amount(
    base_url, api_key, mock_api
):
    # no inventory or open route: a write fails the test
    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, json=_tare_info(1)))
    async with GrocyClient(base_url, api_key) as client:
        with (
            patch("grocy_mcp.core.stock.resolve_product", return_value=1),
            pytest.raises(GrocyValidationError, match="tare weight handling"),
        ):
            await stock_inventory(client, "Flour", 2.0, opened_amount=1.0)


@pytest.mark.parametrize("stock", [2.0, 0.0], ids=["in-stock", "short"])
async def test_stock_open_of_a_tare_product_is_refused_without_a_request(
    base_url, api_key, mock_api, stock
):
    # no open route: a write fails the test
    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, json=_tare_info(stock)))
    async with GrocyClient(base_url, api_key) as client:
        with (
            patch("grocy_mcp.core.stock.resolve_product", return_value=1),
            pytest.raises(GrocyValidationError, match="cannot open products with tare weight"),
        ):
            await stock_open(client, "Flour")


async def test_workflow_open_of_a_tare_product_is_not_applied(base_url, api_key, mock_api):
    from grocy_mcp.core.workflows import workflow_stock_apply_data

    # no open route: a write fails the test
    mock_api.get("/stock/products/1").mock(return_value=httpx.Response(200, json=_tare_info(2)))
    async with GrocyClient(base_url, api_key) as client:
        with patch("grocy_mcp.core.stock.resolve_product", return_value=1):
            result = await workflow_stock_apply_data(client, [{"action": "open", "product": "1"}])
    assert result["results"][0]["ok"] is False
    assert "Grocy cannot open products with tare weight handling" in result["results"][0]["error"]
