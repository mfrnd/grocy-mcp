"""Tests for the CLI application."""

import json
from datetime import datetime
from importlib import metadata
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from typer.testing import CliRunner

from grocy_mcp.cli.app import app
from grocy_mcp.client import GrocyClient

runner = CliRunner()


def test_shopping_list_add_with_all_options():
    with patch("grocy_mcp.cli.app.shopping_list_add", new_callable=AsyncMock) as mock_add:
        mock_add.return_value = "ok"
        with patch("grocy_mcp.cli.app._client") as mock_client_factory:
            mock_client = MagicMock()
            mock_client_factory.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(
                app,
                [
                    "shopping-list",
                    "add",
                    "Butter",
                    "--amount",
                    "3",
                    "--list-id",
                    "2",
                    "--note",
                    "salted",
                ],
            )

    assert result.exit_code == 0
    mock_add.assert_awaited_once_with(mock_client, "Butter", 3.0, 2, "salted", False)


def test_chore_create_with_a_schedule():
    with patch("grocy_mcp.cli.app.chore_create", new_callable=AsyncMock) as mock_create:
        mock_create.return_value = "ok"
        with patch("grocy_mcp.cli.app._client") as mock_client_factory:
            mock_client = MagicMock()
            mock_client_factory.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(
                app,
                ["chore", "create", "Bins", "--period-type", "weekly", "--period-interval", "2"]
                + ["--weekday", "monday", "--weekday", "thursday"],
            )

    assert result.exit_code == 0
    mock_create.assert_awaited_once_with(
        mock_client, "Bins", "weekly", 2, ["monday", "thursday"], None, None, ""
    )


def test_recipe_create_with_description_and_ingredients():
    with patch("grocy_mcp.cli.app.recipe_create", new_callable=AsyncMock) as mock_create:
        mock_create.return_value = "ok"
        with patch("grocy_mcp.cli.app._client") as mock_client_factory:
            mock_client = MagicMock()
            mock_client_factory.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(
                app,
                [
                    "recipe",
                    "create",
                    "Pasta",
                    "--description",
                    "Italian pasta",
                    "--ingredients",
                    '[{"product_id": 1, "amount": 2}]',
                ],
            )

    assert result.exit_code == 0
    mock_create.assert_awaited_once_with(
        mock_client, "Pasta", "Italian pasta", [{"product_id": 1, "amount": 2}], "markdown"
    )


def test_entity_create_parses_its_json_argument():
    with patch("grocy_mcp.cli.app.entity_create", new_callable=AsyncMock) as mock_create:
        mock_create.return_value = "ok"
        with patch("grocy_mcp.cli.app._client") as mock_client_factory:
            mock_client = MagicMock()
            mock_client_factory.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(
                app,
                ["entity", "create", "products", '{"name": "Oat Milk"}'],
            )

    assert result.exit_code == 0
    mock_create.assert_awaited_once_with(mock_client, "products", {"name": "Oat Milk"})


def test_shopping_list_view_with_list_id():
    with patch("grocy_mcp.cli.app.shopping_list_view", new_callable=AsyncMock) as mock_view:
        mock_view.return_value = "ok"
        with patch("grocy_mcp.cli.app._client") as mock_client_factory:
            mock_client = MagicMock()
            mock_client_factory.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(app, ["shopping-list", "view", "--list-id", "3"])

    assert result.exit_code == 0
    mock_view.assert_awaited_once_with(mock_client, 3)


# ---------------------------------------------------------------- --json flag


def test_stock_search_json_output():
    """--json stock search should return matching product objects."""
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        mock_client.get_objects = AsyncMock(
            side_effect=[
                [{"id": 1, "name": "Milk"}, {"id": 2, "name": "Bread"}],
                [{"id": 10, "product_id": 1, "barcode": "123milk"}],
            ]
        )
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        result = runner.invoke(app, ["--json", "stock", "search", "milk"])

    assert result.exit_code == 0

    data = json.loads(result.output)
    assert data == [{"id": 1, "name": "Milk"}]


def test_json_wraps_the_text_of_a_command_without_data():
    text = "Added 2 Pack of 'Käse'.\nNow in stock: 3"
    with (
        patch("grocy_mcp.cli.app.stock_add", new_callable=AsyncMock, return_value=text),
        patch("grocy_mcp.cli.app._client"),
    ):
        result = runner.invoke(app, ["--json", "stock", "add", "Käse", "2"])
    assert (result.exit_code, json.loads(result.stdout)) == (0, {"result": text})


def test_recipe_details_json_output():
    """--json recipe details should return recipe data with ingredients."""
    with patch("grocy_mcp.cli.app.resolve_recipe", new_callable=AsyncMock) as mock_resolve:
        mock_resolve.return_value = 5
        with patch("grocy_mcp.cli.app._client") as mock_client_factory:
            mock_client = MagicMock()
            mock_client.get_recipe = AsyncMock(return_value={"id": 5, "name": "Pancakes"})
            mock_client.get_objects = AsyncMock(
                return_value=[{"id": 1, "recipe_id": 5, "product_id": 2, "amount": 3}]
            )
            mock_client_factory.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(app, ["--json", "recipe", "details", "Pancakes"])

    assert result.exit_code == 0

    data = json.loads(result.output)
    assert data["id"] == 5
    assert data["ingredients"] == [{"id": 1, "recipe_id": 5, "product_id": 2, "amount": 3}]
    mock_client.get_objects.assert_awaited_once_with("recipes_pos", "recipe_id=5")


def test_chore_overdue_json_output():
    """--json chores overdue should return only overdue entries."""
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        mock_client.get_chores = AsyncMock(
            return_value=[
                {
                    "chore_id": 1,
                    "next_estimated_execution_time": "2000-01-01 00:00:00",
                    "chore_name": "Vacuum",
                },
                {
                    "chore_id": 2,
                    "next_estimated_execution_time": "2999-01-01 00:00:00",
                    "chore_name": "Dust",
                },
            ]
        )
        mock_client.get_local_time = AsyncMock(return_value=datetime(2026, 12, 19, 18, 30))
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        result = runner.invoke(app, ["--json", "chore", "overdue"])

    assert result.exit_code == 0

    data = json.loads(result.output)
    assert len(data) == 1
    assert data[0]["chore_id"] == 1


def test_stock_journal_json_output():
    """--json stock journal should return newest-first entries."""
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        mock_client.get_objects = AsyncMock(
            return_value=[
                {"id": 1, "product_id": 1, "row_created_timestamp": "2026-04-01 10:00:00"},
                {"id": 2, "product_id": 1, "row_created_timestamp": "2026-04-01 12:00:00"},
            ]
        )
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        result = runner.invoke(app, ["--json", "stock", "journal"])

    assert result.exit_code == 0

    data = json.loads(result.output)
    assert [entry["id"] for entry in data] == [2, 1]


def test_stock_journal_json_orders_same_second_bookings_newest_first():
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        # Grocy returns them oldest first
        mock_client.get_objects = AsyncMock(
            return_value=[
                {"id": i, "product_id": 1, "row_created_timestamp": "2026-04-01 10:00:00"}
                for i in range(1, 61)
            ]
        )
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        result = runner.invoke(app, ["--json", "stock", "journal"])

    # the cut at 50 drops the oldest
    assert [entry["id"] for entry in json.loads(result.output)] == list(range(60, 10, -1))


def test_stock_journal_json_names_the_location_and_store(base_url, api_key, mock_api):
    mock_api.get("/objects/stock_log").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": 1, "location_id": 2, "shopping_location_id": 4},
                {"id": 2, "location_id": 7, "shopping_location_id": None},
            ],
        )
    )
    mock_api.get("/objects/locations").mock(
        return_value=httpx.Response(200, json=[{"id": 2, "name": "Fridge"}])
    )
    mock_api.get("/objects/shopping_locations").mock(
        return_value=httpx.Response(200, json=[{"id": 4, "name": "Farmers Market"}])
    )
    with patch("grocy_mcp.cli.app._client", lambda: GrocyClient(base_url, api_key)):
        result = runner.invoke(app, ["--json", "stock", "journal"])

    names = {
        e["id"]: (e["location_name"], e["shopping_location_name"])
        for e in json.loads(result.output)
    }
    # a location deleted since the booking has no name
    assert names == {1: ("Fridge", "Farmers Market"), 2: (None, None)}


# --------------------------------------------------------- JSON validation errors


def test_shopping_list_update_invalid_json():
    """Malformed JSON should produce a clear error and exit code 2."""
    result = runner.invoke(app, ["shopping-list", "update", "1", "not-json"])
    assert result.exit_code == 2
    assert "invalid JSON" in result.output


def test_entity_create_invalid_json():
    """Malformed --data JSON should produce a clear error."""
    result = runner.invoke(app, ["entity", "create", "products", "{bad"])
    assert result.exit_code == 2
    assert "invalid JSON" in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["entity", "create", "locations", "[]"],
        ["entity", "update", "locations", "1", "null"],
        ["recipe", "create", "Test", "--ingredients", '["Flour"]'],
        ["recipe", "create-by-name", "Test", "--ingredients", '{"product": "Flour"}'],
    ],
)
def test_json_of_the_wrong_kind_is_refused_before_a_request(args):
    client = MagicMock()
    with patch("grocy_mcp.cli.app._client", client):
        result = runner.invoke(app, args)

    assert result.exit_code == 2
    assert "must be a JSON" in result.output
    client.assert_not_called()


def test_recipe_create_invalid_ingredients_json():
    """Malformed --ingredients JSON should produce a clear error."""
    result = runner.invoke(app, ["recipe", "create", "Test", "--ingredients", "[broken"])
    assert result.exit_code == 2
    assert "invalid JSON" in result.output


# ------------------------------------------------ CLI end-to-end output tests


def test_cli_stock_overview_produces_formatted_output():
    """CLI stock overview should produce the actual formatted output, not just 'ok'."""
    with patch("grocy_mcp.cli.app.stock_overview", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = "Current stock:\n  [1] Milk — 3"
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_cf.return_value.__aenter__.return_value = MagicMock()
            result = runner.invoke(app, ["stock", "overview"])

    assert result.exit_code == 0
    assert "Current stock:" in result.output
    assert "[1] Milk" in result.output


def test_cli_error_handling():
    """GrocyError should print to stderr and exit 1."""
    from grocy_mcp.exceptions import GrocyAuthError

    with patch("grocy_mcp.cli.app.stock_overview", new_callable=AsyncMock) as mock_fn:
        mock_fn.side_effect = GrocyAuthError("Grocy refused the API key (401): bad key")
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_cf.return_value.__aenter__.return_value = MagicMock()
            result = runner.invoke(app, ["stock", "overview"])

    assert result.exit_code == 1
    assert "Error:" in result.output or "refused the API key" in result.output


def test_cli_error_json_mode():
    """In --json mode, errors should be JSON formatted."""
    from grocy_mcp.exceptions import GrocyNotFoundError

    with patch("grocy_mcp.cli.app._client") as mock_cf:
        mock_client = MagicMock()
        mock_client.get_stock = AsyncMock(side_effect=GrocyNotFoundError("not found"))
        mock_cf.return_value.__aenter__.return_value = mock_client
        result = runner.invoke(app, ["--json", "stock", "overview"])

    assert result.exit_code == 1

    data = json.loads(result.output)
    assert "error" in data


def _shown_error(args: list[str], exit_code: int = 1) -> str:
    """The error of a failing command: one line on stderr, and with `--json` an object on stdout."""
    text, as_json = runner.invoke(app, args), runner.invoke(app, ["--json", *args])
    assert (text.exit_code, as_json.exit_code) == (exit_code, exit_code)
    assert (text.stdout, as_json.stderr) == ("", "")
    message = json.loads(as_json.stdout)["error"]
    assert text.stderr == f"Error: {message}\n"
    return message


@pytest.fixture
def no_config(monkeypatch, tmp_path):
    """No Grocy is configured; returns the folder the config file would be in."""
    monkeypatch.setattr("grocy_mcp.config.user_config_dir", lambda name: str(tmp_path))
    for name in ("GROCY_URL", "GROCY_API_KEY", "GROCY_API_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.mark.parametrize(
    ("config", "said"),
    [
        (None, "Grocy URL not configured"),
        (b'[grocy]\nurl = "http://grocy.test"', "API key not configured"),
        (b"[grocy\n", "is not valid TOML"),
        (b'[grocy]\nurl = "http://a:b"', "URL is not valid"),
    ],
)
def test_an_unusable_configuration_is_one_error(no_config, config, said):
    if config is not None:
        (no_config / "config.toml").write_bytes(config)
    assert said in _shown_error(["stock", "overview"])


def test_a_local_file_that_cannot_be_read_or_written_is_one_error(
    monkeypatch, tmp_path, base_url, api_key, mock_api
):
    monkeypatch.setattr("grocy_mcp.cli.app._client", lambda: GrocyClient(base_url, api_key))
    missing = str(tmp_path / "none" / "a.png")
    upload = ["file", "upload", "productpictures", "a.png", missing]
    assert f"Cannot read '{missing}'" in _shown_error(upload)
    mock_api.get(url__regex="/files/productpictures/").respond(200, content=b"png")
    download = ["file", "download", "productpictures", "a.png", "--output", missing]
    assert f"Cannot write '{missing}'" in _shown_error(download)


def test_an_argument_that_is_not_json_is_one_error_with_exit_code_2():
    assert "invalid JSON for data" in _shown_error(["entity", "create", "products", "{bad"], 2)


def test_cli_task_list_command():
    """Tasks list should work through the CLI."""
    with patch("grocy_mcp.cli.app.task_list", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = "Tasks:\n  [1] Buy milk"
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_cf.return_value.__aenter__.return_value = MagicMock()
            result = runner.invoke(app, ["task", "list"])

    assert result.exit_code == 0
    assert "Buy milk" in result.output


def test_cli_location_list_command():
    """Locations list should work through the CLI."""
    with patch("grocy_mcp.cli.app.location_list", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = "Locations:\n  [1] Fridge"
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_cf.return_value.__aenter__.return_value = MagicMock()
            result = runner.invoke(app, ["location", "list"])

    assert result.exit_code == 0
    assert "Fridge" in result.output


def test_cli_meal_plan_list_command():
    """Meal plan list should work through the CLI."""
    with patch("grocy_mcp.cli.app.meal_plan_list", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = "Meal plan:\n  [1] 2026-04-05 — Pancakes"
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_cf.return_value.__aenter__.return_value = MagicMock()
            result = runner.invoke(app, ["meal-plan", "list"])

    assert result.exit_code == 0
    assert "Pancakes" in result.output


def test_cli_recipe_preview_command():
    """Recipe preview should work through the CLI."""
    with patch("grocy_mcp.cli.app.recipe_consume_preview", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = (
            "Preview — consuming recipe 'Pancakes' would deduct:\n  Flour: 2 — OK"
        )
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_cf.return_value.__aenter__.return_value = MagicMock()
            result = runner.invoke(app, ["recipe", "consume-preview", "Pancakes"])

    assert result.exit_code == 0
    assert "Preview" in result.output
    assert "Flour" in result.output


def test_workflow_match_products_preview_json_output():
    """Workflow preview should return structured JSON in --json mode."""
    with patch(
        "grocy_mcp.cli.app.workflow_match_products_preview_data", new_callable=AsyncMock
    ) as mock_fn:
        mock_fn.return_value = [
            {
                "input_index": 0,
                "label": "whole milk",
                "status": "matched",
                "matched_product_id": 12,
                "matched_product_name": "Whole Milk",
                "candidates": [{"product_id": 12, "name": "Whole Milk"}],
                "suggested_amount": 2,
                "unit_text": "cartons",
            }
        ]
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_client = MagicMock()
            mock_cf.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(
                app,
                [
                    "--json",
                    "workflow",
                    "match-products-preview",
                    '[{"label":"whole milk","quantity":2}]',
                ],
            )

    assert result.exit_code == 0

    data = json.loads(result.output)
    assert data[0]["status"] == "matched"
    mock_fn.assert_awaited_once_with(mock_client, [{"label": "whole milk", "quantity": 2}])


def test_workflow_match_products_preview_text_output():
    """Workflow preview should render human-readable text by default."""
    with patch(
        "grocy_mcp.cli.app.workflow_match_products_preview", new_callable=AsyncMock
    ) as mock_fn:
        mock_fn.return_value = "Workflow product match preview:\n  [0] whole milk: matched"
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_cf.return_value.__aenter__.return_value = MagicMock()
            result = runner.invoke(
                app,
                ["workflow", "match-products-preview", '[{"label":"whole milk","quantity":2}]'],
            )

    assert result.exit_code == 0
    assert "Workflow product match preview" in result.output


def test_workflow_match_products_preview_invalid_json():
    """Workflow preview should reject malformed JSON input."""
    result = runner.invoke(app, ["workflow", "match-products-preview", "not-json"])
    assert result.exit_code == 2
    assert "invalid JSON" in result.output


def test_catalog_list_json_output():
    """Catalog list should return raw structured rows in --json mode."""
    with patch("grocy_mcp.cli.app.catalog_list_data", new_callable=AsyncMock) as mock_fn:
        mock_fn.return_value = [{"id": 1, "name": "Pantry"}]
        with patch("grocy_mcp.cli.app._client") as mock_cf:
            mock_client = MagicMock()
            mock_cf.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(app, ["--json", "catalog", "list", "shopping_lists"])

    assert result.exit_code == 0

    data = json.loads(result.output)
    assert data == [{"id": 1, "name": "Pantry"}]
    mock_fn.assert_awaited_once_with(mock_client, "shopping_lists", None)


def test_system_info_json_has_grocys_time_zone_and_time():
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        mock_client.get_system_info = AsyncMock(
            return_value={"grocy_version": {"Version": "4.7.1"}}
        )
        mock_client.get_system_time = AsyncMock(
            return_value={"timezone": "Europe/Berlin", "time_local": "2026-12-20 18:30:00"}
        )
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        result = runner.invoke(app, ["--json", "system", "info"])

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert (data["grocy_version"]["Version"], data["timezone"], data["time_local"]) == (
        "4.7.1",
        "Europe/Berlin",
        "2026-12-20 18:30:00",
    )


@pytest.mark.parametrize(
    ("args", "description"),
    [([], "<p><b>AAA</b></p>"), (["--description-format", "markdown"], "**AAA**")],
)
def test_equipment_details_json_keeps_grocys_html_unless_a_format_is_given(args, description):
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        mock_client.get_object = AsyncMock(
            return_value={"id": 1, "name": "Scale", "description": "<p><b>AAA</b></p>"}
        )
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        result = runner.invoke(app, ["--json", "equipment", "details", "1", *args])

    assert result.exit_code == 0
    assert json.loads(result.output)["description"] == description


def test_equipment_list_shows_whole_descriptions_as_blocks():
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        mock_client.get_objects = AsyncMock(
            return_value=[
                {"id": 1, "name": "Scale", "description": "<p>Use <b>AAA</b></p><p>Tare</p>"},
                {"id": 2, "name": "Mixer", "description": ""},
            ]
        )
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        result = runner.invoke(
            app,
            [
                "equipment",
                "list",
                "--description-length",
                "full",
                "--description-format",
                "markdown",
            ],
        )

    assert result.exit_code == 0
    assert result.output.splitlines() == [
        "Equipment (2 item(s)):",
        "  [1] Scale",
        "    Use **AAA**",
        "",
        "    Tare",
        "",
        "  [2] Mixer",
    ]


def test_description_length_is_a_number_or_full():
    result = runner.invoke(app, ["recipe", "list", "--description-length", "-1"])

    assert result.exit_code == 2
    assert "or full" in result.output


def test_best_match_takes_the_best_candidate_and_says_so_on_stderr():
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        items = [{"id": 40, "name": "Kitchen scale"}]
        mock_client.get_named_objects = AsyncMock(return_value=items)
        mock_client.get_object = AsyncMock(return_value={"id": 40, "name": "Kitchen scale"})
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        refused = runner.invoke(app, ["equipment", "details", "scale"])
        picked = runner.invoke(app, ["--best-match", "--json", "equipment", "details", "scale"])

    assert refused.exit_code == 1
    assert "Closest: Kitchen scale (40)" in refused.stderr
    assert picked.exit_code == 0
    assert picked.stderr == 'Using "Kitchen scale" (40) for "scale".\n'
    assert json.loads(picked.stdout)["id"] == 40
    mock_client.get_object.assert_awaited_once_with("equipment", 40)


def test_meal_plan_add_to_shopping_list_passes_the_window_and_the_list():
    with patch(
        "grocy_mcp.cli.app.meal_plan_add_to_shopping_list", new_callable=AsyncMock
    ) as mock_shopping:
        mock_shopping.return_value = "ok"
        with patch("grocy_mcp.cli.app._client") as mock_client_factory:
            mock_client = MagicMock()
            mock_client_factory.return_value.__aenter__.return_value = mock_client
            result = runner.invoke(
                app,
                ["meal-plan", "add-to-shopping-list", "--end-date", "2026-12-27", "--list-id", "2"],
            )

    assert result.exit_code == 0
    mock_shopping.assert_awaited_once_with(mock_client, None, "2026-12-27", 2)


def test_the_meal_plan_shopping_preview_prints_its_json_and_the_apply_takes_it():
    preview = {
        "start_date": "2026-12-21",
        "end_date": None,
        "list_id": 1,
        "products": [],
        "warnings": [],
        "actions": [{"action": "add", "product_id": 1, "list_id": 1, "amount": 2}],
    }
    with (
        patch(
            "grocy_mcp.cli.app.workflow_meal_plan_shopping_preview_data", new_callable=AsyncMock
        ) as prev,
        patch(
            "grocy_mcp.cli.app.workflow_meal_plan_shopping_apply_data", new_callable=AsyncMock
        ) as apply,
        patch("grocy_mcp.cli.app._client") as mock_client_factory,
    ):
        prev.return_value = preview
        apply.return_value = {"applied_count": 1, "applied_actions": preview["actions"]}
        mock_client_factory.return_value.__aenter__.return_value = MagicMock()
        shown = runner.invoke(app, ["--json", "workflow", "meal-plan-shopping-preview"])
        actions = json.dumps(json.loads(shown.stdout)["actions"])
        applied = runner.invoke(app, ["workflow", "meal-plan-shopping-apply", actions])

    assert shown.exit_code == 0 and applied.exit_code == 0
    assert apply.await_args.args[1] == preview["actions"]
    assert applied.stdout.strip() == "Meal-plan shopping applied for 1 action(s)."


def _products_client(products: list[dict]) -> MagicMock:
    client = MagicMock()
    client.get_objects = AsyncMock(return_value=products)
    return client


def test_product_list_shows_the_fields_asked_for_and_filters_by_userfield():
    products = [
        {"id": 1, "name": "Milk", "min_stock_amount": 2, "userfields": {"shop": "a=1, b=2"}},
        {"id": 2, "name": "Bread", "min_stock_amount": 0, "userfields": {"shop": "c=3"}},
    ]
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client_factory.return_value.__aenter__.return_value = _products_client(products)
        args = ["product", "list", "--field", "userfields.shop", "--field", "min_stock_amount"]
        result = runner.invoke(app, [*args, "--userfield-match", "shop=b=2"])

    assert result.exit_code == 0
    assert result.stdout.splitlines() == [
        "Milk (ID 1); userfields.shop: a=1, b=2; min_stock_amount: 2"
    ]


def test_product_list_leaves_out_a_field_without_a_value():
    products = [{"id": 2, "name": "Bread", "userfields": {}}]
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client_factory.return_value.__aenter__.return_value = _products_client(products)
        result = runner.invoke(
            app, ["product", "list", "--field", "userfields.shop", "--field", "min_stock_amount"]
        )

    assert result.stdout.splitlines() == ["Bread (ID 2)"]


def test_product_list_refuses_a_filter_without_a_value():
    result = runner.invoke(app, ["product", "list", "--userfield-contains", "notes"])

    assert result.exit_code == 2
    assert "NAME=VALUE expected" in result.output


def test_product_create_names_the_duplicates_and_fails():
    with (
        patch("grocy_mcp.cli.app.product_create_data", new_callable=AsyncMock) as create,
        patch("grocy_mcp.cli.app._client") as mock_client_factory,
    ):
        mock_client_factory.return_value.__aenter__.return_value = MagicMock()
        create.return_value = {
            "created": False,
            "reason": "...",
            "duplicates": [{"product_id": 4, "name": "Milk, whole", "reason": "same words"}],
        }
        result = runner.invoke(
            app, ["product", "create", "Whole milk", "--stock-unit", "Pack", "--location", "Fridge"]
        )

    assert result.exit_code == 1
    assert "  Milk, whole (ID 4): same words" in result.stderr
    create.assert_awaited_once_with(
        mock_client_factory.return_value.__aenter__.return_value,
        "Whole milk",
        "Pack",
        "Fridge",
        None,
        None,
        None,
        None,
        False,
    )


def test_product_create_passes_the_userfields_and_reports_the_product():
    with (
        patch("grocy_mcp.cli.app.product_create_data", new_callable=AsyncMock) as create,
        patch("grocy_mcp.cli.app._client") as mock_client_factory,
    ):
        mock_client_factory.return_value.__aenter__.return_value = MagicMock()
        create.return_value = {
            "created": True,
            "product_id": 9,
            "name": "Oat milk",
            "stock_unit": "Pack",
            "location": "Pantry",
            "product_group": "Drinks",
            "userfields_set": ["notes"],
        }
        result = runner.invoke(
            app,
            [
                "product",
                "create",
                "Oat milk",
                "--stock-unit",
                "Pack",
                "--location",
                "Pantry",
                "--product-group",
                "Drinks",
                "--userfields",
                '{"notes": "organic"}',
                "--force",
            ],
        )

    assert result.exit_code == 0
    assert result.stdout.strip() == (
        "Created product 'Oat milk' (ID 9): unit Pack, location Pantry, group Drinks."
    )
    assert create.await_args.args[7:] == ({"notes": "organic"}, True)


def test_product_create_refuses_userfields_that_are_not_an_object():
    result = runner.invoke(
        app,
        [
            "product",
            "create",
            "Milk",
            "--stock-unit",
            "1",
            "--location",
            "1",
            "--userfields",
            "[1]",
        ],
    )

    assert result.exit_code == 2
    assert "must be a JSON object" in result.output


def test_product_details_json_gives_the_data_with_grocy_html_by_default():
    from tests.test_products import _UNITS, _details_client, _product, _stock

    product = _product(5, "Rice", description="<p>Long <b>grain</b></p>")
    client = _details_client(product, {"quantity_units": _UNITS}, _stock(product, stock_amount=2))
    with (
        patch("grocy_mcp.cli.app._client") as mock_client_factory,
        patch("grocy_mcp.core.products.resolve_product", return_value=5),
    ):
        mock_client_factory.return_value.__aenter__.return_value = client
        default = runner.invoke(app, ["--json", "product", "details", "Rice"])
        markdown = runner.invoke(
            app, ["--json", "product", "details", "Rice", "--description-format", "markdown"]
        )

    assert default.exit_code == 0 and markdown.exit_code == 0
    data = json.loads(default.stdout)
    assert data["description"] == "<p>Long <b>grain</b></p>"
    assert data["location"] == {"id": 2, "name": "Fridge"}
    assert data["stock"]["stock_amount"] == 2
    assert json.loads(markdown.stdout)["description"] == "Long **grain**"


def test_stock_entries_lists_each_entry_on_a_line():
    entries = [
        {
            "entry_id": 24,
            "amount": 2,
            "opened": False,
            "best_before_date": "2026-12-24",
            "purchased_date": None,
            "price": 1.5,
            "location": "Fridge",
            "note": None,
        },
        {
            "entry_id": 25,
            "amount": 0.5,
            "opened": True,
            "best_before_date": None,
            "purchased_date": None,
            "price": None,
            "location": "Freezer",
            "note": "from the market",
        },
    ]
    with (
        patch("grocy_mcp.cli.app.stock_entries_data", new_callable=AsyncMock) as data,
        patch("grocy_mcp.cli.app._client") as mock_client_factory,
    ):
        mock_client_factory.return_value.__aenter__.return_value = MagicMock()
        data.return_value = entries
        result = runner.invoke(app, ["stock", "entries", "Beef"])

    assert result.stdout.splitlines() == [
        "Entry 24: 2 in Fridge, best before 2026-12-24, price 1.5",
        "Entry 25: 0.5 in Freezer, opened, note: from the market",
    ]


def _invoke_with_data(name: str, value, args: list[str]):
    """Run the CLI with the core function `name` answering `value`; returns (result, mock)."""
    with (
        patch(f"grocy_mcp.cli.app.{name}", new_callable=AsyncMock) as data,
        patch("grocy_mcp.cli.app._client") as mock_client_factory,
    ):
        mock_client_factory.return_value.__aenter__.return_value = MagicMock()
        data.return_value = value
        result = runner.invoke(app, args)
    return result, data


def test_stock_levels_lists_products_at_zero_and_what_children_and_a_location_hold():
    rows = [
        {
            "product_id": 1,
            "name": "Milk",
            "amount": 0,
            "amount_aggregated": 3,
            "stock_unit": "Pack",
            "default_location": "Fridge",
            "amount_in_location": 0,
        },
        {
            "product_id": 2,
            "name": "Salt",
            "amount": 1.5,
            "amount_aggregated": 1.5,
            "stock_unit": None,
            "default_location": None,
            "amount_in_location": 1.5,
        },
    ]

    result, _ = _invoke_with_data(
        "stock_levels_data", rows, ["stock", "levels", "--location", "Pantry"]
    )

    assert result.stdout.splitlines() == [
        "Milk (ID 1): 0 Pack, 3 with child products, 0 in Pantry, default location Fridge",
        "Salt (ID 2): 1.5, 1.5 in Pantry",
    ]


def test_stock_by_location_groups_the_stock_under_each_location():
    rows = [
        {
            "product_id": 1,
            "name": "Peas",
            "amount": 2,
            "stock_unit": "Bag",
            "location": "Freezer",
            "is_freezer": True,
        },
        {
            "product_id": 2,
            "name": "Rice",
            "amount": 1,
            "stock_unit": None,
            "location": "Pantry",
            "is_freezer": False,
        },
        {
            "product_id": 3,
            "name": "Salt",
            "amount": 0.5,
            "stock_unit": "kg",
            "location": "Pantry",
            "is_freezer": False,
        },
    ]

    result, _ = _invoke_with_data("stock_by_location_data", rows, ["stock", "by-location"])

    assert result.stdout.splitlines() == [
        "Freezer (freezer):",
        "  Peas (ID 1): 2 Bag",
        "Pantry:",
        "  Rice (ID 2): 1",
        "  Salt (ID 3): 0.5 kg",
    ]


def _usage(**purchases):
    summary = {"count": 0, "total_amount": 0, "median_gap_days": None, "last_gap_days": None}
    return {
        "product": "Milk",
        "product_id": 1,
        "window_days": 30,
        "current_stock": 2,
        "purchases": {
            **summary,
            "total_spent": None,
            "unpriced_purchases": 0,
            "average_unit_price": None,
            **purchases,
        },
        "consumes": {**summary, "spoiled_count": 0, "spoiled_amount": 0},
        "opens": summary,
        "average_daily_use": 0,
        "last_movement": None,
        "days_since_last_movement": None,
    }


def test_stock_usage_stats_says_when_purchases_without_a_price_are_left_out_of_the_spend():
    stats = _usage(
        count=3,
        total_amount=6,
        total_spent=5,
        unpriced_purchases=1,
        average_unit_price=1.25,
        median_gap_days=7,
        last_gap_days=10,
    )

    result, _ = _invoke_with_data("stock_usage_stats_data", stats, ["stock", "usage-stats", "Milk"])

    assert result.stdout.splitlines()[1] == (
        "Purchased: 3 times, 6; spent 5, not counting 1 without a price,"
        " average unit price 1.25; median gap 7 days, last 10"
    )


def test_stock_usage_stats_of_a_product_that_never_moved():
    result, _ = _invoke_with_data(
        "stock_usage_stats_data", _usage(), ["stock", "usage-stats", "Milk", "--days", "30"]
    )

    assert result.stdout.splitlines() == [
        "Milk (ID 1), last 30 days; in stock: 2",
        "Purchased: 0 times, 0",
        "Consumed: 0 times, 0",
        "Opened: 0 times, 0",
        "Average daily use: 0; no movement",
    ]


def test_stock_search_json_includes_userfield_matches_when_asked():
    products = [
        {"id": 1, "name": "Minced beef", "userfields": {"ai_notes": "hakket oksekod"}},
        {"id": 2, "name": "Bread", "userfields": {"ai_notes": ""}},
    ]
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = MagicMock()
        mock_client.get_objects = AsyncMock(side_effect=[products, []])
        mock_client_factory.return_value.__aenter__.return_value = mock_client
        args = ["--json", "stock", "search", "hakket", "--include-userfields"]
        result = runner.invoke(app, args)

    assert json.loads(result.output) == [{**products[0], "matched_userfields": ["ai_notes"]}]


@pytest.mark.parametrize(
    ("flags", "opened"),
    [(["--price", "2.5"], None), (["--open"], True), (["--no-open", "--price", "2.5"], False)],
)
def test_stock_edit_entry_changes_the_opened_state_only_when_asked(flags, opened):
    _, edit = _invoke_with_data(
        "stock_edit_entry", "Updated.", ["stock", "edit-entry", "24", *flags]
    )

    _client, entry_id, amount, *_, open_ = edit.await_args.args
    assert (entry_id, amount, open_) == (24, None, opened)


def test_the_cli_prints_its_version_without_a_command():
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout == f"grocy-mcp-ng {metadata.version('grocy-mcp-ng')}\n"


def test_entity_list_and_details_json_filter_and_return_the_records(base_url, api_key, mock_api):
    route = mock_api.get("/objects/stock_log").mock(
        return_value=httpx.Response(200, json=[{"id": 7, "product_id": 5, "amount": 2}])
    )
    mock_api.get("/objects/stock_log/7").mock(
        return_value=httpx.Response(200, json={"id": 7, "product_id": 5, "amount": 2})
    )

    with patch("grocy_mcp.cli.app._client", lambda: GrocyClient(base_url, api_key)):
        listed = runner.invoke(
            app,
            ["--json", "entity", "list", "stock_log", "--query", "product_id=5"]
            + ["--query", "amount>1", "--order", "id:desc", "--limit", "3"],
        )
        details = runner.invoke(app, ["--json", "entity", "details", "stock_log", "7"])
        refused = runner.invoke(app, ["entity", "list", "stock_log", "--query", "amount"])

    params = route.calls.last.request.url.params
    assert params.get_list("query[]") == ["product_id=5", "amount>1"]
    assert (params["order"], params["limit"]) == ("id:desc", "3")
    assert json.loads(listed.output) == [{"id": 7, "product_id": 5, "amount": 2}]
    assert json.loads(details.output) == {"id": 7, "product_id": 5, "amount": 2}
    assert refused.exit_code != 0
    assert "field<op>value" in refused.output


def test_system_user_list_shows_only_the_id_and_the_names():
    user = {"id": 2, "username": "nora", "display_name": "Nora Perm", "last_name": "Perm"}
    with patch("grocy_mcp.cli.app._client") as mock_client_factory:
        mock_client = AsyncMock()
        mock_client.get_users = AsyncMock(return_value=[user])
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_client_factory.return_value = mock_client

        as_json = runner.invoke(app, ["--json", "system", "user-list"])
        as_text = runner.invoke(app, ["system", "user-list"])

    assert json.loads(as_json.output) == [
        {"id": 2, "username": "nora", "display_name": "Nora Perm"}
    ]
    assert "[2] Nora Perm (username: nora)" in as_text.output
