# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Agent instructions in AGENTS.md**: the instructions for coding agents moved from `CLAUDE.md`
  to `AGENTS.md`, which Codex, Kiro, GitHub Copilot and others read. `CLAUDE.md` now only imports
  it for Claude Code. Both files were listed in `.gitignore`, which would have hidden a new
  `AGENTS.md` from `git add`; that entry is gone. `AGENTS.md` also gives the pull request rules in
  short, and points to the tree where it used to repeat tool counts and a file list.
- **Code scanning**: CodeQL runs the `security-and-quality` queries on the Python code and the
  GitHub Actions workflows for every pull request, every push to `main` and weekly
- **Container image**: a `Dockerfile` and a workflow that build and publish a multi-architecture
  (`linux/amd64`, `linux/arm64`) image to `ghcr.io/<owner>/grocy-mcp` on pushes to `main` (tags
  `latest` and `sha-<commit>`) and on `v*` tags (`X.Y.Z`, `X.Y`); pull requests only build and
  smoke-test it. The image runs the server over streamable HTTP on port 8000 as a non-root user.
- **Product creation**: `product_create_tool` creates a complete product in one call (name, stock
  unit and default location by name or ID and checked to exist, optional group, best-before days,
  minimum stock and userfields) and returns near-duplicate candidates instead of creating unless
  `force` is set
- **Shopping list notes**: `shopping_list_add_tool` (and `grocy shopping add`) accepts a note-only
  line without a product and an optional `skip_if_present` that does nothing when the product or
  identical note is already listed; the shopping list view shows note-only lines
- **Batch stock actions**: `workflow_stock_apply_tool` (and `grocy workflow stock-apply`) applies a
  mixed list of consume, open, inventory and transfer actions in order; a failing action does not
  abort the others and every action gets its own result
- **Usage summary**: `stock_usage_stats_tool(product, days=90)` returns purchases (count, amount,
  dates, spend, average price), consumes (spoiled kept apart), opens, average daily use, median and
  last gap in days between events, days since the last movement and current stock
- **Finding products by userfield content**: `stock_search_tool` takes `include_userfields` (matches
  userfield text incl. URL-decoded store links and says which field matched);
  `products_list_tool` takes `userfields_match` (comma-separated token, whitespace trimmed) and
  `userfields_contains` (substring)
- **Correcting stock**: `stock_entries_tool` lists a product's entries with entry IDs,
  `stock_entry_edit_tool` changes amount, dates, price, location or opened state of one entry, and
  `stock_undo_tool` reverses a booking (the ID shown in `stock_journal_tool`)
- `stock_consume_tool` (and `grocy stock consume`) takes optional `from_location` and `spoiled`;
  consuming from a location that holds too little consumes nothing and lists where the stock is
- **Stock by location**: `stock_by_location_tool` lists what is stored where (product name, amount,
  unit; optional location and `freezer_only`); `stock_product_info_tool` shows the locations that
  hold the stock and labels `Location` as the default location; `stock_levels_tool` takes an
  optional `location` filter
- **Price and details when adding stock**: `stock_add_tool` (and `grocy stock add`) and the items of
  `workflow_stock_intake_apply_tool` accept optional `price` (per stock unit), `best_before_date`
  (YYYY-MM-DD) and `location_id`
- `stock_add_tool` / `grocy stock add` and the intake apply items also accept `purchased_date` and
  `shopping_location_id`; `stock_add_tool` accepts a location by name or ID via `location`
- **Bulk product read**: `products_list_tool` returns every product with its `userfields` in one
  request, with optional `fields` (e.g. `userfields.bilkatogo_ids`) and `userfields_set` filters
- **Stock levels**: `stock_levels_tool` lists all active products including those at 0 stock, with
  stock unit and default location, filterable by product group or `high_churn`
- `stock_product_info_tool` now also returns stock unit, location, and unopened/opened amounts
- **Security policy**: `SECURITY.md` says where a vulnerability is reported (in private, through
  GitHub's vulnerability reporting for this repository), which versions get fixes, and what is
  already known. The "New issue" page links to it
- **Line endings**: `.gitattributes` stores and checks out every text file with LF on every
  platform, and `.editorconfig` gives editors the same defaults (UTF-8, LF, final newline,
  indentation)

### Changed

- `stock_inventory_tool` (and the `inventory` batch action) names the locations that lost stock on a
  decrease and explains how Grocy picks units (opened first, then earliest best-before, then
  earliest purchase date, regardless of location); the tool description points to
  `stock_consume_tool` with `from_location` for taking from a specific location
- The descriptions of `stock_entries_tool`, `stock_entry_edit_tool` and `stock_undo_tool`, and a new
  README example, say that stock entry IDs are not stable (transfers, inventory, opening, undo and
  edits can replace or split entries) and that entries should be listed again before editing
- `stock_journal_tool` lists bookings made in the same second newest-first (ties are broken by
  booking ID, which also keeps the newest 50 when many share a second) and marks spoiled consumes
  with `(spoiled)`
- Amounts in `stock_levels_tool`, `stock_overview_tool`, `stock_product_info_tool` and
  `entity_list_tool stock_current_locations` are rounded to 6 decimals (no more
  `1.0000000000000007`); overview and current-locations rows that round to zero are hidden with a
  "(N zero-amount rows hidden)" line
- `stock_inventory_tool` (and `grocy stock inventory --opened-amount`) takes an optional
  `opened_amount` and always reports the resulting unopened/opened split; Grocy removes opened
  units first on a decrease, so missing opened units are opened afterwards (Grocy cannot un-open)
- `entity_create_tool` / `entity_update_tool` / `entity_delete_tool` reject read-only views such as
  `stock` up front, pointing to the `stock_*` tools, and the entity tool descriptions list which
  entities are read-only
- `stock_transfer_tool` (and `grocy stock transfer --from-location`) takes an optional
  `from_location`; without it the single location holding stock is used, and stock spread over
  several locations returns an error asking for `from_location` (previously every call failed with
  "A transfer from location is required")
- `workflow_shopping_reconcile_apply_tool` accepts (and ignores) `previous_amount`, so actions from
  the preview can be passed straight through
- `stock_journal_tool` rounds amounts and hides entries that round to zero (float residue such as
  2.2e-16 from opening or transferring), noting how many were hidden
- `stock_levels_tool` rows include `amount_aggregated` (own stock plus child products) so parent
  products with stocked children are not reported as out of stock
- `entity_create_tool` and `entity_update_tool` translate Grocy constraint errors (missing required
  field, duplicate, unknown ID) into short messages instead of returning raw SQL errors
- `stock_open_tool` returns a clear message (product, unopened and opened amounts) instead of a raw
  API error when there is not enough unopened stock
- `entity_update_tool` rejects a `userfields` key up front and points to `userfields_set_tool`
- **Development**: dependencies are locked in `uv.lock`. Set up with
  `uv sync --locked --extra dev` and run the tools with `uv run --locked`, so every checkout
  uses the same versions; README, CONTRIBUTING, SUPPORT and AGENTS.md give those commands
- **CI**: the `gate` workflow replaces `ci.yml`. It installs exactly `uv.lock` and runs lint, the
  format check, the tests on every supported Python, the deterministic testbed suite and the build,
  and reports one `gate passed` check, which every merge to `main` requires
- **Container image**: installs exactly the runtime dependency versions pinned in `uv.lock`
  (hash-checked) instead of whatever pip resolved on the day of the build, and the package
  installed in it carries the `LICENSE` file
- **Type checking**: mypy (a dev dependency, configured in `pyproject.toml`) checks `src`,
  `tests` and `testbed` as the gate's `types` job, and the 54 errors it found are fixed. One fix
  changes behaviour: a stock row without `product_id` now raises `KeyError` instead of being
  summed under the key `None`
- **Installation**: this fork is installed from its repository
  (`uv tool install git+https://github.com/mfrnd/grocy-mcp`) or run as the container image
  `ghcr.io/mfrnd/grocy-mcp`. It is not published to PyPI; the `grocy-mcp` package there is the
  original project's. The README names the original project and the forks whose work is adopted
  here
- **Documentation**: the README warns that the HTTP transport has no authentication, so whoever
  reaches the port can use every tool with the server's Grocy API key. Its example for a local
  HTTP server binds `127.0.0.1`, and the container section says to keep the port unpublished behind
  a reverse proxy that authenticates
- **Dependency updates**: Dependabot proposes one grouped pull request a week per ecosystem for
  `uv.lock` (lock file only), the commit-pinned actions and the Dockerfile's images (the python
  base and the uv it builds with); a version update waits until the release is seven days old.
  `docker.yml`'s actions are pinned by commit. `ruff` and `mypy` are given as ranges in
  `pyproject.toml` like every other dependency, so the lock holds their versions and those updates
  reach them
- **Contributing**: a pull request template, and `CONTRIBUTING.md` gives the rules for landing a
  change: pull requests against this repository's `main`, one at a time and complete, a green
  `gate passed`, merge commits only on a branch rebased onto `main`, the form of commit messages,
  and how work adopted from another fork is committed and credited
- **Python versions**: supported are Python 3.12 to 3.15. Python 3.11 is no longer supported and
  `requires-python` refuses it; 3.14 and 3.15 are new. The gate runs the tests on all four and
  lint, types and the build on 3.12, where they used whatever Python the runner had. uv moves
  from 0.11.21, which does not know Python 3.15, to 0.13.14 in the gate and in the image build
- **Container image**: runs Python 3.15 (was 3.12), with the base image pinned by digest, and
  the gate runs the testbed on that same version. Dependabot proposes new builds of the base but
  no Python newer than the supported range
- **Code scanning**: the `codeql` workflow now reports one `code scanning passed` check, which
  fails on any CodeQL finding that nothing suppresses, anywhere in the code. A finding is fixed,
  or suppressed where it is with `# codeql[py/rule-id] reason`; `tools/suppressions.py`, which
  the gate's `lint` job runs, refuses every other spelling. A pull request that adds, changes or
  removes a suppression gets a review thread and a summary comment from the workflow, and on
  `main` the Security tab lists every suppression as a dismissed alert with its reason. The
  scripts are in `tools/`, adopted from mfrnd/KeePassGate without its C# support; ruff, mypy and
  pytest cover `tools` and `tests/tools`, and `tree-sitter` and `tree-sitter-python` are new dev
  dependencies. `CONTRIBUTING.md` has the rules under "Code scanning"
- **Version**: set in one place, `pyproject.toml`. The unused `grocy_mcp.__version__`, a second
  copy to keep in step by hand, is removed; `importlib.metadata.version("grocy-mcp")` gives the
  installed version. A release sets it with `uv version`, and `SUPPORT.md` states the versioning
  rule: while the version is `0.x.y`, a breaking change raises the minor version
- **Gate**: builds the container image for both architectures and smoke-tests it on every pull
  request, as an `image` job that `gate passed` needs; before, only pull requests touching the
  image's files built it, in a check a merge did not wait for. The `Container image` workflow
  now runs only where it publishes, and both use `.github/scripts/smoke-image.sh`
- **uv in CI and in the image build**: both take their uv version from `uv.lock`, where `uv` is
  locked as the `ci` dependency group, instead of a `UV_VERSION` set by hand in each workflow and
  a second pin in the `Dockerfile`. Dependabot moves it with the rest of the lock, after its
  cooldown. The uv image in the `Dockerfile` is now a fixed bootstrap that only installs the
  locked uv
- **README**: rewritten around what a first-time reader needs: what the project is, the
  requirements, install, configure, and the three ways to use it (MCP client, CLI, container).
  The reference material moved to pages under `docs/`: usage examples, workflows, container
  image, troubleshooting. The tool count is corrected to about 100
- **Docs**: the README, `CONTRIBUTING.md` and the issue templates no longer address the reader
  directly, as the commit rules already ask of new text
- **License**: the copyright notice gains a second line, "grocy-mcp contributors", below the
  original author's, which is unchanged. The package metadata names "grocy-mcp contributors" as
  its authors
- **Testbed**: the demo Grocy image comes from `ghcr.io/linuxserver/grocy` directly, pinned by
  digest, instead of through the `lscr.io` redirect, whose extra hop timed out twice at the full
  hour; Dependabot proposes new digests. The gate pulls it in a step of its own, so a registry
  problem fails there with Docker's output. A failing `docker compose up` or `restart` reports
  Docker's last lines of output instead of only an exit status
- **Testbed**: the testbed gives the demo Grocy a real API key, written into its database, and
  the seeding, the CLI and the MCP server use it against Grocy directly. Before, the seeding
  logged in through Grocy's web login page, and a local auth proxy on port 9284 swapped the key
  for that web session, so Grocy's API key check was never exercised; the login broke on the
  changed login page of Grocy 4.7.0. Before seeding or running anything, a suite checks that
  Grocy accepts the key and that a wrong key raises `GrocyAuthError`. `TESTBED_GROCY_API_KEY`
  replaces `TESTBED_PROXY_URL`, `TESTBED_PROXY_API_KEY`, `TESTBED_GROCY_ADMIN_USER` and
  `TESTBED_GROCY_ADMIN_PASSWORD`. The demo Grocy is 4.7.0
- **Build**: the image and the gate build the wheel with the hatchling `uv.lock` pins, by
  version and hash, through a `build` dependency group that Dependabot moves with the rest of the
  lock. Before, the build backend was the one item of the image build fetched unpinned

### Removed

- The scheduled provider-backed testbed workflow and the PyPI release workflow. The `nightly` and
  `release` testbed suites remain and can be run by hand. A release is now a `vX.Y.Z` tag on
  `main`, which publishes the versioned image tags; `SUPPORT.md` lists the steps.
- **`docs/specs/`**: the dated design, plan and status files are removed. Their content that still
  holds moved where it is kept current: the workflow contract rules and the matching policy to
  `docs/workflows.md`, which `SUPPORT.md` now names as the definition of the stable contracts;
  how the testbed works to `testbed/README.md`; the design principles and name resolution to
  `AGENTS.md`. The rest (a first design and its plan, a Home Assistant add-on that is not part of
  this repository, an implementation status with outdated counts) was superseded. The files stay
  in the git history

### Added (earlier)

- **Userfields tool**: `userfields_set_tool` to write Grocy custom userfield values via
  `PUT /api/userfields/{entity}/{objectId}`, since the generic `/objects` endpoint rejects
  userfield keys
- **Testbed layer**: in-repo `testbed/` package for deterministic and provider-backed end-to-end Grocy workflow validation
- **Demo environment tooling**: disposable Grocy Compose stack, seed profile, reset/bootstrap scripts, and local auth shim for CLI/MCP validation
- **Scenario assets**: frozen receipt, pantry, and recipe fixtures with golden normalized JSON, confirmation files, and expected outcome assertions
- **Automation**: CI hooks for the deterministic PR suites; the model-backed suites are started by hand
  (the scheduled workflow and the release workflow were removed, see Removed)

## [0.2.0] - 2026-04-01

### Added

- **Workflow contracts**: stable preview/apply JSON schemas for chat- and vision-driven Grocy workflows
- **Workflow tools**: product-match preview, stock-intake preview/apply, and shopping-reconcile preview/apply in both MCP and CLI surfaces
- **Workflow design docs**: new current design doc describing the two-layer architecture and no-raw-image boundary
- **Catalog surface**: first-class metadata access for shopping lists, shopping locations, quantity units, quantity-unit conversions, product groups, task categories, meal-plan sections, products-last-purchased, and products-average-price
- **Batteries**: list/details, due and overdue views, charge-cycle history, charge and undo-cycle actions, plus create/update flows
- **Equipment**: list/details/create/update with linked battery visibility
- **Calendar helpers**: combined planning summary, iCal export, and sharing-link access
- **Files**: scoped file-group download/upload/delete helpers for Grocy-managed files
- **Print helpers**: stock-entry, product, recipe, chore, battery, and shopping-list thermal print triggers
- **Discovery helpers**: candidate search, entity description, and field discovery for safer generic CRUD usage
- **Support policy**: release checklist and compatibility guidance in `SUPPORT.md`
- **Locations**: list and create storage locations (with freezer flag)
- **Stock journal**: view recent stock transaction history, optionally filtered by product
- **Tasks**: list, create, complete, and delete tasks (separate from chores)
- **Meal plan**: list, add, and remove meal plan entries; `meal-plan shopping` workflow
  to add missing ingredients for all planned recipes to the shopping list
- **Recipe editing**: update recipe name/description, add/remove ingredients by product name
- **Recipe create by name**: create recipes with ingredients specified by product name
  instead of numeric IDs
- **Recipe consume preview**: dry-run showing what stock would be deducted with OK/SHORT status
- **Shopping list ergonomics**: `set-amount` and `set-note` commands for quick edits
  without raw JSON
- **`--json` flag**: global CLI option for machine-readable JSON output on all list/view commands
- **`--url` / `--api-key` flags**: top-level CLI config overrides
- **Short option flags**: `-l`, `-a`, `-n`, `-d`, `-i`, `-r` across relevant commands
- **JSON validation**: clear error messages for malformed JSON arguments (exit code 2)
- **Entity tool split**: `entity_manage_tool` split into `entity_create_tool`,
  `entity_update_tool`, `entity_delete_tool` for safer agent use
- **GitHub Actions CI**: lint, test (Python 3.11/3.12/3.13), and build verification
- **Integration test support**: opt-in tests gated on `GROCY_URL` + `GROCY_API_KEY`

### Changed

- Roadmap rewritten as a checkpoint ledger with Track A/B/C execution slices and merge gates
- Roadmap completed through CP16 with a finished coverage matrix
- README updated to document workflow contracts, external LLM/image handoff, new CLI groups, and richer examples
- Current design and implementation docs rewritten as the authoritative source of truth
- MCP tool descriptions rewritten for AI agent readability with examples and cross-references
- Output formatting standardized: consistent empty states, quoted names, bracket IDs, em-dash separators
- Removed unused `client.search_products()` and `client.update_recipe()` methods
- Replaced `Optional[]` with `str | None` union syntax throughout CLI

## [0.1.1] - 2026-03-31

### Fixed

- Shopping list add now forwards `list_id` and `note` to client
- Chore execution now forwards `done_by` to client
- Removed unused `--json` CLI flag that was advertised but not implemented
- CLI tests rewritten to avoid unawaited coroutine warnings
- Unused imports removed

### Changed

- README and design docs aligned with current implementation

## [0.1.0] - 2026-03-31

### Added

- Initial release with 30 MCP tools and full CLI
- Stock management: overview, expiring, add, consume, transfer, inventory, open, search, barcode
- Shopping list: view, add, update, remove, clear, add-missing
- Recipes: list, details, fulfillment, consume, add-to-shopping, create
- Chores: list, overdue, execute, undo, create
- System: info, entity list, entity manage (create/update/delete)
- Name-to-ID resolution for products, recipes, chores, and locations
- Async HTTP client with retry logic for transient errors
- Configuration from CLI args, environment variables, or TOML file
- stdio and streamable-http MCP transports
