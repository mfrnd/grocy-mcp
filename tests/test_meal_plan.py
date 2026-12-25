"""Tests for the meal plan core module."""

from unittest.mock import AsyncMock, patch

import pytest

from grocy_mcp.core.calendar import calendar_summary
from grocy_mcp.core.meal_plan import (
    meal_plan_add,
    meal_plan_add_to_shopping_list,
    meal_plan_list,
    meal_plan_remove,
    meal_plan_summary,
    meal_plan_summary_data,
    workflow_meal_plan_shopping_apply_data,
    workflow_meal_plan_shopping_preview_data,
    workflow_meal_plan_shopping_preview_text,
)
from grocy_mcp.exceptions import GrocyValidationError
from tests.shopping_fakes import (
    EGGS,
    FLOUR,
    GRAM,
    MILK,
    OAT_MILK,
    PACK,
    PIECE,
    SALT,
    TODAY,
    a_line_appears_while_writing,
    fake_grocy,
    planned_meal,
    recipe_row,
    to_buy,
)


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


async def test_a_planned_product_is_shown_by_its_name():
    client = AsyncMock()
    client.get_objects.side_effect = lambda entity: {
        "meal_plan": [
            {"id": 3, "day": "2026-04-06", "recipe_id": None, "type": "product", "product_id": 5}
        ],
        "products": [{"id": 5, "name": "Skyr"}],
    }.get(entity, [])
    client.get_tasks.return_value = client.get_chores.return_value = []
    client.get_batteries.return_value = []

    assert "[3] 2026-04-06 (product) — Skyr" in await meal_plan_list(client)
    assert "[3] 2026-04-06 — Skyr" in await meal_plan_summary(client)
    assert "[3] 2026-04-06 — Skyr" in await calendar_summary(client)


async def test_meal_plan_list_empty():
    client = AsyncMock()
    client.get_objects.return_value = []
    result = await meal_plan_list(client)
    assert result == "No meal plan entries found."


@pytest.mark.parametrize(("servings", "planned"), [(None, 4), (2, 2)])
async def test_meal_plan_add_recipe(servings, planned):
    client = AsyncMock()
    client.create_object.return_value = 10
    client.get_recipe.return_value = {"id": 5, "name": "Pancakes", "base_servings": 4}
    with patch("grocy_mcp.core.meal_plan.resolve_recipe", return_value=5):
        result = await meal_plan_add(client, "2026-04-07", recipe="Pancakes", servings=servings)
    # without servings at the recipe's base servings, as Grocy's own form plans it;
    # Grocy would store 1
    client.create_object.assert_called_once_with(
        "meal_plan",
        {"day": "2026-04-07", "recipe_id": 5, "type": "recipe", "recipe_servings": planned},
    )
    assert result == (
        f"Meal plan entry added for 2026-04-07: recipe 'Pancakes' ({planned} servings) (ID 10)."
    )
    assert client.get_recipe.called is (servings is None)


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
        lambda client: meal_plan_add_to_shopping_list(client, start_date="20.12.2026"),
        lambda client: meal_plan_summary_data(client, end_date="2026-12-20 18:00"),
    ],
)
async def test_a_day_that_is_not_a_date_is_refused_before_grocy_is_asked(call):
    client = AsyncMock()
    with pytest.raises(GrocyValidationError, match="must be formatted as YYYY-MM-DD"):
        await call(client)
    assert client.mock_calls == []


# --- meal-plan shopping against a small Grocy ---


async def test_meals_that_share_a_product_are_netted_once_against_stock():
    # two meals each need 3 eggs, 5 are in stock: Grocy's own button orders none
    meals = [planned_meal(1, "2026-12-22"), planned_meal(2, "2026-12-23")]
    client = fake_grocy(meals, [recipe_row(7, EGGS, 3)], stock={EGGS: 5})

    preview = await workflow_meal_plan_shopping_preview_data(client)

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
    rows = [recipe_row(7, FLOUR, 100), recipe_row(7, MILK, 0.25)]
    client = fake_grocy([planned_meal(1, "2026-12-22", servings=4)], rows, recipes=recipes)

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert to_buy(preview) == {"Flour": 400, "Milk": 1}


async def test_planned_products_count_and_done_meals_and_past_days_do_not():
    meals = [
        planned_meal(1, "2026-12-20"),  # yesterday, not done: in the past
        planned_meal(2, "2026-12-22", done=1),  # cooked already
        planned_meal(
            3, "2026-12-22", type="product", recipe_id=None, product_id=MILK, product_amount=2
        ),
    ]
    client = fake_grocy(meals, [recipe_row(7, EGGS, 3)])

    assert to_buy(await workflow_meal_plan_shopping_preview_data(client)) == {"Milk": 2}


async def test_every_line_counts_once_so_a_second_run_adds_nothing():
    meals = [planned_meal(1, "2026-12-22"), planned_meal(2, "2026-12-23")]
    shopping = [
        # ticked off: bought, not yet booked into stock
        {"id": 50, "product_id": EGGS, "amount": 1, "shopping_list_id": 2, "done": 1},
        {"id": 51, "product_id": EGGS, "amount": 1, "shopping_list_id": 1},
        {"id": 52, "product_id": None, "note": "Candles", "amount": 1, "shopping_list_id": 1},
    ]
    client = fake_grocy(meals, [recipe_row(7, EGGS, 3)], {EGGS: 4}, shopping)

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert preview["actions"] == []
    assert workflow_meal_plan_shopping_preview_text(preview).splitlines() == [
        (
            "Nothing to put on a shopping list for the meals from 2026-12-21 to the end of the "
            "plan: stock and the lists cover it."
        ),
        # the ticked egg is what keeps it from being ordered
        (
            "1 piece of 'Eggs' on a list are ticked off and count as bought; if they are "
            "booked into stock already, clear them from the list and work it out again."
        ),
    ]


async def test_a_ticked_line_that_keeps_nothing_from_being_ordered_is_not_named():
    # stock covers the 3 eggs, and would without the ticked one
    shopping = [{"id": 50, "product_id": EGGS, "amount": 1, "shopping_list_id": 2, "done": 1}]
    client = fake_grocy(
        [planned_meal(1, "2026-12-22")], [recipe_row(7, EGGS, 3)], {EGGS: 3}, shopping
    )

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert preview["actions"] == []
    assert preview["warnings"] == []


async def test_an_open_line_on_the_list_is_raised_and_a_ticked_one_is_not():
    meals = [planned_meal(1, "2026-12-22")]
    shopping = [
        {"id": 50, "product_id": EGGS, "amount": 1, "shopping_list_id": 2, "done": 1},
        {"id": 51, "product_id": EGGS, "amount": 1, "shopping_list_id": 2},
    ]
    client = fake_grocy(meals, [recipe_row(7, EGGS, 4)], shopping=shopping)

    preview = await workflow_meal_plan_shopping_preview_data(client, list_id=2)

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
    client = fake_grocy(
        [planned_meal(1, "2026-12-22")], [recipe_row(7, EGGS, 2.005)], shopping=shopping
    )

    action = (await workflow_meal_plan_shopping_preview_data(client))["actions"][0]
    await workflow_meal_plan_shopping_apply_data(client, [action])

    client.update_shopping_list_item.assert_awaited_once_with(51, {"amount": 1.005 + 1.0})
    shopping[0]["amount"] = 2.005
    assert (await workflow_meal_plan_shopping_preview_data(client))["actions"] == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"amount": 0.5}, "new_amount must be previous_amount \\+ amount"),
        ({"previous_amount": float("inf")}, "previous_amount must be a finite number"),
        ({"amount": float("inf"), "new_amount": None}, "must be a finite number"),
    ],
)
async def test_the_apply_refuses_a_raise_that_does_not_add_up(change, message):
    client = fake_grocy([], [])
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
        await workflow_meal_plan_shopping_apply_data(client, [action])
    client.update_shopping_list_item.assert_not_called()


def _oat_milk_under_milk(client, **fields) -> None:
    """Make Oat milk a child product of Milk in `client`'s Grocy."""
    products = client.get_objects.side_effect("products")
    products[OAT_MILK - 1].update(parent_product_id=MILK, **fields)


def _available(preview: dict) -> dict[str, float]:
    return {item["product_name"]: item["available"] for item in preview["products"]}


async def test_a_parent_needed_with_its_child_gets_only_what_the_child_leaves():
    # 3 cartons of oat milk: the porridge takes 2, the pancakes' milk counts on the third
    rows = [recipe_row(7, MILK, 2), recipe_row(7, OAT_MILK, 2)]
    client = fake_grocy([planned_meal(1, "2026-12-22")], rows, stock={OAT_MILK: 3})
    _oat_milk_under_milk(client)

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert to_buy(preview) == {"Milk": 1}
    assert _available(preview) == {"Milk": 1, "Oat milk": 3}
    assert preview["warnings"] == []


async def test_a_parent_needed_before_the_window_uses_its_childs_stock_first():
    meals = [planned_meal(1, "2026-12-22", recipe_id=8), planned_meal(2, "2026-12-28")]
    recipes = [
        {"id": 7, "name": "Porridge", "base_servings": 1, "desired_servings": 1},
        {"id": 8, "name": "Pancakes", "base_servings": 1, "desired_servings": 1},
    ]
    rows = [recipe_row(8, MILK, 3), recipe_row(7, OAT_MILK, 2)]
    client = fake_grocy(meals, rows, stock={OAT_MILK: 3}, recipes=recipes)
    _oat_milk_under_milk(client)

    preview = await workflow_meal_plan_shopping_preview_data(client, start_date="2026-12-28")

    assert to_buy(preview) == {"Oat milk": 2}


@pytest.mark.parametrize(
    ("conversions", "milk", "warned"),
    [
        # a pack of oat milk is 2 pieces: the pack left over covers 2 of the 3
        ([{"product_id": OAT_MILK, "from_qu_id": PACK, "to_qu_id": PIECE, "factor": 2}], 1, False),
        # without a conversion Grocy counts the pack as 1 piece
        ([], 2, True),
    ],
)
async def test_a_child_in_another_unit_counts_for_its_parent_through_a_conversion(
    conversions, milk, warned
):
    rows = [recipe_row(7, MILK, 3), recipe_row(7, OAT_MILK, 1, qu_id=PACK)]
    client = fake_grocy(
        [planned_meal(1, "2026-12-22")], rows, stock={OAT_MILK: 2}, conversions=conversions
    )
    _oat_milk_under_milk(client, qu_id_stock=PACK)

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert to_buy(preview) == {"Milk": milk}
    assert len(preview["warnings"]) == int(warned)


@pytest.mark.parametrize(
    ("earlier_milk", "some", "eggs"),
    [
        # the oat milk covers the earlier meal, the eggs stay for the window's
        (2, 0, None),
        # the same for eggs the window only needs some of
        (2, 1, None),
        # the earlier meal needs more than the oat milk: it comes first, and takes an egg
        (3, 0, 1),
    ],
)
async def test_a_parent_needed_before_the_window_spares_what_the_windows_children_need(
    earlier_milk, some, eggs
):
    meals = [planned_meal(1, "2026-12-22", recipe_id=8), planned_meal(2, "2026-12-28")]
    recipes = [
        {"id": 7, "name": "Omelette", "base_servings": 1, "desired_servings": 1},
        {"id": 8, "name": "Pancakes", "base_servings": 1, "desired_servings": 1},
    ]
    eggs_row = recipe_row(7, EGGS, 2, only_check_single_unit_in_stock=some)
    rows = [recipe_row(8, MILK, earlier_milk), eggs_row]
    client = fake_grocy(meals, rows, stock={EGGS: 2, OAT_MILK: 2}, recipes=recipes)
    _oat_milk_under_milk(client)
    client.get_objects.side_effect("products")[EGGS - 1]["parent_product_id"] = MILK

    preview = await workflow_meal_plan_shopping_preview_data(client, start_date="2026-12-28")

    assert to_buy(preview) == ({"Eggs": eggs} if eggs else {})


async def test_a_parent_its_own_stock_covers_gets_no_warning_about_a_childs_unit():
    client = fake_grocy(
        [planned_meal(1, "2026-12-22")], [recipe_row(7, MILK, 1)], stock={MILK: 5, OAT_MILK: 2}
    )
    _oat_milk_under_milk(client, qu_id_stock=PACK)

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert preview["warnings"] == []


async def test_a_child_that_only_needs_some_is_ordered_when_its_parent_takes_the_rest():
    rows = [recipe_row(7, MILK, 3), recipe_row(7, OAT_MILK, 1, only_check_single_unit_in_stock=1)]
    client = fake_grocy([planned_meal(1, "2026-12-22")], rows, stock={OAT_MILK: 3})
    _oat_milk_under_milk(client)

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert to_buy(preview) == {"Oat milk": 1}


async def test_meals_before_the_window_use_stock_and_then_list_lines_first():
    # this week's meal needs 3 eggs: 2 in stock, 1 on the list for it
    meals = [planned_meal(1, "2026-12-22"), planned_meal(2, "2026-12-28")]
    shopping = [{"id": 50, "product_id": EGGS, "amount": 1, "shopping_list_id": 1}]
    client = fake_grocy(meals, [recipe_row(7, EGGS, 3)], stock={EGGS: 2}, shopping=shopping)

    preview = await workflow_meal_plan_shopping_preview_data(client, start_date="2026-12-28")

    assert to_buy(preview) == {"Eggs": 3}
    assert preview["products"][0]["held_back"] == 3


async def test_unchecked_ingredients_are_left_out():
    rows = [recipe_row(7, FLOUR, 500), recipe_row(7, EGGS, 2)]
    client = fake_grocy(
        [planned_meal(1, "2026-12-22")], rows, unchecked=(rows[0]["recipe_pos_id"],)
    )

    assert to_buy(await workflow_meal_plan_shopping_preview_data(client)) == {"Eggs": 2}


async def test_any_amount_is_ordered_in_its_recipe_amount_when_nothing_is_left():
    # salt is kept in grams; the recipe asks for "1 pack, any amount will do"
    meals = [planned_meal(1, "2026-12-22"), planned_meal(2, "2026-12-23", recipe_id=8)]
    recipes = [
        {"id": 7, "name": "Brine", "base_servings": 1, "desired_servings": 1},
        {"id": 8, "name": "Soup", "base_servings": 1, "desired_servings": 1},
    ]
    rows = [
        recipe_row(7, SALT, 300, qu_id=GRAM),
        recipe_row(8, SALT, 1, qu_id=PACK, only_check_single_unit_in_stock=1),
    ]
    conversions = [{"product_id": SALT, "from_qu_id": PACK, "to_qu_id": GRAM, "factor": 500}]
    client = fake_grocy(meals, rows, stock={SALT: 300}, recipes=recipes, conversions=conversions)

    # the brine uses up the 300 g, so the soup's pack is ordered, converted to grams
    assert to_buy(await workflow_meal_plan_shopping_preview_data(client)) == {"Salt": 500}


async def test_a_recipe_without_servings_is_named_and_the_other_meals_are_ordered():
    recipes = [
        {"id": 7, "name": "Omelette", "base_servings": 1, "desired_servings": 1},
        {"id": 8, "name": "Pancakes", "base_servings": 0, "desired_servings": 1},
    ]
    rows = [recipe_row(7, EGGS, 3), recipe_row(8, EGGS, None), recipe_row(8, FLOUR, None)]
    rows.append(recipe_row(8, SALT, None))
    client = fake_grocy(
        [planned_meal(1, TODAY), planned_meal(2, TODAY, 8), planned_meal(3, TODAY, 8)],
        rows,
        unchecked=[800 + SALT],
        recipes=recipes,
    )

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert to_buy(preview) == {"Eggs": 3.0}
    assert [product["product_name"] for product in preview["products"]] == ["Eggs"]
    assert preview["not_counted"] == [
        {"recipe_id": 8, "recipe_name": "Pancakes", "products": ["Eggs", "Flour"]}
    ]
    assert len(preview["warnings"]) == 1

    client = fake_grocy([planned_meal(2, TODAY, 8)], rows, recipes=recipes)
    result = await meal_plan_add_to_shopping_list(client)
    assert "cover" not in result and "No meals planned" not in result
    assert "Flour" in result


async def test_a_meal_planned_at_one_serving_of_a_bigger_recipe_is_named():
    recipes = [{"id": 7, "name": "Lasagne", "base_servings": 4, "desired_servings": 1}]
    client = fake_grocy([planned_meal(5, "2026-12-22")], [recipe_row(7, EGGS, 1)], recipes=recipes)

    preview = await workflow_meal_plan_shopping_preview_data(client)

    assert preview["warnings"] == [
        (
            "'Lasagne' on 2026-12-22 (entry 5) is planned at 1 serving, the recipe at 4: "
            "check the servings."
        )
    ]


async def test_a_start_in_the_past_leaves_the_days_before_today_out():
    meals = [planned_meal(1, "2026-12-20"), planned_meal(2, "2026-12-22")]
    client = fake_grocy(meals, [recipe_row(7, EGGS, 2)])

    preview = await workflow_meal_plan_shopping_preview_data(client, start_date="2026-12-14")

    assert preview["start_date"] == TODAY
    assert to_buy(preview) == {"Eggs": 2}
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
    client = fake_grocy([planned_meal(1, "2026-12-22")], [recipe_row(7, EGGS, 3)])

    with pytest.raises(GrocyValidationError, match=message):
        await workflow_meal_plan_shopping_preview_data(client, **kwargs)


async def test_the_apply_writes_the_previewed_actions_exactly():
    shopping = [{"id": 51, "product_id": EGGS, "amount": 1, "shopping_list_id": 1}]
    client = fake_grocy([], [], shopping=shopping)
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

    result = await workflow_meal_plan_shopping_apply_data(client, actions)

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
    client = fake_grocy([], [], shopping=[line])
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
        await workflow_meal_plan_shopping_apply_data(client, [action])
    client.update_shopping_list_item.assert_not_called()


async def test_the_apply_refuses_to_add_a_product_that_got_an_open_line():
    shopping = [{"id": 60, "product_id": MILK, "amount": 1, "shopping_list_id": 1}]
    client = fake_grocy([], [], shopping=shopping)
    actions = [
        {"action": "add", "product_id": EGGS, "list_id": 1, "amount": 1},
        {"action": "add", "product_id": MILK, "list_id": 1, "amount": 2},
    ]

    with pytest.raises(GrocyValidationError) as error:
        await workflow_meal_plan_shopping_apply_data(client, actions)

    assert "Stopped at item 1" in str(error.value)
    assert "Already applied, do not send again: item 0" in str(error.value)
    client.add_shopping_list_item.assert_awaited_once_with(EGGS, 1, 1, qu_id=None)


async def test_the_one_step_tool_writes_what_the_preview_shows():
    client = fake_grocy([planned_meal(1, "2026-12-22")], [recipe_row(7, EGGS, 3)], stock={EGGS: 1})

    result = await meal_plan_add_to_shopping_list(client)

    assert result.splitlines() == [
        "Put on shopping list 1 for the meals from 2026-12-21 to the end of the plan:",
        "  Eggs: 2 pieces",
    ]
    client.add_shopping_list_item.assert_awaited_once_with(EGGS, 2.0, 1, qu_id=PACK)


async def test_a_one_step_write_that_stops_says_what_it_added_and_to_run_it_again():
    rows = [recipe_row(7, EGGS, 2), recipe_row(7, MILK, 1)]
    lines: list[dict] = []
    client = fake_grocy([planned_meal(1, "2026-12-22")], rows, shopping=lines)
    a_line_appears_while_writing(client, lines, MILK)

    with pytest.raises(GrocyValidationError) as refused:
        await meal_plan_add_to_shopping_list(client)

    message = str(refused.value)
    assert "while the amounts were being written" in message
    assert f"Already added: add 2 of product {EGGS} to list 1." in message
    assert message.endswith("Run it again: it counts what the lists hold now.")
    assert "preview" not in message and "send again" not in message
