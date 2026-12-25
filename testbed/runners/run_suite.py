"""Run a named testbed suite matrix."""

from __future__ import annotations

import argparse
import asyncio

from testbed.config import TestbedConfig
from testbed.models import SupportedMode, SupportedSource
from testbed.runners.common import source_ready
from testbed.runners.run_scenario import run_scenario
from testbed.seed.manage import (
    bootstrap_demo_household,
    check_api_key,
    keep_seeded_copy,
    reset_demo_data,
    start_demo_grocy,
)

SUITES: dict[str, list[tuple[str, SupportedMode, SupportedSource, str]]] = {
    "pr": [
        ("receipt-stock-basic", "cli", "golden", "in_process"),
        ("receipt-stock-basic", "mcp", "golden", "in_process"),
        ("pantry-audit-basic", "cli", "golden", "in_process"),
        ("pantry-audit-basic", "mcp", "golden", "in_process"),
        ("recipe-url-shopping-basic", "cli", "golden", "in_process"),
        ("recipe-url-shopping-basic", "mcp", "golden", "in_process"),
        ("receipt-stock-ambiguous", "cli", "golden", "in_process"),
        ("receipt-stock-ambiguous", "mcp", "golden", "in_process"),
        ("meal-plan-shopping-basic", "cli", "golden", "in_process"),
        ("meal-plan-shopping-basic", "mcp", "golden", "in_process"),
        ("meal-plan-shopping-family", "cli", "golden", "in_process"),
        ("meal-plan-shopping-family", "mcp", "golden", "in_process"),
        ("recipe-shopping-basic", "cli", "golden", "in_process"),
        ("recipe-shopping-basic", "mcp", "golden", "in_process"),
        ("receipt-stock-basic", "mcp", "golden", "stdio"),
    ],
    "nightly": [
        ("receipt-stock-basic", "cli", "golden", "in_process"),
        ("receipt-stock-basic", "mcp", "golden", "in_process"),
        ("pantry-audit-basic", "cli", "golden", "in_process"),
        ("pantry-audit-basic", "mcp", "golden", "in_process"),
        ("recipe-url-shopping-basic", "cli", "golden", "in_process"),
        ("recipe-url-shopping-basic", "mcp", "golden", "in_process"),
        ("receipt-stock-basic", "mcp", "openai", "stdio"),
        ("receipt-stock-basic", "mcp", "anthropic", "stdio"),
        ("pantry-audit-basic", "mcp", "openai_compatible", "stdio"),
        ("recipe-url-shopping-basic", "mcp", "openai", "stdio"),
        ("recipe-url-shopping-basic", "mcp", "anthropic", "stdio"),
    ],
    "release": [
        ("receipt-stock-basic", "cli", "golden", "in_process"),
        ("receipt-stock-basic", "mcp", "golden", "in_process"),
        ("pantry-audit-basic", "cli", "golden", "in_process"),
        ("recipe-url-shopping-basic", "cli", "golden", "in_process"),
        ("receipt-stock-basic", "mcp", "openai", "stdio"),
        ("recipe-url-shopping-basic", "mcp", "anthropic", "stdio"),
    ],
}


async def run_suite(name: str) -> list[str]:
    """Run every scenario in the named suite matrix.

    When ``config.manage_environment`` is ``True`` the Docker-backed demo
    environment is started and seeded once before the first scenario, then
    brought back to that state between subsequent scenarios by copying the
    seeded database back. Before anything is seeded or run, the API key is
    checked against Grocy, managed or not.
    """
    config = TestbedConfig.from_env()
    if name not in SUITES:
        raise RuntimeError(f"Unknown suite '{name}'.")

    warnings: list[str] = []
    passed = 0
    skipped = 0
    total = len(SUITES[name])
    seed_profile = config.seed_dir / "demo_profile.json"
    print(f"Running testbed suite '{name}' with {total} scenario(s).")
    if config.manage_environment:
        print("Preparing Docker-backed demo Grocy environment...")
        start_demo_grocy(config)
    await check_api_key(config)
    if config.manage_environment:
        warnings.extend(bootstrap_demo_household(config, seed_profile))
        keep_seeded_copy(config)
    for scenario_id, mode, source, transport in SUITES[name]:
        scenario_index = passed + skipped + 1
        if config.manage_environment and scenario_index > 1:
            print(f"[{scenario_index}/{total}] Resetting demo data before {scenario_id}...")
            reset_demo_data(config)
        if not source_ready(source, config):
            print(
                f"[{scenario_index}/{total}] Skipped {scenario_id} ({mode}/{source}/{transport}): "
                "provider not configured."
            )
            warnings.append(f"Skipped {scenario_id}/{mode}/{source}: provider not configured.")
            skipped += 1
            continue
        provider_model = None
        if source == "openai":
            provider_model = config.openai_model
        elif source == "anthropic":
            provider_model = config.anthropic_model
        elif source == "openai_compatible":
            provider_model = config.openai_compatible_model

        print(
            f"[{scenario_index}/{total}] Running {scenario_id} via {mode}/{source}/{transport}..."
        )
        report = await run_scenario(
            scenario_id=scenario_id,
            mode=mode,
            source=source,
            provider_model=provider_model,
            mcp_transport=transport,
        )
        passed += 1
        print(
            f"[{scenario_index}/{total}] Passed {scenario_id} in {report.duration_ms}ms "
            f"({mode}/{source}/{transport})."
        )
    print(
        f"Suite '{name}' completed: {passed} passed, {skipped} skipped, {len(warnings)} warning(s)."
    )
    print(f"Testbed reports written to: {config.reports_dir}")
    return warnings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=sorted(SUITES))
    args = parser.parse_args()
    warnings = asyncio.run(run_suite(args.suite))
    if warnings:
        print("Warnings:")
        for warning in warnings:
            print(f"  - {warning}")


if __name__ == "__main__":
    main()
