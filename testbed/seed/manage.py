"""Demo Grocy environment management for the testbed suite."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path

import httpx

from grocy_mcp.client import GrocyClient
from grocy_mcp.exceptions import GrocyAuthError
from testbed.config import TestbedConfig
from testbed.seed.api import GrocySeedClient
from testbed.utils import ensure_dir, read_json

OPTIONAL_GROUPS = {
    "shopping_locations",
    "task_categories",
    "meal_plan_sections",
    "tasks",
    "chores",
    "batteries",
    "equipment",
    "meal_plan",
}


def docker_available() -> bool:
    return shutil.which("docker") is not None


def _compose_files(config: TestbedConfig) -> list[Path]:
    """`compose.yaml`, and an override with `TESTBED_GROCY_IMAGE` in place of its Grocy, if set.

    `compose.yaml` holds the newest Grocy, which Dependabot moves. The gate runs the testbed a
    second time on the oldest supported Grocy, which it names in `TESTBED_GROCY_IMAGE`.
    """
    files = [config.testbed_dir / "compose.yaml"]
    if config.grocy_image:
        override = config.runtime_dir / "compose.image.yaml"
        ensure_dir(config.runtime_dir)
        override.write_text(f'services:\n  grocy:\n    image: "{config.grocy_image}"\n')
        files.append(override)
    return files


def _compose_command(config: TestbedConfig, *args: str) -> list[str]:
    files = [arg for path in _compose_files(config) for arg in ("-f", str(path))]
    return ["docker", "compose", *files, *args]


def _compose_env() -> dict[str, str]:
    env = os.environ.copy()
    getuid = getattr(os, "getuid", None)
    getgid = getattr(os, "getgid", None)
    if callable(getuid):
        env.setdefault("TESTBED_PUID", str(getuid()))
    if callable(getgid):
        env.setdefault("TESTBED_PGID", str(getgid()))
    return env


def reset_runtime_dirs(config: TestbedConfig) -> None:
    for child in ("grocy-data", "reports", "logs"):
        path = config.runtime_dir / child
        if path.exists():
            shutil.rmtree(path)
    _seeded_copy_path(config).unlink(missing_ok=True)
    ensure_dir(config.runtime_dir)


def _run_compose(config: TestbedConfig, *args: str) -> subprocess.CompletedProcess[str]:
    if not docker_available():
        raise RuntimeError("Docker is required to manage the demo Grocy testbed.")
    return subprocess.run(
        _compose_command(config, *args),
        cwd=config.root_dir,
        check=False,
        capture_output=True,
        env=_compose_env(),
        text=True,
    )


def _compose_checked(config: TestbedConfig, *args: str) -> None:
    """Run `docker compose <args>` and fail with what Docker said, its last lines of output."""
    result = _run_compose(config, *args)
    if result.returncode == 0:
        return
    output = "\n".join(part.strip() for part in (result.stderr, result.stdout) if part.strip())
    tail = "\n".join(output.splitlines()[-20:]) or "(no output)"
    raise RuntimeError(
        f"docker compose {' '.join(args)} failed with exit status {result.returncode}:\n{tail}"
    )


def compose_down(config: TestbedConfig) -> None:
    _run_compose(config, "down", "--remove-orphans")


def compose_up(config: TestbedConfig) -> None:
    _compose_checked(config, "up", "-d")


def _database_ready(database_path: Path) -> bool:
    if not database_path.exists() or database_path.stat().st_size == 0:
        return False
    try:
        with sqlite3.connect(database_path) as connection:
            rows = connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name IN ('migrations', 'users', 'api_keys')
                """
            ).fetchall()
    except sqlite3.Error:
        return False
    names = {str(row[0]) for row in rows}
    return {"migrations", "users", "api_keys"}.issubset(names)


def wait_for_grocy(base_url: str, database_path: Path, timeout: int = 120) -> None:
    deadline = time.time() + timeout
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            response = httpx.get(base_url, follow_redirects=True, timeout=10.0)
            if response.status_code == 200 and _database_ready(database_path):
                return
            last_error = RuntimeError(
                "Grocy responded before the SQLite schema was fully initialized."
            )
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(2)
    raise RuntimeError(f"Grocy demo instance did not become ready: {last_error!r}")


def install_api_key(database_path: Path, api_key: str) -> None:
    """Give the demo Grocy the testbed's API key, owned by its first user.

    The row is the one Grocy writes when a user creates a key (`ApiKeyService::CreateApiKey`): a
    `default` key that does not expire. Grocy reads its database on every request, so the key
    works at once, and every call of the testbed goes through Grocy's own API key check.
    """
    with closing(sqlite3.connect(database_path)) as connection, connection:
        user = connection.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
        if user is None:
            raise RuntimeError("The demo Grocy has no user to own the testbed's API key.")
        connection.execute("DELETE FROM api_keys WHERE api_key = ?", (api_key,))
        connection.execute(
            "INSERT INTO api_keys (api_key, user_id, expires, key_type)"
            " VALUES (?, ?, '2999-12-31 23:59:59', 'default')",
            (api_key, user[0]),
        )


async def check_api_key(config: TestbedConfig) -> None:
    """Fail unless the demo Grocy accepts the testbed's API key and refuses any other.

    Both go through `GrocyClient`, so this also checks the header it sends and that a refused
    key raises `GrocyAuthError`.
    """
    async with GrocyClient(config.grocy_base_url, config.grocy_api_key) as client:
        await client.get_system_info()
    try:
        async with GrocyClient(config.grocy_base_url, f"not-{config.grocy_api_key}") as client:
            await client.get_system_info()
    except GrocyAuthError:
        return
    raise RuntimeError("The demo Grocy accepted an API key it was never given.")


def _create_named_entities(
    grocy: GrocySeedClient,
    group_name: str,
    entity: str,
    items: list[dict],
) -> tuple[dict[str, int], list[str]]:
    ids: dict[str, int] = {}
    warnings: list[str] = []
    existing_by_name = {
        " ".join(str(item.get("name", "")).casefold().split()): int(item["id"])
        for item in grocy.get_objects(entity)
        if item.get("name") and item.get("id")
    }
    for item in items:
        payload = {key: value for key, value in item.items() if key != "name"}
        name = str(item["name"])
        normalized_name = " ".join(name.casefold().split())
        if normalized_name in existing_by_name:
            ids[name] = existing_by_name[normalized_name]
            continue
        try:
            ids[name] = grocy.create_object(entity, {"name": name, **payload})
        except httpx.HTTPStatusError as exc:  # pragma: no cover - live Grocy validation
            if group_name in OPTIONAL_GROUPS:
                warnings.append(f"{group_name}:{name}: {exc}")
            else:
                raise
    return ids, warnings


def bootstrap_demo_household(config: TestbedConfig, seed_profile_path: Path) -> list[str]:
    profile = read_json(seed_profile_path)
    warnings: list[str] = []

    with GrocySeedClient(config.grocy_base_url, config.grocy_api_key) as grocy:
        ids: dict[str, dict[str, int]] = {}

        for group_name, entity in (
            ("quantity_units", "quantity_units"),
            ("locations", "locations"),
            ("shopping_lists", "shopping_lists"),
            ("shopping_locations", "shopping_locations"),
            ("task_categories", "task_categories"),
            ("meal_plan_sections", "meal_plan_sections"),
            ("batteries", "batteries"),
        ):
            items = profile.get(group_name, [])
            created, group_warnings = _create_named_entities(grocy, group_name, entity, items)
            ids[group_name] = created
            warnings.extend(group_warnings)

        ids["products"] = {}
        for item in profile.get("products", []):
            payload = {
                "name": item["name"],
                "description": item.get("description", ""),
                "location_id": ids["locations"][item["location"]],
                "qu_id_purchase": ids["quantity_units"][item["purchase_unit"]],
                "qu_id_stock": ids["quantity_units"][item["stock_unit"]],
            }
            if "min_stock_amount" in item:
                payload["min_stock_amount"] = item["min_stock_amount"]
            product_id = grocy.create_object("products", payload)
            ids["products"][item["name"]] = product_id
            for barcode in item.get("barcodes", []):
                barcode_payload = {"product_id": product_id, "barcode": barcode}
                shopping_location = item.get("shopping_location")
                if shopping_location:
                    barcode_payload["shopping_location_id"] = ids["shopping_locations"][
                        shopping_location
                    ]
                grocy.create_object("product_barcodes", barcode_payload)
            stock_amount = float(item.get("stock_amount", 0))
            if stock_amount > 0:
                grocy.add_stock(product_id, stock_amount)

        ids["recipes"] = {}
        for item in profile.get("recipes", []):
            recipe_id = grocy.create_object(
                "recipes",
                {"name": item["name"], "description": item.get("description", "")},
            )
            ids["recipes"][item["name"]] = recipe_id
            for ingredient in item.get("ingredients", []):
                grocy.create_object(
                    "recipes_pos",
                    {
                        "recipe_id": recipe_id,
                        "product_id": ids["products"][ingredient["product"]],
                        "amount": ingredient["amount"],
                    },
                )

        for item in profile.get("shopping_items", []):
            grocy.create_object(
                "shopping_list",
                {
                    "shopping_list_id": ids["shopping_lists"][item["list"]],
                    "product_id": ids["products"][item["product"]],
                    "amount": item.get("amount", 1),
                    "note": item.get("note", ""),
                },
            )

        for item in profile.get("tasks", []):
            payload = {"name": item["name"], "description": item.get("description", "")}
            category = item.get("category")
            if category:
                payload["category_id"] = ids["task_categories"][category]
            try:
                grocy.create_object("tasks", payload)
            except httpx.HTTPStatusError as exc:  # pragma: no cover - live Grocy validation
                warnings.append(f"tasks:{item['name']}: {exc}")

        for item in profile.get("chores", []):
            payload = {
                "name": item["name"],
                "description": item.get("description", ""),
                "period_type": item.get("period_type", "weekly"),
                "period_days": item.get("period_days", 7),
            }
            try:
                grocy.create_object("chores", payload)
            except httpx.HTTPStatusError as exc:  # pragma: no cover - live Grocy validation
                warnings.append(f"chores:{item['name']}: {exc}")

        ids["equipment"] = {}
        for item in profile.get("equipment", []):
            payload = {"name": item["name"], "description": item.get("description", "")}
            try:
                ids["equipment"][item["name"]] = grocy.create_object("equipment", payload)
            except httpx.HTTPStatusError as exc:  # pragma: no cover - live Grocy validation
                warnings.append(f"equipment:{item['name']}: {exc}")

        for item in profile.get("meal_plan", []):
            payload = {
                "day": item["day"],
                "type": item.get("type", "recipe"),
                "note": item.get("note", ""),
            }
            recipe = item.get("recipe")
            if recipe:
                payload["recipe_id"] = ids["recipes"][recipe]
            section = item.get("section")
            if section:
                payload["section_id"] = ids["meal_plan_sections"][section]
            try:
                grocy.create_object("meal_plan", payload)
            except httpx.HTTPStatusError as exc:  # pragma: no cover - live Grocy validation
                warnings.append(f"meal_plan:{item.get('day', '?')}: {exc}")

        return warnings


def _database_path(config: TestbedConfig) -> Path:
    return config.runtime_dir / "grocy-data" / "data" / "grocy.db"


def _seeded_copy_path(config: TestbedConfig) -> Path:
    return config.runtime_dir / "seeded.db"


def _copy_database(source: Path, target: Path) -> None:
    """Make the SQLite database `target` hold what `source` holds.

    SQLite's own backup writes into the file that is there, under its locks and through its
    journal. So the file keeps its owner, which on Linux is the user the container runs as, and
    neither a request that is still open nor a left `-journal` or `-wal` file spoils the copy.
    """
    with closing(sqlite3.connect(source)) as origin, closing(sqlite3.connect(target)) as copy:
        origin.backup(copy)


def keep_seeded_copy(config: TestbedConfig) -> None:
    """Keep a copy of the database of the demo Grocy, seeded just now, for `reset_demo_data`."""
    _copy_database(_database_path(config), _seeded_copy_path(config))


def reset_demo_data(config: TestbedConfig) -> None:
    """Bring the demo Grocy back to the state `keep_seeded_copy` kept, API key included.

    Grocy opens its database anew for every request and keeps no data outside it that a scenario
    changes, so it needs no restart.
    """
    seeded = _seeded_copy_path(config)
    if not seeded.exists():
        raise RuntimeError(
            f"There is no seeded database at {seeded}. "
            "`python -m testbed.seed.reset_demo_env` starts a demo Grocy and keeps one."
        )
    _copy_database(seeded, _database_path(config))


def start_demo_grocy(config: TestbedConfig) -> None:
    """Start an empty demo Grocy with a full Docker Compose lifecycle and give it the API key."""
    compose_down(config)
    reset_runtime_dirs(config)
    compose_up(config)
    db_path = _database_path(config)
    wait_for_grocy(config.grocy_base_url, db_path)
    install_api_key(db_path, config.grocy_api_key)


def ensure_demo_environment(config: TestbedConfig, seed_profile_path: Path) -> list[str]:
    """Perform a full Docker Compose lifecycle, seed the demo household and keep a copy of it."""
    start_demo_grocy(config)
    warnings = bootstrap_demo_household(config, seed_profile_path)
    keep_seeded_copy(config)
    return warnings
