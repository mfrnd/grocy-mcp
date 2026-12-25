"""Tests for putting on a shopping list what a preview of meals or a recipe found missing.

What is missing is tested through the previews, in `test_meal_plan.py` and `test_recipes.py`.
"""

import pytest

from grocy_mcp.core.shopping_needs import workflow_meal_plan_shopping_apply_data
from grocy_mcp.exceptions import GrocyValidationError
from tests.shopping_fakes import EGGS, MILK, PACK, fake_grocy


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
