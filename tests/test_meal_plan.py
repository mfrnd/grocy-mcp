"""Tests for the meal plan core module."""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest

from grocy_mcp.core.meal_plan import (
    meal_plan_add,
    meal_plan_list,
    meal_plan_remove,
    meal_plan_shopping,
    meal_plan_shopping_apply_data,
    meal_plan_shopping_preview_data,
    meal_plan_shopping_preview_text,
    meal_plan_summary_data,
)
from grocy_mcp.exceptions import GrocyServerError, GrocyValidationError


async def test_meal_plan_list():
    client = AsyncMock()
    client.get_objects.side_effect = [
        # meal_plan
        [
            {"id": 1, "day": "2026-04-05", "recipe_id": 1, "type": "recipe", "note": ""},
            {"id": 2, "day": "2026-04-06", "recipe_id": None, "type": "note", "note": "Eat out"},
        ],
        # recipes
        [{"id": 1, "name": "Pancakes"}],
        # sections
        [],
    ]
    result = await meal_plan_list(client)
    assert "2026-04-05" in result
    assert "Pancakes" in result
    assert "Eat out" in result
    assert "[1]" in result
    assert "[2]" in result


async def test_meal_plan_list_empty():
    client = AsyncMock()
    client.get_objects.return_value = []
    result = await meal_plan_list(client)
    assert result == "No meal plan entries found."


async def test_meal_plan_add_recipe():
    client = AsyncMock()
    client.create_object.return_value = 10
    client.get_recipe.return_value = {"id": 5, "name": "Pancakes", "base_servings": 4}
    with patch("grocy_mcp.core.meal_plan.resolve_recipe", return_value=5):
        result = await meal_plan_add(client, "2026-04-07", recipe="Pancakes")
    # at the recipe's base servings, as Grocy's own form plans it; Grocy would store 1
    client.create_object.assert_called_once_with(
        "meal_plan", {"day": "2026-04-07", "recipe_id": 5, "type": "recipe", "recipe_servings": 4}
    )
    assert result == "Meal plan entry added for 2026-04-07: recipe 'Pancakes' (4 servings) (ID 10)."


async def test_meal_plan_add_takes_the_servings_given():
    client = AsyncMock()
    client.create_object.return_value = 10
    with patch("grocy_mcp.core.meal_plan.resolve_recipe", return_value=5):
        await meal_plan_add(client, "2026-04-07", recipe="Pancakes", servings=2)
    assert client.create_object.call_args.args[1]["recipe_servings"] == 2
    client.get_recipe.assert_not_called()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"note": "Leftovers", "servings": 2}, "servings needs a recipe"),
        ({"recipe": "Pancakes", "servings": 0}, "servings must be more than 0"),
    ],
)
async def test_meal_plan_add_refuses_servings_it_cannot_use(kwargs, message):
    client = AsyncMock()
    with pytest.raises(GrocyValidationError, match=message):
        await meal_plan_add(client, "2026-04-07", **kwargs)
    client.create_object.assert_not_called()


async def test_meal_plan_add_note():
    client = AsyncMock()
    client.create_object.return_value = 11
    result = await meal_plan_add(client, "2026-04-08", note="Leftovers")
    client.create_object.assert_called_once_with(
        "meal_plan", {"day": "2026-04-08", "type": "note", "note": "Leftovers"}
    )
    assert "2026-04-08" in result
    assert "'Leftovers'" in result


async def test_meal_plan_remove():
    client = AsyncMock()
    result = await meal_plan_remove(client, 3)
    client.delete_object.assert_called_once_with("meal_plan", 3)
    assert "3" in result
    assert "removed" in result.lower()


@pytest.mark.parametrize(
    "call",
    [
        lambda client: meal_plan_add(client, "2026-12-20T00:00Z", note="Leftovers"),
        lambda client: meal_plan_shopping(client, start_date="20.12.2026"),
        lambda client: meal_plan_summary_data(client, end_date="2026-12-20 18:00"),
    ],
)
async def test_a_day_that_is_not_a_date_is_refused_before_grocy_is_asked(call):
    client = AsyncMock()
    with pytest.raises(GrocyValidationError, match="must be formatted as YYYY-MM-DD"):
        await call(client)
    assert client.mock_calls == []


# --- meal-plan shopping against a small Grocy ---

TODAY = "2026-12-21"
EGGS, FLOUR, MILK, SALT = 1, 2, 3, 4
NAMES = {EGGS: "Eggs", FLOUR: "Flour", MILK: "Milk", SALT: "Salt"}
PIECE, GRAM, PACK = 1, 2, 3


def _meal(entry_id: int, day: str, recipe_id: int = 7, servings: float = 1, **fields) -> dict:
    return {
        "id": entry_id,
        "day": day,
        "type": "recipe",
        "recipe_id": recipe_id,
        "recipe_servings": servings,
        "done": 0,
        **fields,
    }


def _row(recipe_id: int, product_id: int, amount: float, **fields) -> dict:
    """A `recipes_pos_resolved` row of a real recipe, at the recipe's desired servings."""
    return {
        "recipe_id": recipe_id,
        "recipe_pos_id": 100 * recipe_id + product_id,
        "product_id": product_id,
        "product_name": NAMES[product_id],
        "recipe_amount": amount,
        "qu_id": PIECE,
        "only_check_single_unit_in_stock": 0,
        **fields,
    }


def _grocy(meals, rows, stock=None, shopping=None, unchecked=(), recipes=None, conversions=()):
    """A client whose Grocy holds `meals`; recipe 7 is for 1 serving unless `recipes` says."""
    client = AsyncMock()
    client.get_local_time.return_value = datetime.fromisoformat(f"{TODAY} 18:00:00")
    lines = list(shopping or [])
    objects = {
        "meal_plan": meals,
        "recipes": recipes
        or [{"id": 7, "name": "Pancakes", "base_servings": 1, "desired_servings": 1}],
        "recipes_pos": [{"id": row_id} for row_id in unchecked],
        "products": [
            {
                "id": pid,
                "name": name,
                "qu_id_stock": GRAM if pid == SALT else PIECE,
                "qu_id_purchase": PACK,
            }
            for pid, name in NAMES.items()
        ],
        "quantity_units": [
            {"id": PIECE, "name": "piece", "name_plural": "pieces"},
            {"id": GRAM, "name": "gram", "name_plural": "grams"},
            {"id": PACK, "name": "pack", "name_plural": "packs"},
        ],
        "shopping_list": lines,
        "shopping_lists": [{"id": 1}, {"id": 2}],
    }

    def get_objects(entity, query=None):
        if entity == "recipes_pos_resolved":
            # Grocy filters by the query; the code must ask for one recipe at a time
            recipe_id = int(query.removeprefix("recipe_id="))
            return [row for row in rows if row["recipe_id"] == recipe_id]
        if entity == "quantity_unit_conversions_resolved":
            product_id = int(query.removeprefix("product_id="))
            return [c for c in conversions if c["product_id"] == product_id]
        return objects[entity]

    client.get_objects.side_effect = get_objects
    client.get_object.side_effect = lambda entity, obj_id: next(
        line for line in lines if line["id"] == obj_id
    )
    client.get_shopping_list.side_effect = lambda list_id: [
        line for line in lines if line.get("shopping_list_id") == list_id
    ]
    client.get_stock.return_value = [
        {"product_id": pid, "amount_aggregated": amount} for pid, amount in (stock or {}).items()
    ]
    return client


def _to_buy(preview: dict) -> dict[str, float]:
    return {action["product_name"]: action["amount"] for action in preview["actions"]}


async def test_meals_that_share_a_product_are_netted_once_against_stock():
    # two meals each need 3 eggs, 5 are in stock: Grocy's own button orders none
    meals = [_meal(1, "2026-12-22"), _meal(2, "2026-12-23")]
    client = _grocy(meals, [_row(7, EGGS, 3)], stock={EGGS: 5})

    preview = await meal_plan_shopping_preview_data(client)

    assert preview["actions"] == [
        {
            "action": "add",
            "product_id": EGGS,
            "product_name": "Eggs",
            "list_id": 1,
            "amount": 1.0,
            "qu_id": PACK,
        }
    ]
    assert preview["products"][0]["needed"] == 6
    client.add_shopping_list_item.assert_not_called()


async def test_a_meal_counts_at_its_servings_and_a_nested_recipe_at_its_own_base():
    # Lasagne for 4 (base 4, desired 1) holds 1 serving of Sauce (base 2): half a batch of
    # sauce for 4 servings. Grocy's view gives the real recipe's rows at its desired servings.
    recipes = [
        {"id": 7, "name": "Lasagne", "base_servings": 4, "desired_servings": 1},
        {"id": 8, "name": "Sauce", "base_servings": 2, "desired_servings": 1},
    ]
    # rows of Lasagne at 1 of 4 servings: own 400 g flour / 4, sauce milk 2 / 4 / 2
    rows = [_row(7, FLOUR, 100), _row(7, MILK, 0.25)]
    client = _grocy([_meal(1, "2026-12-22", servings=4)], rows, recipes=recipes)

    preview = await meal_plan_shopping_preview_data(client)

    assert _to_buy(preview) == {"Flour": 400, "Milk": 1}


async def test_planned_products_count_and_done_meals_and_past_days_do_not():
    meals = [
        _meal(1, "2026-12-20"),  # yesterday, not done: in the past
        _meal(2, "2026-12-22", done=1),  # cooked already
        _meal(3, "2026-12-22", type="product", recipe_id=None, product_id=MILK, product_amount=2),
    ]
    client = _grocy(meals, [_row(7, EGGS, 3)])

    assert _to_buy(await meal_plan_shopping_preview_data(client)) == {"Milk": 2}


async def test_every_line_counts_once_so_a_second_run_adds_nothing():
    meals = [_meal(1, "2026-12-22"), _meal(2, "2026-12-23")]
    shopping = [
        # ticked off: bought, not yet booked into stock
        {"id": 50, "product_id": EGGS, "amount": 1, "shopping_list_id": 2, "done": 1},
        {"id": 51, "product_id": EGGS, "amount": 1, "shopping_list_id": 1},
        {"id": 52, "product_id": None, "note": "Candles", "amount": 1, "shopping_list_id": 1},
    ]
    client = _grocy(meals, [_row(7, EGGS, 3)], {EGGS: 4}, shopping)

    preview = await meal_plan_shopping_preview_data(client)

    assert preview["actions"] == []
    assert meal_plan_shopping_preview_text(preview).splitlines() == [
        (
            "Nothing to put on a shopping list for the meals from 2026-12-21 to the end of the "
            "plan: stock and the lists cover it."
        ),
        # the ticked egg is what keeps it from being ordered
        (
            "1 piece of 'Eggs' on a list are ticked off and count as bought; if they are "
            "booked into stock already, clear them from the list and preview again."
        ),
    ]


async def test_an_open_line_on_the_list_is_raised_and_a_ticked_one_is_not():
    meals = [_meal(1, "2026-12-22")]
    shopping = [
        {"id": 50, "product_id": EGGS, "amount": 1, "shopping_list_id": 2, "done": 1},
        {"id": 51, "product_id": EGGS, "amount": 1, "shopping_list_id": 2},
    ]
    client = _grocy(meals, [_row(7, EGGS, 4)], shopping=shopping)

    preview = await meal_plan_shopping_preview_data(client, list_id=2)

    assert preview["actions"] == [
        {
            "action": "raise",
            "product_id": EGGS,
            "product_name": "Eggs",
            "list_id": 2,
            "amount": 2.0,
            "shopping_item_id": 51,
            "previous_amount": 1.0,
            "new_amount": 3.0,
        }
    ]


async def test_a_raise_covers_the_whole_shortfall_so_a_second_preview_adds_nothing():
    # an open line with three decimals, as Grocy's own adding or a unit conversion leaves it
    shopping = [{"id": 51, "product_id": EGGS, "amount": 1.005, "shopping_list_id": 1}]
    client = _grocy([_meal(1, "2026-12-22")], [_row(7, EGGS, 2.005)], shopping=shopping)

    action = (await meal_plan_shopping_preview_data(client))["actions"][0]
    await meal_plan_shopping_apply_data(client, [action])

    client.update_shopping_list_item.assert_awaited_once_with(51, {"amount": 1.005 + 1.0})
    shopping[0]["amount"] = 2.005
    assert (await meal_plan_shopping_preview_data(client))["actions"] == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"amount": 0.5}, "new_amount must be previous_amount \\+ amount"),
        ({"previous_amount": float("inf")}, "previous_amount must be a finite number"),
        ({"amount": float("inf"), "new_amount": None}, "must be a finite number"),
    ],
)
async def test_the_apply_refuses_a_raise_that_does_not_add_up(change, message):
    client = _grocy([], [])
    action = {
        "action": "raise",
        "product_id": EGGS,
        "list_id": 1,
        "amount": 2,
        "shopping_item_id": 51,
        "previous_amount": 1,
        "new_amount": 3,
        **change,
    }

    with pytest.raises(GrocyValidationError, match=message):
        await meal_plan_shopping_apply_data(client, [action])
    client.update_shopping_list_item.assert_not_called()


async def test_a_parent_and_its_child_needed_together_are_named():
    client = _grocy([_meal(1, "2026-12-22")], [_row(7, EGGS, 1), _row(7, MILK, 1)])
    products = client.get_objects.side_effect("products")
    products[MILK - 1]["parent_product_id"] = EGGS

    preview = await meal_plan_shopping_preview_data(client)

    assert preview["warnings"] == [
        (
            "'Milk' and its parent 'Eggs' are both needed and counted apart, though the "
            "parent's stock holds the child's: check them."
        )
    ]


async def test_meals_before_the_window_use_stock_and_then_list_lines_first():
    # this week's meal needs 3 eggs: 2 in stock, 1 on the list for it
    meals = [_meal(1, "2026-12-22"), _meal(2, "2026-12-28")]
    shopping = [{"id": 50, "product_id": EGGS, "amount": 1, "shopping_list_id": 1}]
    client = _grocy(meals, [_row(7, EGGS, 3)], stock={EGGS: 2}, shopping=shopping)

    preview = await meal_plan_shopping_preview_data(client, start_date="2026-12-28")

    assert _to_buy(preview) == {"Eggs": 3}
    assert preview["products"][0]["held_back"] == 3


async def test_unchecked_ingredients_are_left_out():
    rows = [_row(7, FLOUR, 500), _row(7, EGGS, 2)]
    client = _grocy([_meal(1, "2026-12-22")], rows, unchecked=(rows[0]["recipe_pos_id"],))

    assert _to_buy(await meal_plan_shopping_preview_data(client)) == {"Eggs": 2}


async def test_any_amount_is_ordered_in_its_recipe_amount_when_nothing_is_left():
    # salt is kept in grams; the recipe asks for "1 pack, any amount will do"
    meals = [_meal(1, "2026-12-22"), _meal(2, "2026-12-23", recipe_id=8)]
    recipes = [
        {"id": 7, "name": "Brine", "base_servings": 1, "desired_servings": 1},
        {"id": 8, "name": "Soup", "base_servings": 1, "desired_servings": 1},
    ]
    rows = [
        _row(7, SALT, 300, qu_id=GRAM),
        _row(8, SALT, 1, qu_id=PACK, only_check_single_unit_in_stock=1),
    ]
    conversions = [{"product_id": SALT, "from_qu_id": PACK, "to_qu_id": GRAM, "factor": 500}]
    client = _grocy(meals, rows, stock={SALT: 300}, recipes=recipes, conversions=conversions)

    # the brine uses up the 300 g, so the soup's pack is ordered, converted to grams
    assert _to_buy(await meal_plan_shopping_preview_data(client)) == {"Salt": 500}


async def test_a_meal_planned_at_one_serving_of_a_bigger_recipe_is_named():
    recipes = [{"id": 7, "name": "Lasagne", "base_servings": 4, "desired_servings": 1}]
    client = _grocy([_meal(5, "2026-12-22")], [_row(7, EGGS, 1)], recipes=recipes)

    preview = await meal_plan_shopping_preview_data(client)

    assert preview["warnings"] == [
        (
            "'Lasagne' on 2026-12-22 (entry 5) is planned at 1 serving, the recipe at 4: "
            "check the servings."
        )
    ]


async def test_a_start_in_the_past_leaves_the_days_before_today_out():
    meals = [_meal(1, "2026-12-20"), _meal(2, "2026-12-22")]
    client = _grocy(meals, [_row(7, EGGS, 2)])

    preview = await meal_plan_shopping_preview_data(client, start_date="2026-12-14")

    assert preview["start_date"] == TODAY
    assert _to_buy(preview) == {"Eggs": 2}
    assert preview["warnings"] == [
        "Days before today (2026-12-21) are left out: their meals are cooked or past."
    ]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"list_id": 9}, "There is no shopping list with ID 9."),
        ({"start_date": "2026-12-28", "end_date": "2026-12-27"}, "end_date 2026-12-27 is before"),
    ],
)
async def test_an_unknown_list_or_an_end_before_the_start_is_refused(kwargs, message):
    client = _grocy([_meal(1, "2026-12-22")], [_row(7, EGGS, 3)])

    with pytest.raises(GrocyValidationError, match=message):
        await meal_plan_shopping_preview_data(client, **kwargs)


async def test_the_apply_writes_the_previewed_actions_exactly():
    shopping = [{"id": 51, "product_id": EGGS, "amount": 1, "shopping_list_id": 1}]
    client = _grocy([], [], shopping=shopping)
    actions = [
        {
            "action": "raise",
            "product_id": EGGS,
            "product_name": "Eggs",
            "list_id": 1,
            "amount": 2,
            "shopping_item_id": 51,
            "previous_amount": 1,
            "new_amount": 3,
        },
        {
            "action": "add",
            "product_id": MILK,
            "product_name": "Milk",
            "list_id": 1,
            "amount": 2,
            "qu_id": PACK,
        },
    ]

    result = await meal_plan_shopping_apply_data(client, actions)

    assert result["applied_count"] == 2
    client.update_shopping_list_item.assert_awaited_once_with(51, {"amount": 3})
    client.add_shopping_list_item.assert_awaited_once_with(MILK, 2, 1, qu_id=PACK)
    client.get_objects.assert_not_called()  # nothing is worked out again


@pytest.mark.parametrize(
    "line",
    [
        {"id": 51, "product_id": EGGS, "amount": 2, "shopping_list_id": 1},  # amount changed
        {"id": 51, "product_id": EGGS, "amount": 1, "shopping_list_id": 1, "done": 1},  # ticked
    ],
)
async def test_the_apply_refuses_a_line_that_changed_since_the_preview(line):
    client = _grocy([], [], shopping=[line])
    action = {
        "action": "raise",
        "product_id": EGGS,
        "list_id": 1,
        "amount": 2,
        "shopping_item_id": 51,
        "previous_amount": 1,
        "new_amount": 3,
    }

    with pytest.raises(GrocyValidationError, match="changed since the preview"):
        await meal_plan_shopping_apply_data(client, [action])
    client.update_shopping_list_item.assert_not_called()


async def test_the_apply_refuses_to_add_a_product_that_got_an_open_line():
    shopping = [{"id": 60, "product_id": MILK, "amount": 1, "shopping_list_id": 1}]
    client = _grocy([], [], shopping=shopping)
    actions = [
        {"action": "add", "product_id": EGGS, "list_id": 1, "amount": 1},
        {"action": "add", "product_id": MILK, "list_id": 1, "amount": 2},
    ]

    with pytest.raises(GrocyValidationError) as error:
        await meal_plan_shopping_apply_data(client, actions)

    assert "Stopped at item 1" in str(error.value)
    assert "Already applied, do not send again: item 0" in str(error.value)
    client.add_shopping_list_item.assert_awaited_once_with(EGGS, 1, 1, qu_id=None)


async def test_the_one_step_tool_writes_what_the_preview_shows():
    client = _grocy([_meal(1, "2026-12-22")], [_row(7, EGGS, 3)], stock={EGGS: 1})

    result = await meal_plan_shopping(client)

    assert result.splitlines() == [
        "Put on shopping list 1 for the meals from 2026-12-21 to the end of the plan:",
        "  Eggs: 2 pieces",
    ]
    client.add_shopping_list_item.assert_awaited_once_with(EGGS, 2.0, 1, qu_id=PACK)


async def test_a_failed_write_of_the_one_step_tool_is_not_reported_as_done():
    client = _grocy([_meal(1, "2026-12-22")], [_row(7, EGGS, 3)])
    client.add_shopping_list_item.side_effect = GrocyServerError("down")

    with pytest.raises(GrocyServerError):
        await meal_plan_shopping(client)
