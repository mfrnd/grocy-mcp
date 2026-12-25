# AGENTS.md

Instructions for coding agents working in this repository: Claude Code, Codex, Kiro, GitHub Copilot
and others. This is the single source; `CLAUDE.md` only imports it, for agents that read that file
and not this one.

## Project Overview

**grocy-mcp-ng** is an MCP (Model Context Protocol) server and CLI for controlling [Grocy](https://grocy.info/), a self-hosted pantry/household management system. Its MCP tools cover stock management, shopping lists, recipes, chores, locations, tasks, meal planning and entity CRUD, usable by AI agents via stdio/HTTP transport or directly via CLI.

This repository is the fork `mfrnd/grocy-mcp-ng`, named `mfrnd/grocy-mcp` before 0.3.0. It is
published on PyPI as `grocy-mcp-ng`, since `grocy-mcp` there is the original project's, and as the
container image `ghcr.io/mfrnd/grocy-mcp-ng`. The commands, the import name `grocy_mcp` and the
config folder keep the original's names.

## Tech Stack

- **Language**: Python 3.12 to 3.15
- **MCP Framework**: FastMCP (>=4.2.9)
- **HTTP Client**: httpx (async)
- **CLI Framework**: Typer
- **Data Validation**: Pydantic v2
- **Build System**: Hatchling
- **Test Framework**: pytest + pytest-asyncio + respx (HTTP mocking)
- **Linter/Formatter**: Ruff
- **Type checker**: mypy (`[tool.mypy]` in pyproject.toml; checks src, tests, testbed and tools)

## Repository Structure

Read the tree itself for what exists; this is only where things go.

- `src/grocy_mcp/client.py`: async HTTP client wrapping the Grocy REST API
- `src/grocy_mcp/config.py`: config resolution (CLI args > env vars > TOML file)
- `src/grocy_mcp/workflow_models.py`: Pydantic models of what the `workflow_*` tools take and return
- `src/grocy_mcp/exceptions.py`: typed exception hierarchy (`GrocyError` base)
- `src/grocy_mcp/core/`: business logic, transport-independent, one module per Grocy area
- `src/grocy_mcp/mcp/server.py`: the FastMCP server and its tools
- `src/grocy_mcp/cli/app.py`: the Typer CLI with its command groups
- `tests/`: `test_<module>.py` per module, shared fixtures in `conftest.py`
- `tools/`: scripts for the `codeql` workflow and the gate's lint (what is uploaded to code
  scanning, its verdict, the review and the lint of suppression comments), tested in `tests/tools/`
- `testbed/`: end-to-end workflow validation against a disposable Grocy (see `testbed/README.md`)
- `docs/`: user documentation the README links to (usage, workflows and their JSON contracts,
  container image, troubleshooting)

## Common Commands

```bash
# Install in development mode (exactly the tree in uv.lock)
uv sync --locked --extra dev

# The checks to run before pushing: lint, format, types, suppression comments, tests
uv run --locked ruff check src tests tools testbed
uv run --locked ruff format --check src tests tools testbed
uv run --locked mypy
uv run --locked python tools/suppressions.py
uv run --locked pytest -n 8

# Apply the formatter
uv run --locked ruff format src tests tools testbed

# Run a specific test file
uv run --locked pytest tests/test_stock.py -v

# Run MCP server (stdio transport, for Claude Desktop/Code)
uv run --locked grocy-mcp --transport stdio

# Run MCP server (HTTP transport; each caller sends its own Grocy key as a Bearer token)
uv run --locked grocy-mcp --transport streamable-http --auth passthrough --host 127.0.0.1 --port 8000

# Run CLI
uv run --locked grocy stock overview
uv run --locked grocy shopping-list view
```

CI's `gate` workflow runs these checks plus the deterministic testbed suite and the integration
tests (which need Docker), `uv build`, and a build and smoke test of the container image. After
changing a dependency in `pyproject.toml`, run `uv run --frozen --only-group ci uv lock` in the
same commit: it updates `uv.lock` with the uv that `uv.lock` pins, as CI runs it; another uv may
rewrite the lock's format besides the change.

## Architecture

**Dual interface, shared core logic:**

1. **`core/`** — Shared business logic modules. Each function takes a `GrocyClient` and usually returns formatted human-readable text for both CLI and MCP use. Some CLI `--json` paths call the client layer directly or compose structured data in the CLI; a command without one prints its text as `{"result": ...}`.
2. **`mcp/server.py`** — FastMCP tool definitions that call into `core/` modules. Each tool creates a `GrocyClient` from config, calls core logic, and formats the response as a string.
3. **`cli/app.py`** — Typer commands that call into `core/` modules. Same pattern: create client, call core, print output.
4. **`client.py`** — Async HTTP wrapper over the Grocy REST API with retry logic and error mapping.

**Principles:** one implementation for both interfaces; names instead of raw IDs where practical;
structured JSON contracts for preview/apply workflows ([docs/workflows.md](./docs/workflows.md));
read-only views before risky mutations in a new area; model interpretation (images, OCR, prompts)
stays outside this repository.

**Name resolution** (`core/resolve.py`): an ASCII-digit string is an ID; otherwise only an exact
name resolves, compared after Unicode NFC, case folding and collapsing spaces. Any other name
raises `GrocyResolveError` with the closest candidates, ranked as `discover_candidates` ranks
them (exact, prefix, word start, substring, close spelling); no tool acts on a guess. The
CLI's `--best-match` takes the one candidate that holds the name as whole words or is the name
with a typo, and says so on stderr; a product merge, which cannot be undone, ignores it. An MCP
parameter or workflow field that takes a name or ID is typed `NameOrId` (`core/utils.py`), so an ID
sent as a JSON number counts as its digits. An MCP parameter that takes a JSON object or array is
typed `JsonObject` or `JsonArray` (`mcp/server.py`), so it is taken as such or as a string of JSON.
Areas Grocy covers that have no first-class tools are reached through the generic entity tools.

**Config resolution order** (highest priority first):
1. CLI arguments / function parameters
2. Environment variables (`GROCY_URL`, `GROCY_API_KEY`)
3. TOML config file (`~/.config/grocy-mcp/config.toml`)

## Key Conventions

### Code Style
- **Line length**: 100 characters
- **Target Python version**: 3.12, the oldest supported one; the tests also run on 3.13, 3.14
  and 3.15
- **Type annotations**: Used throughout; use `str | None` union syntax (not `Optional`)
- **Imports**: Use `from __future__ import annotations`
- **Naming**: snake_case for functions/variables, PascalCase for classes
- **Docstrings**: Google-style on all public functions

### Naming Patterns
- **One name per action**: a CLI command, its MCP tool and its core function share one name,
  singular and noun first: `grocy recipe list`, the tool `recipe_list`, the core function
  `recipe_list` (`recipe_list_data` where it returns data rather than text). Parameters take the
  same names on both sides, Grocy's field name where there is one (`min_stock_amount`,
  `start_date`); a CLI option given several times is the singular of its MCP list (`--field`,
  `fields`)
- **MCP tools**: registered with `@tool(EFFECT)`, which names the tool after its function without
  the `_tool` suffix (`recipe_list_tool` is the tool `recipe_list`) and puts it in the toolset its
  name starts with, or in `core` for `discover_` and `system_`; `@tool(ADDITIVE, "shopping-list")`
  offers it in a further toolset too. `EFFECT` says what the tool does to Grocy and reaches clients
  as its MCP annotations: `READ_ONLY` changes nothing, `ADDITIVE` only adds, `IDEMPOTENT`
  overwrites or deletes so that a repeat changes nothing more, `DESTRUCTIVE` takes away or
  overwrites again on each call (consume, transfer, edit a stock entry, execute a chore, which
  may consume stock), and `READ_ONLY_OPEN_WORLD` changes nothing but has Grocy ask a service on
  the internet (the external barcode lookup). Grocy decides what an endpoint does:
  `GET /calendar/ical/sharing-link` creates a key, so classify by what Grocy writes, not by the
  HTTP method
- **CLI commands**: one Typer group per toolset, the function of a command named `cmd_` and its
  tool's name (`cmd_recipe_list`); `server.py` and `cli/app.py` have the same sections in the same
  order
- **Help texts**: a command's help says what its tool's description says, its summary and each
  parameter's `Args` entry, so a change to one is made to the other. A parameter named in the text
  is marked `` `from_location` `` in the tool and spelt `--from-location` (an argument `NEW_AMOUNT`)
  in the CLI. They differ only where the interfaces do: a repeatable option, an on/off pair such as
  `--open/--no-open`, a CLI default of its own, the quotes a shell needs around JSON, and advice to
  an agent about asking the user;
  `tests/test_help_texts.py` compares them and lists what may differ, with the reason

### Error Handling
- Custom exception hierarchy rooted at `GrocyError` in `exceptions.py`
- Subtypes: `GrocyAuthError`, `GrocyValidationError`, `GrocyNotFoundError`, `GrocyServerError`, `GrocyResolveError`, `GrocyConfigError`, `GrocyVersionError`
- `@tool` passes a `GrocyError` on as FastMCP's `ToolError` with the same text, which logs one line;
  any other exception counts as a bug and logs its traceback, so raise a `GrocyError` to refuse
- A tool that needs a newer Grocy than the oldest supported one (`docs/compatibility.md`) calls
  `client.require_version("X.Y.Z", "Doing this")` before that endpoint and names the minimum in
  its description ("requires Grocy X.Y.Z or newer")
- Client uses `async with GrocyClient(...)` context manager for cleanup

### Testing
- All I/O is async — tests use `pytest-asyncio` with `asyncio_mode = "auto"`
- HTTP calls mocked with `respx` — no real Grocy instance needed, except for
  `tests/test_integration.py`: it runs the core functions against the testbed's Grocy, checks the
  state that leaves, and runs only with `-m live` (`testbed/README.md`). A tool that relies on
  something Grocy does by itself gets a test there, as a mock only repeats what its author
  believes
- Fixtures in `conftest.py`: `base_url`, `api_key`, `mock_api`
- Tests are in `tests/test_{module}.py`; a new core module gets one
- Test behaviour, or two places an ordinary change can make disagree; no test that only repeats a
  settled setting of a workflow, the `Dockerfile` or `pyproject.toml`, or a document's wording,
  and none that only checks an argument reaches a mock unchanged, a mock's answer comes back, a
  message's wording, or a table in the code. Two adjacent arguments of one type are the
  exception: mypy does not see them swapped

### Models
- In `src`, Pydantic models are only for the JSON of the `workflow_*` tools (`workflow_models.py`),
  and forbid extra fields, so that a misspelt field is refused instead of ignored
- What Grocy answers stays a plain `dict`: it may gain fields with any version

## Pull Requests

[CONTRIBUTING.md](./CONTRIBUTING.md#pull-requests) has the rules in full. In short:

- **Target**: a pull request goes to `main` of `mfrnd/grocy-mcp-ng`, never to the repository this
  one was forked from, which GitHub and `gh` offer as the target:
  `gh pr create --repo mfrnd/grocy-mcp-ng --base main`. Never open, comment on or push to anything
  in another fork.
- **One at a time**: open the next pull request when the one before it is merged, on a branch
  rebased onto the new `main`. No pull request targets another one's branch.
- **Complete**: a pull request also changes every test, document, comment, setting and changelog
  entry that it makes untrue. Search the whole repository for each claim the change touches.
- **Checks**: every change reaches `main` through a pull request whose `gate passed` check is
  green. Run the checks above before pushing.
- **Code scanning**: the `code scanning passed` check of the `codeql` workflow fails on any CodeQL
  finding that nothing suppresses. Fix a finding, or suppress it with a comment of its own
  directly above its line, `# codeql[py/rule-id] reason`; a suppression in a pull request gets a
  review thread to resolve. A finding in a workflow cannot be suppressed and is fixed.
  [CONTRIBUTING.md](./CONTRIBUTING.md#code-scanning) has the details.
- **Merging**: with a merge commit, on a branch rebased onto `main` (`git rebase main`, then
  force-push). Never squash, never use "Update branch", and leave the merging to the maintainer.
- **Changelog**: add a `CHANGELOG.md` entry under `Unreleased`, at the end of its section (a change
  to something new since the last release updates its entry instead; a fix of released behaviour
  goes under `Fixed`), and fill in the pull request template.
- **Commits**: one logical change each, passing the checks on its own. Subject in the imperative,
  at most 72 characters; body wrapped at 72, saying what and why; plain ASCII punctuation; file
  names, commands and identifiers in backticks. Do not address the reader ("you", "your") in commit
  messages, documentation or pull request descriptions. Commit with the identity the clone is
  configured with, and do not change it.
- **Work from other forks**: adopt a change as a new commit, never as a merge or an unchanged
  cherry-pick. End it with `Co-authored-by: Name <ID+login@users.noreply.github.com>` for the
  original author, name the original in the message in plain words ("Adopted from commit
  `<full id>` in owner/repo by Name") and say what was changed against it. Write the message here
  and copy nothing from the original that acts on a repository: no `#123`, no closing keyword such
  as "Fixes", no URL of an issue, a pull request or a commit.
- **No notifications**: never write an at-mention or an `owner/repo#123` reference in a commit
  message, a pull request or a comment: both notify people. Credit the authors of other forks in
  plain text.
- **Tags and releases**: never push with `--tags`; every `v*` tag that reaches the repository
  publishes a release, the image and the package on PyPI. A release is the maintainer's step,
  described in `RELEASING.md`. Only `release.yml` publishes to PyPI, through Trusted Publishing; do
  not add another way to publish or an API token.

## Entry Points

Defined in `pyproject.toml`:
- `grocy-mcp` → `grocy_mcp.mcp.server:main` (MCP server)
- `grocy` → `grocy_mcp.cli.app:main` (CLI)

## Dependencies

**Runtime**: fastmcp, httpx, typer, pydantic, platformdirs, tzdata, markdownify, markdown-it-py
**Dev**: pytest, pytest-asyncio, pytest-xdist, respx, dulwich, ruff, mypy, tree-sitter,
tree-sitter-python
