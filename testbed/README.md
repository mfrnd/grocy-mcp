# Testbed

The `testbed/` layer validates real Grocy workflows end to end against a disposable demo Grocy instance.

It covers both intended integration paths:

- MCP for chat-native LLM clients
- CLI JSON mode for agent systems such as OpenClaw

## What it does

- starts a disposable Grocy instance with Docker Compose
- seeds a deterministic demo household from `testbed/seed/demo_profile.json`
- gives the demo Grocy a fixed API key, so the real `grocy` CLI and `grocy-mcp` server reach it
  directly, through Grocy's own API key check, without external secrets
- runs fixture-driven scenarios in PR mode
- lets the integration tests run the core functions against that Grocy
- supports provider-backed runs, started by hand, for OpenAI, Anthropic, and OpenAI-compatible endpoints

## Quick start

From the repo root:

```bash
uv run --locked python -m testbed.seed.reset_demo_env
uv run --locked python -m testbed.runners.run_suite pr
```

Run a single scenario:

```bash
uv run --locked python -m testbed.runners.run_scenario receipt-stock-basic --mode cli --source golden
uv run --locked python -m testbed.runners.run_scenario receipt-stock-basic --mode mcp --source golden
```

Run the [integration tests](#integration-tests), once either of the first two commands has run:

```bash
uv run --locked pytest tests/test_integration.py -m live -v
```

Run the provider-backed `nightly` suite by hand once provider credentials are configured (no workflow runs it on a schedule):

```bash
export OPENAI_API_KEY=...
export TESTBED_OPENAI_MODEL=...
export ANTHROPIC_API_KEY=...
export TESTBED_ANTHROPIC_MODEL=...
uv run --locked python -m testbed.runners.run_suite nightly
```

## Environment variables

- `TESTBED_NAME`
  Default: unset, so the Compose project is `testbed` and its container `grocy-mcp-testbed`. Set, it
  names both. A run first takes down the container of its project, also one that another checkout
  or worktree started: give each its own name and its own `TESTBED_PORT`, such as
  `TESTBED_NAME=testbed-two TESTBED_PORT=9284`.
- `TESTBED_PORT`
  Default: `9283`, the port of the demo Grocy on this computer
- `TESTBED_GROCY_BASE_URL`
  Default: `http://127.0.0.1:` and `TESTBED_PORT`
- `TESTBED_GROCY_API_KEY`
  Default: `testbed-demo-key`. The testbed writes it into the demo Grocy it manages; against a
  Grocy it does not manage (`TESTBED_MANAGE_ENV` off), it is a key of that Grocy.
- `TESTBED_GROCY_CLI`
  Default: `grocy`
- `TESTBED_GROCY_MCP_BIN`
  Default: `grocy-mcp`
- `TESTBED_MANAGE_ENV`
  Default: enabled
- `TESTBED_GROCY_IMAGE`
  Default: unset, so the Grocy of `compose.yaml` runs. Set, it names another Grocy image to run
  instead; the gate sets it to the oldest supported Grocy for its second testbed run.

Provider-backed runs:

- `OPENAI_API_KEY`
- `TESTBED_OPENAI_MODEL`
- `ANTHROPIC_API_KEY`
- `TESTBED_ANTHROPIC_MODEL`
- `TESTBED_OPENAI_COMPAT_BASE_URL`
- `TESTBED_OPENAI_COMPAT_API_KEY`
- `TESTBED_OPENAI_COMPAT_MODEL`

## Scenario artifacts

- `fixtures/`
  Frozen assets such as receipts, pantry illustrations, and recipe HTML snapshots
- `scenarios/*.json`
  Scenario manifests
- `scenarios/golden-items/`
  Expected normalized extraction JSON used in deterministic runs
- `scenarios/confirmations/`
  Explicit ambiguity-resolution decisions
- `scenarios/expected/`
  Expected final Grocy state assertions
- `prompts/`
  Provider-neutral extraction prompts

## How it works

**The boundary it tests.** External models do the receipt parsing, pantry interpretation and
recipe extraction; grocy-mcp-ng does the matching, preview/apply and the changes to Grocy. The
scenarios check that handoff through the normalized workflow schema of
[docs/workflows.md](../docs/workflows.md).

**Demo household.** `compose.yaml` defines the stack and `seed/demo_profile.json` is the canonical
household snapshot: quantity units, locations, shopping lists and shopping locations, products
and barcodes, shopping-list entries, recipes, and a few tasks, chores, batteries, equipment items
and meal-plan entries. `reset_demo_env` stops the stack, wipes the data in `testbed/runtime/`,
starts Grocy fresh, seeds the household and keeps a copy of the database, `runtime/seeded.db`. So
does a suite when it starts; before each further scenario it only copies that database back, which
Grocy needs no restart for, as it opens the database anew for every request.

**Scenarios.** Each manifest in `scenarios/*.json` names the task type (`receipt_stock`,
`pantry_audit`, `recipe_url_shopping`, `meal_plan_shopping` or `recipe_shopping`), the input asset,
the golden normalized items, the confirmation file, the expected outcome, and the modes and
extraction sources it supports. Ambiguous matches never apply automatically, unmatched items never
disappear silently, and a mutating scenario is fully explicit before its apply step.

**Execution.** CLI mode runs real `grocy --json ...` subprocesses. MCP mode calls the FastMCP tools
in process, and also through a real `grocy-mcp --transport stdio` subprocess via `fastmcp.client`:
once in the `pr` suite, which so checks the server's key check at start against a real Grocy, and
for the provider-backed runs of the `nightly` and `release` suites. Every final assertion reads
the Grocy state through `GrocyClient`, never the commands' text output.

**Recipe URL scenarios** add confirmed items to a shopping list one at a time. Once a
shopping-list preview/apply pair exists in the workflow tools, they move to the same contract
style as receipt-to-stock.

## Integration tests

`tests/test_integration.py` calls the core functions directly, without the CLI or MCP, and checks
what Grocy then holds. The tests are for behaviour of Grocy itself that a tool relies on or warns
about, such as what the undo of a transfer leaves. Their marker `live` keeps them out of a normal
`pytest` run. They share one Grocy, so they run one after another, without `-n`. The gate runs them
after the `pr` suite, on the same Grocy.

They write, so they work with the testbed's Grocy only. Each test copies the seeded database back,
writes a random API key into that file and uses this key alone: a Grocy at
`TESTBED_GROCY_BASE_URL` that runs on any other database refuses the key, and the test fails
before it has changed anything.

## Notes

- The disposable testbed does not depend on a real long-lived Grocy API key. Once the demo Grocy
  has created its database, the testbed writes `TESTBED_GROCY_API_KEY` into its `api_keys`
  table, as the row Grocy itself writes for a new key. Before seeding or running anything, a
  suite checks that Grocy accepts that key and refuses any other, also against a Grocy it does
  not manage. The seeding, the CLI, the MCP server and the state assertions all use the key
  against Grocy directly.
- PR mode is deterministic only.
- The `nightly` and `release` suites, run by hand, add provider-backed extraction runs on top of the same seeded Grocy state and scenario manifests.

