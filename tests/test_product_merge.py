"""Tests for merging a duplicate product into another."""

import asyncio

import httpx
import pytest
import respx
from typer.testing import CliRunner

from grocy_mcp.cli.app import app
from grocy_mcp.client import GrocyClient
from grocy_mcp.core.product_merge import product_merge, product_merge_preview
from grocy_mcp.core.resolve import best_match
from grocy_mcp.core.stock import _product_lock
from grocy_mcp.exceptions import GrocyResolveError, GrocyServerError, GrocyValidationError
from grocy_mcp.mcp.server import create_mcp_server

KEEP, REMOVE, CHILD = 3, 12, 20
PACK, GRAM, BOX = 1, 2, 3


def product(product_id: int, name: str, **fields) -> dict:
    units = {"qu_id_stock": GRAM, "qu_id_purchase": GRAM}
    return {"id": product_id, "name": name, "active": 1, **units, **fields}


def conversion(
    row_id: int, factor: float, product_id: int | None = None, start: int = PACK, to: int = GRAM
) -> list[dict]:
    """1 `start` = `factor` `to`, with the inverse, which Grocy keeps as a row of its own."""
    both_ways = [(start, to, factor), (to, start, 1 / factor)]
    return [
        {
            "id": row_id + i,
            "from_qu_id": one,
            "to_qu_id": other,
            "factor": size,
            "product_id": product_id,
        }
        for i, (one, other, size) in enumerate(both_ways)
    ]


def resolved(product_id: int, pack: float, box: float | None = None) -> list[dict]:
    """What Grocy works out for a product: the grams of a pack and of a box."""
    rows = [*conversion(-1, 1, product_id, GRAM)[:1], *conversion(-1, pack, product_id)]
    if box:
        rows += conversion(-1, box, product_id, BOX) + conversion(
            -1, box / pack, product_id, BOX, PACK
        )
    return rows


def barcode(row_id: int, product_id: int, unit: int | None, amount: float | None) -> dict:
    return {
        "id": row_id,
        "product_id": product_id,
        "barcode": f"40{row_id}",
        "qu_id": unit,
        "amount": amount,
    }


def meal(row_id: int, day: str, unit: int) -> dict:
    return {"id": row_id, "day": day, "product_id": REMOVE, "product_qu_id": unit}


class Grocy:
    """The records of a Grocy, served with its `query[]` conditions; a merge deletes a product."""

    def __init__(self, mock_api, **tables):
        self.tables = {
            "products": [product(KEEP, "Flour"), product(REMOVE, "Flour 500g")],
            "quantity_units": [
                {"id": PACK, "name": "Pack"},
                {"id": GRAM, "name": "Gram"},
                {"id": BOX, "name": "Box"},
            ],
            **tables,
        }
        self.reads: list[str] = []
        self.answer = httpx.Response(204)
        self.does_merge = True
        mock_api.get(path__startswith="/objects/").mock(side_effect=self._read)
        self.merge = mock_api.post(path__startswith="/stock/products/").mock(
            side_effect=self._merge
        )

    def _read(self, request):
        entity, _, obj_id = request.url.path.removeprefix("/api/objects/").partition("/")
        self.reads.append(entity)
        rows = self.tables.get(entity, [])
        if obj_id:
            found = [row for row in rows if str(row["id"]) == obj_id]
            return httpx.Response(200, json=found[0]) if found else httpx.Response(404)
        for condition in request.url.params.get_list("query[]"):
            field, _, value = condition.partition("=")
            rows = [row for row in rows if str(row.get(field)) == value]
        return httpx.Response(200, json=rows)

    def _merge(self, request):
        if self.does_merge:
            gone = request.url.path.rpartition("/")[2]
            self.tables["products"] = [
                row for row in self.tables["products"] if str(row["id"]) != gone
            ]
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    @property
    def merged(self) -> list[str]:
        return [call.request.url.path.removeprefix("/api") for call in self.merge.calls]


@pytest.fixture
def mock_api(base_url):
    """As the shared one, but a refused merge leaves its route uncalled."""
    with respx.mock(base_url=f"{base_url}/api", assert_all_called=False) as respx_mock:
        yield respx_mock


@pytest.fixture
async def client(base_url, api_key):
    async with GrocyClient(base_url, api_key) as grocy_client:
        yield grocy_client


async def test_the_second_product_is_merged_into_the_first(client, mock_api):
    grocy = Grocy(
        mock_api,
        stock=[
            {"id": 1, "product_id": KEEP, "amount": 100},
            {"id": 2, "product_id": REMOVE, "amount": 500},
            {"id": 3, "product_id": REMOVE, "amount": 250.5},
        ],
    )

    preview = await product_merge_preview(client, "flour", "Flour 500g")
    assert grocy.merged == []
    reply = await product_merge(client, "flour", "Flour 500g")

    assert grocy.merged == ["/stock/products/3/merge/12"]
    for text in (preview, reply):
        assert "Stock: 750.5 Gram, which makes 850.5 Gram in all" in text


def test_the_commands_take_the_product_to_keep_first(mock_api, base_url, api_key):
    grocy = Grocy(mock_api)
    options = ["--url", base_url, "--api-key", api_key, "product"]

    preview = CliRunner().invoke(app, [*options, "merge-preview", "3", "12"])
    CliRunner().invoke(app, [*options, "merge", "3", "12"])

    assert "Merging [12] Flour 500g into [3] Flour" in preview.stdout
    assert grocy.merged == ["/stock/products/3/merge/12"]


async def test_the_tools_do_not_swap_the_products(mock_api, base_url, api_key, monkeypatch):
    monkeypatch.setenv("GROCY_URL", base_url)
    monkeypatch.setenv("GROCY_API_KEY", api_key)
    grocy = Grocy(mock_api)
    server = create_mcp_server()
    products = {"product_to_keep": 3, "product_to_remove": 12}

    preview = await server.call_tool("product_merge_preview", products)
    await server.call_tool("product_merge", products)

    assert "Merging [12] Flour 500g into [3] Flour" in str(preview.content)
    assert grocy.merged == ["/stock/products/3/merge/12"]


# Each would leave something wrong behind; with the record the refusal has to name
REFUSED = {
    "stock unit": (
        {"products": [product(KEEP, "Flour", qu_id_stock=PACK), product(REMOVE, "Flour 500g")]},
        "qu_id_stock to 1 ",
    ),
    "inactive": (
        {"products": [product(KEEP, "Flour"), product(REMOVE, "Flour 500g", active=0)]},
        "[12] Flour 500g is inactive",
    ),
    "inactive product to keep": (
        {"products": [product(KEEP, "Flour", active=0), product(REMOVE, "Flour 500g")]},
        "[3] Flour is inactive",
    ),
    "parent": (
        {
            "products": [
                product(KEEP, "Flour"),
                product(REMOVE, "Flour 500g"),
                product(CHILD, "Rye flour", parent_product_id=REMOVE),
            ]
        },
        "[20] Rye flour. Set their parent_product_id to 3 ",
    ),
    "parent of the kept product": (
        {
            "products": [
                product(KEEP, "Flour", parent_product_id=REMOVE),
                product(REMOVE, "Flour 500g"),
            ]
        },
        "parent_product_id to null for [3] Flour ",
    ),
    "parent, into a child product": (
        {
            "products": [
                product(KEEP, "Flour", parent_product_id=30),
                product(REMOVE, "Flour 500g"),
                product(CHILD, "Rye flour", parent_product_id=REMOVE),
            ]
        },
        "to another product or null",
    ),
    "stock for a product without its own": (
        {
            "products": [product(KEEP, "Flour", no_own_stock=1), product(REMOVE, "Flour 500g")],
            "stock": [{"id": 1, "product_id": REMOVE, "amount": 1}],
        },
        "no_own_stock",
    ),
    "produced, for a product without stock of its own": (
        {
            "products": [product(KEEP, "Flour", no_own_stock=1), product(REMOVE, "Flour 500g")],
            "recipes": [{"id": 1, "name": "Milling", "product_id": REMOVE}],
        },
        "no_own_stock",
    ),
    "chore": (
        {
            "chores": [
                {
                    "id": 8,
                    "name": "Feed the starter",
                    "product_id": REMOVE,
                    "consume_product_on_execution": 1,
                }
            ]
        },
        "[8] Feed the starter",
    ),
    "same conversion on both": (
        {
            "quantity_unit_conversions": [
                *conversion(40, 500, KEEP),
                *conversion(42, 500, REMOVE),
            ]
        },
        "quantity_unit_conversions 42",
    ),
    "conversion that would replace a general one": (
        {
            "quantity_unit_conversions": [*conversion(40, 1000), *conversion(42, 500, REMOVE)],
            "quantity_unit_conversions_resolved": [*resolved(KEEP, 1000), *resolved(REMOVE, 500)],
        },
        "quantity_unit_conversions 42",
    ),
    "chain of conversions that would replace a general one": (
        {
            "quantity_unit_conversions": [
                *conversion(40, 500),
                *conversion(42, 12, REMOVE, BOX, PACK),
                *conversion(44, 3000, REMOVE, BOX, GRAM),
            ],
            "quantity_unit_conversions_resolved": [
                *resolved(KEEP, 500),
                *resolved(REMOVE, 250, 3000),
            ],
        },
        "give [3] Flour 1 Box = 3000 Gram, with entity_create ",
    ),
    "conversions of both between other units": (
        {
            "quantity_unit_conversions": [
                *conversion(40, 500, KEEP),
                *conversion(42, 3000, REMOVE, BOX, GRAM),
            ],
            "quantity_unit_conversions_resolved": [
                *resolved(KEEP, 500),
                *resolved(REMOVE, 500, 3000),
            ],
        },
        "quantity_unit_conversions 42",
    ),
    "barcode in a unit of another size": (
        {
            "product_barcodes": [barcode(6, REMOVE, PACK, 2)],
            "quantity_unit_conversions_resolved": [*resolved(KEEP, 500), *resolved(REMOVE, 1000)],
        },
        "product_barcodes 6 ",
    ),
    "barcode in a unit that a general conversion explains otherwise": (
        {
            "product_barcodes": [barcode(6, REMOVE, BOX, 1)],
            "quantity_unit_conversions": [
                *conversion(38, 1000),
                *conversion(40, 500, KEEP),
                *conversion(42, 12, REMOVE, BOX, PACK),
            ],
            "quantity_unit_conversions_resolved": [
                *resolved(KEEP, 500),
                *resolved(REMOVE, 1000, 12000),
            ],
        },
        "product_barcodes 6 ",
    ),
    "barcode without a unit": (
        {
            "product_barcodes": [barcode(6, REMOVE, None, 500)],
            "quantity_unit_conversions_resolved": [*resolved(KEEP, 500), *resolved(REMOVE, 500)],
        },
        "product_barcodes 6 ",
    ),
    "barcode in a unit that nothing explains": (
        {"product_barcodes": [barcode(6, REMOVE, PACK, 2)]},
        "product_barcodes 6 ",
    ),
}


@pytest.mark.parametrize(("tables", "named"), REFUSED.values(), ids=REFUSED)
async def test_what_a_merge_would_break_is_refused_by_the_preview_and_the_merge(
    client, mock_api, tables, named
):
    grocy = Grocy(mock_api, **tables)

    for act in (product_merge_preview, product_merge):
        with pytest.raises(GrocyValidationError) as refusal:
            await act(client, "3", "12")
        assert named in str(refusal.value)
        # The size of a barcode is unknown once a conversion is deleted, so it comes alone
        assert "barcode" not in named or "quantity_unit_conversions" not in str(refusal.value)
    assert grocy.merged == []


async def test_the_changes_a_refusal_asks_for_lead_to_a_merge_without_losing_a_size(
    client, mock_api
):
    grocy = Grocy(
        mock_api,
        product_barcodes=[barcode(6, REMOVE, PACK, 2)],
        meal_plan=[meal(70, "2027-09-06", PACK), meal(71, "2027-09-07", GRAM)],
        quantity_unit_conversions=[*conversion(40, 500, KEEP), *conversion(42, 500, REMOVE)],
        quantity_unit_conversions_resolved=[*resolved(KEEP, 500), *resolved(REMOVE, 500)],
    )

    async def refusal() -> str:
        with pytest.raises(GrocyValidationError) as refused:
            await product_merge(client, "3", "12")
        return str(refused.value)

    # The unit is of the same size in both, but only until the conversion is deleted
    message = await refusal()
    assert "1000 Gram" in message
    assert "quantity_unit_conversions" not in message
    grocy.tables["product_barcodes"] = [barcode(6, REMOVE, GRAM, 1000)]

    # Without its conversion, Grocy would not let the unit of the meal plan entry be changed
    before, delete, after = (await refusal()).partition("entity_delete")
    assert "meal_plan 70 (" in before and " 71 (" not in before
    assert delete and after.endswith(" 42.")
    grocy.tables["meal_plan"] = [meal(70, "2027-09-06", GRAM)]
    grocy.tables["quantity_unit_conversions"] = conversion(40, 500, KEEP)
    grocy.tables["quantity_unit_conversions_resolved"] = [
        *resolved(KEEP, 500),
        *resolved(REMOVE, 500)[:1],
    ]

    await product_merge(client, "3", "12")
    assert grocy.merged == ["/stock/products/3/merge/12"]


async def test_a_chore_keeps_the_duplicate_until_its_stock_unit_is_changed(client, mock_api):
    """Grocy converts the amount only of a chore that still names the product."""
    Grocy(
        mock_api,
        products=[product(KEEP, "Flour", qu_id_stock=PACK), product(REMOVE, "Flour 500g")],
        **REFUSED["chore"][0],
    )
    with pytest.raises(GrocyValidationError) as refusal:
        await product_merge_preview(client, "3", "12")
    assert "qu_id_stock to 1 " in str(refusal.value)
    assert "Feed the starter" not in str(refusal.value)


async def test_a_change_of_the_stock_unit_is_asked_for_with_what_it_gets_wrong(client, mock_api):
    Grocy(
        mock_api,
        products=[product(KEEP, "Flour", qu_id_stock=PACK), product(REMOVE, "Flour 500g")],
        recipes=[
            {"id": 5, "name": "Bread"},
            {"id": 6, "name": "Pie"},
            {"id": 7, "name": "Milling", "product_id": REMOVE},
        ],
        recipes_pos=[
            {"id": 18, "recipe_id": 6, "product_id": REMOVE, "amount": 300},
            {
                "id": 19,
                "recipe_id": 5,
                "product_id": REMOVE,
                "amount": 3,
                "only_check_single_unit_in_stock": 1,
            },
        ],
    )

    with pytest.raises(GrocyValidationError) as refusal:
        await product_merge_preview(client, "3", "12")

    message = str(refusal.value)
    assert "19 (3 in [5] Bread)" in message
    assert "[7] Milling" in message
    assert "[6] Pie" not in message


ALLOWED = {
    "child into its parent": {
        "products": [product(KEEP, "Flour"), product(REMOVE, "Rye", parent_product_id=KEEP)]
    },
    "into a parent": {
        "products": [
            product(KEEP, "Flour"),
            product(REMOVE, "Flour 500g"),
            product(CHILD, "Rye flour", parent_product_id=KEEP),
        ]
    },
    "no stock, for a product without its own": {
        "products": [product(KEEP, "Flour", no_own_stock=1), product(REMOVE, "Flour 500g")]
    },
    "chore that does not consume": {
        "chores": [{"id": 8, "product_id": REMOVE, "consume_product_on_execution": 0}]
    },
    "own conversion like the general one": {
        "quantity_unit_conversions": [*conversion(40, 3), *conversion(42, 3.0000001, REMOVE)],
        "quantity_unit_conversions_resolved": [*resolved(KEEP, 3), *resolved(REMOVE, 3.0000001)],
    },
    "own conversions of the duplicate alone, and barcodes in their units": {
        "quantity_unit_conversions": [
            *conversion(42, 500, REMOVE),
            *conversion(44, 12, REMOVE, BOX, PACK),
        ],
        "product_barcodes": [barcode(6, REMOVE, BOX, 1), barcode(7, REMOVE, PACK, 2)],
        "quantity_unit_conversions_resolved": [
            *resolved(KEEP, 500)[:1],
            *resolved(REMOVE, 500, 6000),
        ],
    },
    "barcode without an amount, one in the stock unit, and one in a unit of the same size": {
        "product_barcodes": [
            barcode(6, REMOVE, PACK, None),
            barcode(7, REMOVE, GRAM, 500),
            barcode(8, REMOVE, BOX, 1),
        ],
        "quantity_unit_conversions_resolved": [
            *resolved(KEEP, 500, 6000),
            *resolved(REMOVE, 1000, 6000),
        ],
    },
}


@pytest.mark.parametrize("tables", ALLOWED.values(), ids=ALLOWED)
async def test_what_grocy_merges_well_is_not_refused(client, mock_api, tables):
    grocy = Grocy(mock_api, **tables)

    await product_merge_preview(client, "3", "12")
    await product_merge(client, "3", "12")

    assert grocy.merged == ["/stock/products/3/merge/12"]


async def test_the_preview_names_what_is_lost_and_what_doubles(client, mock_api):
    Grocy(
        mock_api,
        products=[
            product(
                KEEP,
                "Flour",
                location_id=1,
                min_stock_amount=0,
                product_group_id=None,
                calories=5,
                userfields={"shop": None, "note": "same"},
            ),
            product(
                REMOVE,
                "Flour 500g",
                location_id=2,
                min_stock_amount=2.5,
                product_group_id=0,
                calories=5,
                userfields={"shop": "19753", "note": "same"},
            ),
        ],
        locations=[{"id": 1, "name": "Pantry"}, {"id": 2, "name": "Fridge"}],
        # -4 is a recipe Grocy keeps for a day of the meal plan
        recipes=[{"id": 5, "name": "Bread"}, {"id": -4, "name": "", "type": "mealplan-day"}],
        recipes_pos=[
            {"id": 1, "recipe_id": 5, "product_id": KEEP},
            {"id": 2, "recipe_id": 5, "product_id": REMOVE},
            {"id": 3, "recipe_id": -4, "product_id": REMOVE},
        ],
    )

    preview = await product_merge_preview(client, "3", "12")

    lost = preview.partition("It would delete")[2]
    assert "location_id: [2] Fridge ([1] Pantry)" in lost
    assert "min_stock_amount: 2.5 (0)" in lost
    assert "userfields.shop: 19753 (none)" in lost
    assert not any(field in lost for field in ("product_group_id", "calories", "note"))
    assert "Ingredient of recipes: [5] Bread\n" in preview
    assert "Both products are ingredients of [5] Bread" in preview


async def test_a_merge_without_an_answer_is_done_when_the_product_is_gone(client, mock_api):
    grocy = Grocy(mock_api)
    grocy.answer = httpx.ReadTimeout("slow")

    reply = await product_merge(client, "3", "12")

    assert "product 12 is gone" in reply
    assert len(grocy.merged) == 1


async def test_a_merge_without_an_answer_fails_when_the_product_is_still_there(client, mock_api):
    grocy = Grocy(mock_api)
    grocy.answer, grocy.does_merge = httpx.Response(504), False

    with pytest.raises(GrocyServerError, match="Flour 500g still exists"):
        await product_merge(client, "3", "12")

    assert len(grocy.merged) == 1


async def test_a_merge_that_cannot_be_checked_is_not_called_failed(client, mock_api):
    grocy = Grocy(mock_api)

    def die(request):
        grocy.tables = {}
        mock_api.get(path__startswith="/objects/").mock(return_value=httpx.Response(500))
        return httpx.Response(500)

    grocy.merge.mock(side_effect=die)

    with pytest.raises(GrocyServerError, match="could not be checked"):
        await product_merge(client, "3", "12")


async def test_a_refusal_by_grocy_is_final(client, mock_api):
    grocy = Grocy(mock_api, meal_plan=[meal(70, "2027-09-06", GRAM), meal(71, "2027-09-07", PACK)])
    grocy.does_merge = False
    grocy.answer = httpx.Response(400, json={"error_message": "Provided qu_id"})

    with pytest.raises(
        GrocyValidationError, match="nothing was changed: .*Provided qu_id"
    ) as error:
        await product_merge(client, "3", "12")
    # Two entries of a week in the unit of an own conversion are a cause that Grocy does not name
    assert "meal_plan 71 (" in str(error.value)


@pytest.mark.parametrize("other", ["3", "FLOUR"])
async def test_a_product_is_not_merged_into_itself(client, mock_api, other):
    grocy = Grocy(mock_api)

    for act in (product_merge_preview, product_merge):
        with pytest.raises(GrocyValidationError, match="same product"):
            await act(client, "Flour", other)
    assert grocy.merged == []


@pytest.mark.parametrize("products", [("Flour", "Rye flour"), ("Rye flour", "Flour")])
async def test_a_merge_takes_no_best_match_for_a_product_already_merged(client, mock_api, products):
    """A repeat after a lost answer names a product that is gone; the next best one stays."""
    grocy = Grocy(mock_api)
    grocy.tables["products"].append(product(CHILD, "Rye flour organic"))

    with best_match(lambda pick: None), pytest.raises(GrocyResolveError):
        await product_merge(client, *products)

    assert grocy.merged == []


@pytest.mark.parametrize("busy", [KEEP, REMOVE])
async def test_a_merge_checks_only_when_neither_product_is_being_booked(client, mock_api, busy):
    grocy = Grocy(mock_api)
    async with _product_lock(busy):
        merge = asyncio.create_task(product_merge(client, "3", "12"))
        await asyncio.sleep(0.05)
        assert grocy.reads == []
        grocy.tables["chores"] = [
            {"id": 8, "product_id": REMOVE, "consume_product_on_execution": 1}
        ]

    with pytest.raises(GrocyValidationError, match=r"\[8\]"):
        await merge


async def test_two_opposite_merges_do_not_wait_for_each_other(client, mock_api):
    grocy = Grocy(mock_api)

    async with _product_lock(KEEP):  # both start while the first product is being booked
        merges = asyncio.gather(
            product_merge(client, "3", "12"),
            product_merge(client, "12", "3"),
            return_exceptions=True,
        )
        await asyncio.sleep(0.05)
    results = await asyncio.wait_for(merges, timeout=5)

    assert len(grocy.merged) == 1
    assert sum(isinstance(result, Exception) for result in results) == 1
