"""Tests for the testbed package."""

from __future__ import annotations

import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import respx
from fastmcp.client.client import CallToolResult as FastMcpCallToolResult

from grocy_mcp.exceptions import GrocyAuthError
from testbed import config as testbed_config
from testbed.evaluators.state import assert_expected_outcome
from testbed.loaders import load_confirmation, load_expected_outcome, load_manifest
from testbed.models import ExpectedOutcome, MutationExpectation, ScenarioConfirmation
from testbed.runners.common import build_stock_apply_items, flatten_shopping_actions
from testbed.runners.run_scenario import _StdioMcpRunner
from testbed.runners.run_suite import run_suite
from testbed.seed.manage import (
    _compose_command,
    _compose_env,
    _create_named_entities,
    check_api_key,
    compose_up,
    ensure_demo_environment,
    install_api_key,
    keep_seeded_copy,
    reset_demo_data,
    reset_runtime_dirs,
    wait_for_grocy,
)
from testbed.utils import TESTBED_DIR


def test_load_manifest_and_related_files():
    manifest = load_manifest(TESTBED_DIR / "scenarios" / "receipt-stock-basic.json")
    confirmation = load_confirmation(
        TESTBED_DIR / "scenarios" / "confirmations" / "receipt-stock-ambiguous.json"
    )
    expected = load_expected_outcome(
        TESTBED_DIR / "scenarios" / "expected" / "receipt-stock-basic.json"
    )

    assert manifest.id == "receipt-stock-basic"
    assert confirmation.product_resolutions[0].product == "Whole Milk"
    assert expected.shopping_lists[0].list_name == "Weekly"


def test_build_stock_apply_items_uses_confirmation_override():
    preview = [
        {"input_index": 0, "status": "ambiguous", "candidates": []},
        {"input_index": 1, "status": "matched", "matched_product_id": 44},
    ]
    normalized = [
        {"label": "milk", "quantity": 1, "note": "receipt"},
        {"label": "oat milk", "quantity": 2},
    ]
    confirmation = ScenarioConfirmation.model_validate(
        {"product_resolutions": [{"input_index": 0, "product": "Whole Milk"}]}
    )

    apply_items, actions = build_stock_apply_items(
        preview,
        normalized,
        confirmation,
        {"whole milk": 12, "oat milk": 44},
    )

    assert apply_items == [
        {"product_id": 12, "amount": 1, "note": "receipt"},
        {"product_id": 44, "amount": 2},
    ]
    assert actions[0]["action"] == "resolve_override"
    assert actions[1]["action"] == "use_matched"


def test_assert_expected_outcome_checks_mutations_and_absent_items():
    before = {
        "stock": {"Whole Milk": 0.0},
        "shopping_lists": {"Weekly": {"Whole Milk": 2.0, "Bread": 1.0}},
    }
    after = {
        "stock": {"Whole Milk": 2.0},
        "shopping_lists": {"Weekly": {"Bread": 1.0}},
    }
    expected = ExpectedOutcome.model_validate(
        {
            "stock": [{"product": "Whole Milk", "amount": 2}],
            "shopping_lists": [
                {
                    "list_name": "Weekly",
                    "items": [{"product": "Bread", "amount": 1}],
                    "absent": ["Whole Milk"],
                }
            ],
            "mutations": MutationExpectation(
                stock_changed=True, shopping_changed=True
            ).model_dump(),
        }
    )

    assertions = assert_expected_outcome(before, after, expected)

    assert all(item["passed"] for item in assertions)


def test_wait_for_grocy_drives_root_route_until_database_ready(monkeypatch, tmp_path):
    responses = iter(
        [
            httpx.Response(200, request=httpx.Request("GET", "http://grocy.test/")),
            httpx.Response(200, request=httpx.Request("GET", "http://grocy.test/")),
        ]
    )
    readiness = iter([False, True])
    seen_urls: list[str] = []

    def fake_get(url: str, **kwargs):
        seen_urls.append(url)
        return next(responses)

    monkeypatch.setattr("testbed.seed.manage.httpx.get", fake_get)
    monkeypatch.setattr("testbed.seed.manage._database_ready", lambda path: next(readiness))
    monkeypatch.setattr("testbed.seed.manage.time.sleep", lambda _: None)

    wait_for_grocy("http://grocy.test", tmp_path / "grocy.db", timeout=1)

    assert seen_urls == [
        "http://grocy.test",
        "http://grocy.test",
    ]


def _grocy_database(path: Path) -> Path:
    """An SQLite file with Grocy's `users` and `api_keys` tables, as its migrations leave them."""
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript(
            """
            CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL);
            INSERT INTO users (username) VALUES ('admin');
            CREATE TABLE api_keys (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT UNIQUE,
                api_key TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL,
                expires DATETIME,
                last_used DATETIME,
                row_created_timestamp DATETIME DEFAULT (datetime('now', 'localtime')),
                key_type TEXT NOT NULL DEFAULT 'default',
                description TEXT
            );
            """
        )
    return path


def _api_keys(path: Path) -> list[tuple]:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(
            "SELECT api_key, user_id, expires, key_type FROM api_keys"
        ).fetchall()


def test_install_api_key_writes_the_row_grocy_writes_for_a_new_key(tmp_path):
    database = _grocy_database(tmp_path / "grocy.db")

    install_api_key(database, "testbed-demo-key")
    install_api_key(database, "testbed-demo-key")

    assert _api_keys(database) == [("testbed-demo-key", 1, "2999-12-31 23:59:59", "default")]


def test_install_api_key_needs_a_user(tmp_path):
    database = _grocy_database(tmp_path / "grocy.db")
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("DELETE FROM users")

    with pytest.raises(RuntimeError, match="no user"):
        install_api_key(database, "testbed-demo-key")


def _grocy_accepting(*keys: str) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.headers.get("GROCY-API-KEY") in keys:
            return httpx.Response(200, json={"grocy_version": {"Version": "4.7.0"}})
        return httpx.Response(401)

    respx.get("http://grocy.test/api/system/info").mock(side_effect=answer)


@respx.mock
async def test_check_api_key_passes_when_only_the_testbed_key_is_accepted():
    _grocy_accepting("testbed-demo-key")
    await check_api_key(
        SimpleNamespace(grocy_base_url="http://grocy.test", grocy_api_key="testbed-demo-key")
    )


@respx.mock
async def test_check_api_key_fails_when_the_testbed_key_is_refused():
    _grocy_accepting()
    with pytest.raises(GrocyAuthError):
        await check_api_key(
            SimpleNamespace(grocy_base_url="http://grocy.test", grocy_api_key="testbed-demo-key")
        )


@respx.mock
async def test_check_api_key_fails_when_any_key_is_accepted():
    _grocy_accepting("testbed-demo-key", "not-testbed-demo-key")
    with pytest.raises(RuntimeError, match="never given"):
        await check_api_key(
            SimpleNamespace(grocy_base_url="http://grocy.test", grocy_api_key="testbed-demo-key")
        )


def test_create_named_entities_reuses_existing_names_case_insensitively():
    class FakeGrocy:
        def __init__(self) -> None:
            self.create_calls: list[tuple[str, dict]] = []

        def get_objects(self, entity: str):
            assert entity == "quantity_units"
            return [{"id": 2, "name": "Piece"}, {"id": 3, "name": "Pack"}]

        def create_object(self, entity: str, data: dict):
            self.create_calls.append((entity, data))
            return 10 + len(self.create_calls)

    grocy = FakeGrocy()

    ids, warnings = _create_named_entities(
        grocy,
        "quantity_units",
        "quantity_units",
        [
            {"name": "piece", "description": "Countable items"},
            {"name": "carton", "description": "Cartons"},
        ],
    )

    assert ids == {"piece": 2, "carton": 11}
    assert warnings == []
    assert grocy.create_calls == [("quantity_units", {"name": "carton", "description": "Cartons"})]


def test_compose_env_inherits_host_ids(monkeypatch):
    monkeypatch.setenv("EXISTING_VAR", "present")
    monkeypatch.setattr("testbed.seed.manage.os.getuid", lambda: 1234, raising=False)
    monkeypatch.setattr("testbed.seed.manage.os.getgid", lambda: 5678, raising=False)

    env = _compose_env()

    assert env["EXISTING_VAR"] == "present"
    assert env["TESTBED_PUID"] == "1234"
    assert env["TESTBED_PGID"] == "5678"


def test_compose_env_preserves_explicit_ids(monkeypatch):
    monkeypatch.setenv("TESTBED_PUID", "1111")
    monkeypatch.setenv("TESTBED_PGID", "2222")
    monkeypatch.setattr("testbed.seed.manage.os.getuid", lambda: 1234, raising=False)
    monkeypatch.setattr("testbed.seed.manage.os.getgid", lambda: 5678, raising=False)

    env = _compose_env()

    assert env["TESTBED_PUID"] == "1111"
    assert env["TESTBED_PGID"] == "2222"


def test_the_testbed_asks_the_port_its_grocy_gets(monkeypatch):
    monkeypatch.delenv("TESTBED_GROCY_BASE_URL", raising=False)
    monkeypatch.delenv("TESTBED_PORT", raising=False)
    published = re.search(
        r"\$\{TESTBED_PORT:-(\d+)\}:80", (TESTBED_DIR / "compose.yaml").read_text("utf-8")
    )
    assert published
    assert (
        testbed_config.TestbedConfig.from_env().grocy_base_url == f"http://127.0.0.1:{published[1]}"
    )

    monkeypatch.setenv("TESTBED_PORT", "9284")
    assert testbed_config.TestbedConfig.from_env().grocy_base_url == "http://127.0.0.1:9284"


def test_flatten_shopping_actions_strips_preview_only_fields():
    actions = flatten_shopping_actions(
        [
            {
                "actions": [
                    {
                        "shopping_item_id": 1,
                        "action": "remove",
                        "previous_amount": 2,
                    },
                    {
                        "shopping_item_id": 2,
                        "action": "set_amount",
                        "previous_amount": 3,
                        "new_amount": 1,
                    },
                ]
            }
        ]
    )

    assert actions == [
        {"shopping_item_id": 1, "action": "remove"},
        {"shopping_item_id": 2, "action": "set_amount", "new_amount": 1},
    ]


@pytest.mark.asyncio
async def test_stdio_runner_unwraps_fastmcp_call_tool_result():
    runner = _StdioMcpRunner(
        SimpleNamespace(
            mcp_bin="grocy-mcp",
            root_dir=Path.cwd(),
            grocy_base_url="http://grocy.test",
            grocy_api_key="testbed-demo-key",
        )
    )

    class FakeClient:
        async def call_tool(self, tool_name: str, arguments: dict[str, object]):
            assert tool_name == "workflow_match_products_preview"
            assert arguments == {"items": "[]"}
            return FastMcpCallToolResult(
                content=[],
                structured_content={"result": [{"input_index": 0, "status": "matched"}]},
                meta=None,
                data=[{"input_index": 0, "status": "matched"}],
                is_error=False,
            )

    runner.client = FakeClient()

    result = await runner.call("workflow_match_products_preview", items="[]")

    assert result == [{"input_index": 0, "status": "matched"}]


@pytest.mark.asyncio
async def test_run_suite_seeds_once_then_resets(monkeypatch):
    run_mock = AsyncMock(
        side_effect=[
            SimpleNamespace(duration_ms=101),
            SimpleNamespace(duration_ms=202),
        ]
    )

    monkeypatch.setattr(
        "testbed.runners.run_suite.SUITES",
        {"pr": [("a", "cli", "golden", "in_process"), ("b", "mcp", "golden", "in_process")]},
    )
    steps: list[str] = []

    async def check_api_key(config):
        steps.append("check key")

    monkeypatch.setattr(
        "testbed.runners.run_suite.start_demo_grocy", lambda config: steps.append("start")
    )
    monkeypatch.setattr("testbed.runners.run_suite.check_api_key", check_api_key)
    monkeypatch.setattr(
        "testbed.runners.run_suite.bootstrap_demo_household",
        lambda config, seed_profile: steps.append("seed") or [],
    )
    monkeypatch.setattr(
        "testbed.runners.run_suite.keep_seeded_copy", lambda config: steps.append("keep")
    )
    monkeypatch.setattr(
        "testbed.runners.run_suite.reset_demo_data", lambda config: steps.append("reset")
    )
    monkeypatch.setattr("testbed.runners.run_suite.run_scenario", run_mock)
    monkeypatch.setattr("testbed.runners.run_suite.source_ready", lambda source, config: True)
    monkeypatch.setattr(
        "testbed.runners.run_suite.TestbedConfig.from_env",
        lambda: SimpleNamespace(
            manage_environment=True,
            seed_dir=TESTBED_DIR / "seed",
            reports_dir=TESTBED_DIR / "runtime" / "reports",
            openai_model=None,
            anthropic_model=None,
            openai_compatible_model=None,
        ),
    )

    warnings = await run_suite("pr")

    assert warnings == []
    # the key is checked before seeding, and the copy is kept before a scenario changes anything
    assert steps == ["start", "check key", "seed", "keep", "reset"]
    assert run_mock.await_count == 2


@pytest.mark.asyncio
async def test_run_suite_prints_progress_and_summary(monkeypatch, capsys):
    run_mock = AsyncMock(
        side_effect=[
            SimpleNamespace(duration_ms=101),
            SimpleNamespace(duration_ms=202),
        ]
    )

    monkeypatch.setattr(
        "testbed.runners.run_suite.SUITES",
        {"pr": [("a", "cli", "golden", "in_process"), ("b", "mcp", "golden", "in_process")]},
    )
    key_checks = AsyncMock()
    monkeypatch.setattr("testbed.runners.run_suite.check_api_key", key_checks)
    monkeypatch.setattr("testbed.runners.run_suite.run_scenario", run_mock)
    monkeypatch.setattr("testbed.runners.run_suite.source_ready", lambda source, config: True)
    monkeypatch.setattr(
        "testbed.runners.run_suite.TestbedConfig.from_env",
        lambda: SimpleNamespace(
            manage_environment=False,
            seed_dir=TESTBED_DIR / "seed",
            reports_dir=TESTBED_DIR / "runtime" / "reports",
            openai_model=None,
            anthropic_model=None,
            openai_compatible_model=None,
        ),
    )

    warnings = await run_suite("pr")

    output = capsys.readouterr().out
    assert warnings == []
    assert "Running testbed suite 'pr' with 2 scenario(s)." in output
    assert "[1/2] Running a via cli/golden/in_process..." in output
    assert "[1/2] Passed a in 101ms (cli/golden/in_process)." in output
    assert "[2/2] Running b via mcp/golden/in_process..." in output
    assert "[2/2] Passed b in 202ms (mcp/golden/in_process)." in output
    assert "Suite 'pr' completed: 2 passed, 0 skipped, 0 warning(s)." in output
    assert f"Testbed reports written to: {TESTBED_DIR / 'runtime' / 'reports'}" in output
    assert key_checks.await_count == 1, "the key is checked against a Grocy it does not manage"


@pytest.mark.asyncio
async def test_run_suite_prints_skipped_provider_summary(monkeypatch, capsys):
    run_mock = AsyncMock()

    monkeypatch.setattr(
        "testbed.runners.run_suite.SUITES",
        {"nightly": [("a", "mcp", "openai", "stdio")]},
    )
    monkeypatch.setattr("testbed.runners.run_suite.check_api_key", AsyncMock())
    monkeypatch.setattr("testbed.runners.run_suite.run_scenario", run_mock)
    monkeypatch.setattr("testbed.runners.run_suite.source_ready", lambda source, config: False)
    monkeypatch.setattr(
        "testbed.runners.run_suite.TestbedConfig.from_env",
        lambda: SimpleNamespace(
            manage_environment=False,
            seed_dir=TESTBED_DIR / "seed",
            reports_dir=TESTBED_DIR / "runtime" / "reports",
            openai_model=None,
            anthropic_model=None,
            openai_compatible_model=None,
        ),
    )

    warnings = await run_suite("nightly")

    output = capsys.readouterr().out
    assert warnings == ["Skipped a/mcp/openai: provider not configured."]
    assert "[1/1] Skipped a (mcp/openai/stdio): provider not configured." in output
    assert "Suite 'nightly' completed: 0 passed, 1 skipped, 1 warning(s)." in output
    assert run_mock.await_count == 0


def _record_lifecycle(monkeypatch) -> list[str]:
    """Record the demo Grocy's lifecycle steps in `testbed.seed.manage`, in their order."""
    steps: list[str] = []
    for name in ("compose_down", "reset_runtime_dirs", "compose_up", "keep_seeded_copy"):
        monkeypatch.setattr(
            f"testbed.seed.manage.{name}", lambda config, name=name: steps.append(name)
        )
    monkeypatch.setattr(
        "testbed.seed.manage.wait_for_grocy", lambda url, path: steps.append("wait_for_grocy")
    )
    monkeypatch.setattr(
        "testbed.seed.manage.install_api_key", lambda path, key: steps.append(f"install {key}")
    )

    def seed(config, profile) -> list[str]:
        steps.append("seed")
        return []

    monkeypatch.setattr("testbed.seed.manage.bootstrap_demo_household", seed)
    return steps


def _managed_config(tmp_path):
    return SimpleNamespace(
        runtime_dir=tmp_path, grocy_base_url="http://grocy.test", grocy_api_key="key"
    )


def test_ensure_demo_environment_installs_the_key_before_seeding(monkeypatch, tmp_path):
    steps = _record_lifecycle(monkeypatch)
    ensure_demo_environment(_managed_config(tmp_path), tmp_path / "profile.json")
    assert steps == [
        "compose_down",
        "reset_runtime_dirs",
        "compose_up",
        "wait_for_grocy",
        "install key",
        "seed",
        "keep_seeded_copy",
    ]


def _write(database: Path, statement: str) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(statement)


def _stock(database: Path) -> list[tuple]:
    with closing(sqlite3.connect(database)) as connection:
        return connection.execute("SELECT amount FROM stock ORDER BY amount").fetchall()


@pytest.mark.parametrize("journal_mode", ["delete", "wal"])
def test_reset_demo_data_brings_the_seeded_database_back(tmp_path, journal_mode):
    config = _managed_config(tmp_path)
    database = tmp_path / "grocy-data" / "data" / "grocy.db"
    database.parent.mkdir(parents=True)
    _write(database, "CREATE TABLE stock (amount)")
    _write(database, "INSERT INTO stock VALUES (6)")
    keep_seeded_copy(config)

    with closing(sqlite3.connect(database)) as grocy, grocy:
        # stays open, so that in the mode `wal` the change is still in the `-wal` file
        grocy.execute(f"PRAGMA journal_mode = {journal_mode}")
        grocy.execute("INSERT INTO stock VALUES (1)")
        grocy.commit()
        assert _stock(database) == [(1,), (6,)]
        reset_demo_data(config)
        assert _stock(database) == [(6,)]


def test_reset_demo_data_needs_the_copy_of_this_demo_grocy(tmp_path):
    """The copy of the Grocy before this one, perhaps of another version, goes with its data."""
    config = _managed_config(tmp_path)
    database = tmp_path / "grocy-data" / "data" / "grocy.db"
    database.parent.mkdir(parents=True)
    _write(database, "CREATE TABLE stock (amount)")
    keep_seeded_copy(config)
    reset_runtime_dirs(config)

    with pytest.raises(RuntimeError, match="no seeded database"):
        reset_demo_data(config)
    assert not database.exists()


def _compose_config(tmp_path, grocy_image=None):
    return SimpleNamespace(
        testbed_dir=tmp_path,
        root_dir=tmp_path,
        runtime_dir=tmp_path / "runtime",
        grocy_image=grocy_image,
    )


def test_compose_runs_the_grocy_named_in_testbed_grocy_image(tmp_path):
    image = "ghcr.io/linuxserver/grocy:4.4.1@sha256:" + "0" * 64
    command = _compose_command(_compose_config(tmp_path, image), "up", "-d")

    override = tmp_path / "runtime" / "compose.image.yaml"
    assert command == [
        "docker",
        "compose",
        "-f",
        str(tmp_path / "compose.yaml"),
        "-f",
        str(override),
        "up",
        "-d",
    ]
    assert override.read_text() == f'services:\n  grocy:\n    image: "{image}"\n'


def test_compose_runs_the_grocy_of_compose_yaml_without_testbed_grocy_image(tmp_path):
    command = _compose_command(_compose_config(tmp_path), "up", "-d")

    assert command == ["docker", "compose", "-f", str(tmp_path / "compose.yaml"), "up", "-d"]
    assert not (tmp_path / "runtime").exists()


def _failing_compose(monkeypatch) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="Error: port 9283 in use")

    monkeypatch.setattr("testbed.seed.manage.docker_available", lambda: True)
    monkeypatch.setattr("testbed.seed.manage.subprocess.run", fake_run)
    return calls


def test_compose_fails_once_with_dockers_output(monkeypatch, tmp_path):
    calls = _failing_compose(monkeypatch)
    with pytest.raises(RuntimeError) as failure:
        compose_up(_compose_config(tmp_path))
    assert "docker compose up -d failed with exit status 1" in str(failure.value)
    assert "Error: port 9283 in use" in str(failure.value)
    assert len(calls) == 1  # no second try: a failure is reported, not retried
