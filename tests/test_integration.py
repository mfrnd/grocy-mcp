"""The core functions against a real Grocy: the disposable one of the testbed, and no other.

They run only when asked for with `-m live`, one after another (no `-n`), as they share one Grocy.
Once the testbed has started it:

    uv run --locked python -m testbed.seed.reset_demo_env
    uv run --locked pytest tests/test_integration.py -m live -v

They hold what a mock cannot tell: what Grocy itself makes of a request, also where that is wrong
and a tool relies on knowing it. So they check the state Grocy is in afterwards, and hardly ever
what a tool says. Each starts from the household of `testbed/seed/demo_profile.json`. A test that
fails after an update of Grocy may show that Grocy changed or fixed something: then the tool, what
it says about it and the test change together.

They write, so they must never reach a household that somebody uses. Each one therefore puts a
random API key into the database file of the testbed's Grocy and works with that key, which any
other Grocy refuses.
"""

from __future__ import annotations

import secrets
import sqlite3
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import closing
from dataclasses import replace
from datetime import timedelta

import pytest

from grocy_mcp.client import GrocyClient
from grocy_mcp.core import chores, product_merge, products, recipes, shopping, stock
from grocy_mcp.exceptions import GrocyValidationError, GrocyVersionError
from testbed import config as testbed_config
from testbed.seed.manage import _database_path, check_api_key, install_api_key, reset_demo_data

pytestmark = pytest.mark.live


@pytest.fixture
async def grocy() -> AsyncIterator[GrocyClient]:
    """A client of the testbed's Grocy, in which the seeded household is as at the start."""
    config = replace(
        testbed_config.TestbedConfig.from_env(), grocy_api_key=secrets.token_urlsafe(32)
    )
    reset_demo_data(config)
    install_api_key(_database_path(config), config.grocy_api_key)
    with closing(sqlite3.connect(_database_path(config))) as database, database:
        # The seeding may be days old, and Grocy dated the stock on that day; both use UTC
        database.execute("UPDATE stock SET best_before_date = date(), purchased_date = date()")
    await check_api_key(config)
    async with GrocyClient(config.grocy_base_url, config.grocy_api_key) as client:
        yield client


async def _by_name(grocy: GrocyClient, entity: str) -> dict[str, dict]:
    return {row["name"]: row for row in await grocy.get_objects(entity)}


async def _chore(grocy: GrocyClient, chore_id: int) -> dict:
    """What Grocy says of when a chore was done and is due."""
    return next(row for row in await grocy.get_chores() if row["chore_id"] == chore_id)


async def _entries(grocy: GrocyClient, product: str) -> list[dict]:
    """The stock entries of a product, the oldest first."""
    product_id = (await _by_name(grocy, "products"))[product]["id"]
    entries = await grocy.get_objects("stock", f"product_id={product_id}")
    return sorted(entries, key=lambda entry: entry["id"])


async def _held(grocy: GrocyClient, product: str) -> dict[tuple[str, str], float]:
    """How much of a product there is, by location and opened state."""
    names = {row["id"]: name for name, row in (await _by_name(grocy, "locations")).items()}
    held: defaultdict[tuple[str, str], float] = defaultdict(float)
    for entry in await _entries(grocy, product):
        state = "opened" if entry["open"] else "unopened"
        held[names[entry["location_id"]], state] += entry["amount"]
    return dict(held)


async def _in_stock(grocy: GrocyClient) -> dict[tuple, float]:
    """All stock with its details. Grocy may split an entry, so the amounts of like ones add up."""
    held: defaultdict[tuple, float] = defaultdict(float)
    details = ("product_id", "location_id", "open", "price", "best_before_date", "purchased_date")
    for entry in await grocy.get_objects("stock"):
        held[tuple(entry[field] for field in details)] += entry["amount"]
    return dict(held)


async def _last_booking(grocy: GrocyClient) -> int:
    return max(row["id"] for row in await grocy.get_objects("stock_log"))


def _warned(reply: str) -> bool:
    """Whether `stock_undo` says that Grocy left the stock wrong, and names the tool to fix it."""
    return "stock_edit_entry" in reply


async def test_time_zone_has_known_rules(grocy):
    """Grocy names a zone whose rules are known, so times with an offset convert exactly."""
    now = await grocy.get_system_time()
    assert str(await grocy.get_time_zone()) == now["timezone"]


async def test_volatile_stock_lists_expired_products_as_overdue_too(grocy):
    """`stock_expiring` relies on it to name each under one heading only."""
    items = await _by_name(grocy, "products")
    today = (await grocy.get_local_time()).date()
    yesterday = (today - timedelta(days=1)).isoformat()
    # `due_type` 2: the date is one after which the product must not be used
    await grocy.update_object("products", items["Pasta"]["id"], {"due_type": 2})
    await stock.stock_add(grocy, "Pasta", 1, best_before_date=yesterday)
    await stock.stock_add(grocy, "Butter", 1, best_before_date=yesterday)
    await grocy.update_object("products", items["Rice"]["id"], {"min_stock_amount": 5})

    volatile = await grocy.get_volatile_stock()
    due = [row["product_id"] for row in volatile["due_products"]]
    assert items["Eggs"]["id"] in due and items["Butter"]["id"] not in due
    overdue = {row["product_id"] for row in volatile["overdue_products"]}
    assert overdue == {items["Butter"]["id"], items["Pasta"]["id"]}
    assert [row["product_id"] for row in volatile["expired_products"]] == [items["Pasta"]["id"]]
    missing = [(row["id"], row["amount_missing"]) for row in volatile["missing_products"]]
    assert missing == [(items["Rice"]["id"], 3)]


async def test_transfer_of_one_entry_leaves_the_others(grocy):
    # Grocy, left to choose, takes the older entry with the earlier date first
    await stock.stock_add(grocy, "Eggs", 3, best_before_date="2999-01-31")
    added = (await _entries(grocy, "Eggs"))[-1]

    await stock.stock_transfer(grocy, "Eggs", 2, "Pantry", entry_id=added["id"])

    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 7, ("Pantry", "unopened"): 2}
    pantry = (await _by_name(grocy, "locations"))["Pantry"]["id"]
    moved = [e for e in await _entries(grocy, "Eggs") if e["location_id"] == pantry]
    assert [entry["best_before_date"] for entry in moved] == ["2999-01-31"]


async def test_transfer_keeps_the_stock_of_a_product_without_stock_of_its_own(grocy):
    eggs = (await _by_name(grocy, "products"))["Eggs"]
    places = await _by_name(grocy, "locations")
    fridge, pantry = places["Fridge"]["id"], places["Pantry"]["id"]
    await grocy.update_object("products", eggs["id"], {"no_own_stock": 1})

    with pytest.raises(GrocyValidationError):
        await stock.stock_transfer(grocy, "Eggs", 2, "Pantry")
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 6}
    await stock.stock_transfer(grocy, "Eggs", 6, "Pantry")
    assert await _held(grocy, "Eggs") == {("Pantry", "unopened"): 6}

    # Why a part is refused: Grocy fails after it has taken the part out
    with pytest.raises(GrocyValidationError):
        await grocy.transfer_stock(eggs["id"], 2, fridge, pantry)
    assert await _held(grocy, "Eggs") == {("Pantry", "unopened"): 4}


async def test_undo_of_a_moved_part_brings_it_back(grocy):
    before = await _in_stock(grocy)
    await stock.stock_transfer(grocy, "Eggs", 2, "Pantry")
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 4, ("Pantry", "unopened"): 2}

    reply = await stock.stock_undo(grocy, await _last_booking(grocy))
    assert await _in_stock(grocy) == before
    assert not _warned(reply)


async def test_undo_of_a_moved_whole_entry_puts_it_at_the_default_location(grocy):
    """That is the Fridge, wherever the entry was before."""
    await stock.stock_transfer(grocy, "Eggs", 6, "Pantry")
    reply = await stock.stock_undo(grocy, await _last_booking(grocy))
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 6}
    assert not _warned(reply)

    await stock.stock_transfer(grocy, "Eggs", 6, "Pantry")
    await stock.stock_transfer(grocy, "Eggs", 6, "Freezer")
    reply = await stock.stock_undo(grocy, await _last_booking(grocy))
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 6}
    assert _warned(reply)


async def test_undo_of_a_moved_part_takes_the_opened_part_of_the_same_entry(grocy):
    await stock.stock_transfer(grocy, "Eggs", 1, "Pantry")
    await stock.stock_edit_entry(grocy, (await _entries(grocy, "Eggs"))[-1]["id"], open=True)
    await stock.stock_transfer(grocy, "Eggs", 1, "Pantry", "Fridge")
    assert await _held(grocy, "Eggs") == {
        ("Fridge", "unopened"): 4,
        ("Pantry", "opened"): 1,
        ("Pantry", "unopened"): 1,
    }

    reply = await stock.stock_undo(grocy, await _last_booking(grocy))
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 5, ("Pantry", "unopened"): 1}
    assert _warned(reply)


async def test_undo_of_a_transfer_of_opened_and_unopened_stock_loses_the_opened_state(grocy):
    await stock.stock_open(grocy, "Eggs", 2)
    await stock.stock_transfer(grocy, "Eggs", 4, "Pantry")
    assert await _held(grocy, "Eggs") == {
        ("Fridge", "unopened"): 2,
        ("Pantry", "opened"): 2,
        ("Pantry", "unopened"): 2,
    }

    reply = await stock.stock_undo(grocy, await _last_booking(grocy), whole_transaction=True)
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 6}
    assert _warned(reply)


async def test_undo_of_an_opening_leaves_what_was_opened_before(grocy):
    await stock.stock_open(grocy, "Eggs", 2)
    await stock.stock_open(grocy, "Eggs", 1)
    assert await _held(grocy, "Eggs") == {("Fridge", "opened"): 3, ("Fridge", "unopened"): 3}

    reply = await stock.stock_undo(grocy, await _last_booking(grocy))
    assert await _held(grocy, "Eggs") == {("Fridge", "opened"): 2, ("Fridge", "unopened"): 4}
    assert not _warned(reply)


async def test_undo_of_a_transaction_brings_back_every_entry_it_took_from(grocy):
    await stock.stock_add(grocy, "Eggs", 3, price=2.5, best_before_date="2999-01-31")
    before = await _in_stock(grocy)
    await stock.stock_consume(grocy, "Eggs", 8)
    last = await _last_booking(grocy)

    await stock.stock_undo(grocy, last, whole_transaction=True)
    assert await _in_stock(grocy) == before
    with pytest.raises(GrocyValidationError):
        await stock.stock_undo(grocy, last, whole_transaction=True)
    assert await _in_stock(grocy) == before


async def test_undo_of_an_add_removes_the_whole_entry_it_was_merged_into(grocy):
    """Grocy's own fault, which `stock_undo` explains in its reply and its description."""
    await stock.stock_add(grocy, "Eggs", 3)
    assert [entry["amount"] for entry in await _entries(grocy, "Eggs")] == [9]

    await stock.stock_undo(grocy, await _last_booking(grocy))
    assert await _held(grocy, "Eggs") == {}


async def test_inventory_gives_price_and_note_to_the_added_stock_only(grocy):
    """A price of 0 is sent as well: without one, Grocy takes the last price of the product."""
    await stock.stock_add(grocy, "Eggs", 1, price=0.5)
    await stock.stock_inventory(grocy, "Eggs", 10, price=0, note="from the neighbours")

    entries = await _entries(grocy, "Eggs")
    assert [(entry["amount"], entry["price"], entry["note"]) for entry in entries] == [
        (6, None, None),
        (1, 0.5, None),
        (3, 0, "from the neighbours"),
    ]


async def test_inventory_takes_opened_stock_first_and_opens_the_rest(grocy):
    await stock.stock_transfer(grocy, "Eggs", 2, "Pantry")
    await stock.stock_edit_entry(grocy, (await _entries(grocy, "Eggs"))[-1]["id"], open=True)

    await stock.stock_inventory(grocy, "Eggs", 3, opened_amount=1)
    assert await _held(grocy, "Eggs") == {("Fridge", "opened"): 1, ("Fridge", "unopened"): 2}


async def test_merge_moves_every_record_and_deletes_the_product(grocy):
    items = await _by_name(grocy, "products")
    keep, remove = items["Whole Milk"]["id"], items["Oat Milk"]["id"]
    recipe = (await _by_name(grocy, "recipes"))["Tomato Omelette"]["id"]
    await grocy.create_object("recipes_pos", {"recipe_id": recipe, "product_id": remove})
    await stock.stock_add(grocy, "Whole Milk", 1, price=1)
    await stock.stock_add(grocy, "Oat Milk", 2, price=2)

    async def of(entity: str, field: str) -> dict[int, list]:
        found: defaultdict[int, list] = defaultdict(list)
        for row in await grocy.get_objects(entity):
            if row["product_id"] in (keep, remove):
                found[row["product_id"]].append(row[field])
        return {product_id: sorted(values) for product_id, values in found.items()}

    fields = {
        "stock": "price",
        "stock_log": "price",
        "product_barcodes": "barcode",
        "shopping_list": "amount",
        "recipes_pos": "recipe_id",
    }
    before = {entity: await of(entity, field) for entity, field in fields.items()}
    assert all(set(rows) == {keep, remove} for rows in before.values())

    await product_merge.product_merge(grocy, "Whole Milk", "Oat Milk")
    for entity, field in fields.items():
        everything = sorted(before[entity][keep] + before[entity][remove])
        assert await of(entity, field) == {keep: everything}, entity
    assert "Oat Milk" not in await _by_name(grocy, "products")
    assert await _held(grocy, "Whole Milk") == {("Fridge", "unopened"): 3}


async def test_product_copy_takes_settings_and_conversions_but_no_barcodes_or_stock(grocy):
    units = await _by_name(grocy, "quantity_units")
    eggs = (await _by_name(grocy, "products"))["Eggs"]["id"]
    await grocy.update_object("products", eggs, {"min_stock_amount": 4, "calories": 78})
    carton = {"from_qu_id": units["carton"]["id"], "to_qu_id": units["Piece"]["id"], "factor": 10}
    await grocy.create_object("quantity_unit_conversions", {**carton, "product_id": eggs})
    try:
        await grocy.require_version("4.7.1", "Copying a product")
    except GrocyVersionError:
        before = await _by_name(grocy, "products")
        with pytest.raises(GrocyVersionError):
            await products.product_copy_data(grocy, "Eggs", "Quail Eggs")
        assert await _by_name(grocy, "products") == before
        return

    await products.product_copy_data(grocy, "Eggs", "Quail Eggs")

    items = await _by_name(grocy, "products")
    own = {"id", "name", "row_created_timestamp"}
    original, copy = items["Eggs"], items["Quail Eggs"]
    assert {k: v for k, v in copy.items() if k not in own} == {
        k: v for k, v in original.items() if k not in own
    }

    async def rows(entity: str, product: dict) -> list[dict]:
        return await grocy.get_objects(entity, f"product_id={product['id']}")

    async def conversions(product: dict) -> set[tuple]:
        found = await rows("quantity_unit_conversions", product)
        return {(row["from_qu_id"], row["to_qu_id"], row["factor"]) for row in found}

    assert tuple(carton.values()) in await conversions(copy)
    assert await conversions(copy) == await conversions(original)
    for entity in ("product_barcodes", "stock"):
        assert await rows(entity, original) and not await rows(entity, copy)


async def test_recipe_copy_has_the_ingredients_rounding_and_nested_recipes(grocy):
    names = await _by_name(grocy, "recipes")
    source = names["Tomato Omelette"]["id"]
    positions = await grocy.get_objects("recipes_pos", f"recipe_id={source}")
    await grocy.update_object("recipes_pos", positions[1]["id"], {"round_up": 1})
    await grocy.update_object("recipes", source, {"base_servings": 2, "desired_servings": 4})
    nested = {"includes_recipe_id": names["Grilled Cheese"]["id"], "servings": 2}
    await grocy.create_object("recipes_nestings", {"recipe_id": source, **nested})

    await recipes.recipe_copy(grocy, "Tomato Omelette", "Omelette for two")

    copy = (await _by_name(grocy, "recipes"))["Omelette for two"]
    assert (copy["description"], copy["base_servings"], copy["desired_servings"]) == (
        names["Tomato Omelette"]["description"],
        2,
        2,
    )

    async def rows(entity: str, recipe_id: int, *fields: str) -> list[tuple]:
        found = await grocy.get_objects(entity, f"recipe_id={recipe_id}")
        return [tuple(row[field] for field in fields) for row in found]

    for entity, *fields in (
        ("recipes_pos", "product_id", "amount", "qu_id", "round_up"),
        ("recipes_nestings", "includes_recipe_id", "servings"),
    ):
        copied = await rows(entity, copy["id"], *fields)
        assert copied and copied == await rows(entity, source, *fields)


async def test_undo_of_the_transaction_brings_back_a_consumed_recipe(grocy):
    before = await _in_stock(grocy)
    await recipes.recipe_consume(grocy, "Tomato Omelette")
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 3}
    assert await _held(grocy, "Tomatoes") == {("Fridge", "unopened"): 2}
    assert await _held(grocy, "Onions") == {("Pantry", "unopened"): 2}

    await stock.stock_undo(grocy, await _last_booking(grocy), whole_transaction=True)
    assert await _in_stock(grocy) == before


async def test_recipe_with_short_ingredients_is_consumed_only_when_allowed(grocy):
    """There is no milk and no butter; Grocy itself would take the flour and the eggs."""
    before = await _in_stock(grocy)
    with pytest.raises(GrocyValidationError):
        await recipes.recipe_consume(grocy, "Fluffy Pancakes")
    assert await _in_stock(grocy) == before

    await recipes.recipe_consume(grocy, "Fluffy Pancakes", allow_partial=True)
    assert await _held(grocy, "Flour") == {("Pantry", "unopened"): 200}
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 4}


async def test_below_min_stock_raises_what_the_list_holds_and_adds_it_once(grocy):
    items = await _by_name(grocy, "products")
    weekly = (await _by_name(grocy, "shopping_lists"))["Weekly"]["id"]
    wanted = {"Rice": 5, "Pasta": 3, "Eggs": 6}  # there are 2, 0 and 6; the list holds 2 Pasta
    for name, amount in wanted.items():
        await grocy.update_object("products", items[name]["id"], {"min_stock_amount": amount})

    for _ in range(2):
        await shopping.shopping_list_add_below_min_stock(grocy, weekly)
        listed = [
            (name, row["amount"])
            for row in await grocy.get_objects("shopping_list", f"shopping_list_id={weekly}")
            for name in wanted
            if row["product_id"] == items[name]["id"]
        ]
        assert sorted(listed) == [("Pasta", 3), ("Rice", 3)]


async def test_chore_undo_takes_back_the_execution_but_not_the_product_consumed(grocy):
    chore = (await _by_name(grocy, "chores"))["Take out recycling"]
    eggs = (await _by_name(grocy, "products"))["Eggs"]["id"]
    consumes = {"consume_product_on_execution": 1, "product_id": eggs, "product_amount": 2}
    await grocy.update_object("chores", chore["id"], consumes)
    due = (await _chore(grocy, chore["id"]))["next_estimated_execution_time"]
    now = await grocy.get_local_time()
    done = (now - timedelta(days=1)).replace(microsecond=0)

    await chores.chore_execute(grocy, chore["name"], tracked_time=done.isoformat())
    state = await _chore(grocy, chore["id"])
    assert state["last_tracked_time"] == done.strftime("%Y-%m-%d %H:%M:%S")
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 4}

    await chores.chore_undo(grocy, chore["name"])
    state = await _chore(grocy, chore["id"])
    assert (state["last_tracked_time"], state["next_estimated_execution_time"]) == (None, due)
    assert await _held(grocy, "Eggs") == {("Fridge", "unopened"): 4}
