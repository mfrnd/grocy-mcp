"""A small Grocy for the shopping tests of the meal plan and of recipes."""

from datetime import datetime
from unittest.mock import AsyncMock

TODAY = "2026-12-21"
EGGS, FLOUR, MILK, SALT, OAT_MILK = 1, 2, 3, 4, 5
NAMES = {EGGS: "Eggs", FLOUR: "Flour", MILK: "Milk", SALT: "Salt", OAT_MILK: "Oat milk"}
PIECE, GRAM, PACK = 1, 2, 3


def planned_meal(
    entry_id: int, day: str, recipe_id: int = 7, servings: float = 1, **fields
) -> dict:
    return {
        "id": entry_id,
        "day": day,
        "type": "recipe",
        "recipe_id": recipe_id,
        "recipe_servings": servings,
        "done": 0,
        **fields,
    }


def recipe_row(recipe_id: int, product_id: int, amount: float, **fields) -> dict:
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


def fake_grocy(meals, rows, stock=None, shopping=None, unchecked=(), recipes=None, conversions=()):
    """A client whose Grocy holds `meals`; recipe 7 is for 1 serving unless `recipes` says."""
    client = AsyncMock()
    client.get_local_time.return_value = datetime.fromisoformat(f"{TODAY} 18:00:00")
    lines = shopping if shopping is not None else []  # the same list: a test may add to it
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

    def get_stock():
        # as Grocy answers: a product's own amount, and a parent's with its active children's,
        # in its unit through a conversion that applies to the child; no row for an inactive one
        products = {int(p["id"]): p for p in objects["products"]}
        own = {
            pid: amount
            for pid, amount in (stock or {}).items()
            if str(products[pid].get("active", 1)) != "0"
        }
        parents = {int(p.get("parent_product_id") or 0) for p in products.values()} - {0}

        def in_unit_of(parent: int, child: int) -> float:
            units = (products[child]["qu_id_stock"], products[parent]["qu_id_stock"])
            factors = [
                c["factor"]
                for c in conversions
                if c["product_id"] == child and (c["from_qu_id"], c["to_qu_id"]) == units
            ]
            return own.get(child, 0) * (factors[0] if factors else 1)

        rows = []
        for pid in sorted(set(own) | (parents & set(products))):
            children = [
                c
                for c, p in products.items()
                if int(p.get("parent_product_id") or 0) == pid
                and not int(products[pid].get("parent_product_id") or 0)
            ]
            total = own.get(pid, 0) + sum(in_unit_of(pid, c) for c in children)
            if total or pid in own:
                rows.append(
                    {"product_id": pid, "amount": own.get(pid, 0), "amount_aggregated": total}
                )
        return rows

    client.get_stock.side_effect = get_stock
    return client


def to_buy(preview: dict) -> dict[str, float]:
    return {action["product_name"]: action["amount"] for action in preview["actions"]}


def a_line_appears_while_writing(client, lines: list[dict], product_id: int) -> None:
    """After the first line is added, somebody else puts `product_id` on list 1."""

    async def add(added_id, amount, list_id, qu_id=None):
        lines.append(
            {
                "id": 90 + added_id,
                "product_id": added_id,
                "amount": amount,
                "shopping_list_id": list_id,
                "done": 0,
            }
        )
        if added_id != product_id:
            lines.append(
                {"id": 99, "product_id": product_id, "amount": 1, "shopping_list_id": 1, "done": 0}
            )

    client.add_shopping_list_item.side_effect = add
