# Support Policy

`grocy-mcp` is moving toward a stable `1.0` surface. This file defines what is treated as compatibility-sensitive and what may still evolve.

## Stability Promise

The following surfaces should be treated as compatibility-sensitive:

- MCP tool names
- CLI command names
- the workflow JSON contracts documented in [docs/workflows.md](./docs/workflows.md)
- documented catalog, calendar, file, print, and discovery command/tool behaviors

For these surfaces:

- additive changes are preferred over breaking renames
- behavior changes should be documented in `CHANGELOG.md`
- any future breaking change should come with a migration note

## Versioning

Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). While the version is
`0.x.y`, a breaking change to one of the surfaces above, or to the supported Python or Grocy
versions, raises the minor version (`0.2.0` to `0.3.0`); everything else raises the patch version.

## Runtime Support

Current supported baselines:

- Python `3.12` to `3.15`
- Grocy `v4.4.1+`

The project assumes a Grocy instance with API-key access enabled. The gate runs the testbed on
both ends of the Grocy range: the newest release, which Dependabot moves, and the oldest one
named here, pinned in `gate.yml`. Raising the minimum changes this list, the README's
requirements and that pin together.

## Authoritative Documentation

The code is the source of truth for what is implemented, and `CHANGELOG.md` for what changed.
[docs/workflows.md](./docs/workflows.md) defines the workflow contracts, `AGENTS.md` describes
the architecture, and [testbed/README.md](./testbed/README.md) the testbed.

## Release Checklist

Before cutting a release:

1. Run `uv run --locked pytest -q`
2. Run `uv run --locked ruff check src tests tools testbed`
3. Run `uv run --locked ruff format --check src tests tools testbed`
4. Run `uv run --locked mypy`
5. Run `uv run --locked python tools/suppressions.py`
6. Ensure README, the pages under `docs/` and `AGENTS.md` match the code
7. Ensure any changed workflow JSON contract is reflected in `docs/workflows.md`
8. Update `CHANGELOG.md`
9. Confirm CLI and MCP parity for newly added first-class surfaces

To cut the release:

1. Set the new version with `uv version --bump minor` or `uv version --bump patch`, chosen by the
   rule under [Versioning](#versioning): it changes `pyproject.toml`, the one place the version is
   set, and `uv.lock` with it. Rename `Unreleased` in `CHANGELOG.md` to that version and the date,
   as `## [X.Y.Z] - YYYY-MM-DD`
2. Merge that change to `main` through a pull request
3. Tag the resulting commit on `main` as `vX.Y.Z`, once its `gate` and `Container image` runs are
   green, and push that one tag (`git push origin vX.Y.Z`). `release.yml` then publishes the image
   tags `X.Y.Z` and `X.Y` of `ghcr.io/mfrnd/grocy-mcp-ng` and, last, the package `grocy-mcp-ng` on
   PyPI
4. Watch the run. It refuses a tag that names another version than `pyproject.toml`, a commit
   `main` does not hold or the gate has not passed on, a version without its changelog section and
   a version PyPI holds already, before anything is built. A tag it refused has published nothing:
   delete it, locally and with `git push origin :refs/tags/vX.Y.Z`, and tag the right commit. A
   version on PyPI can never be published again, even after deleting it, so a release found wrong
   is followed by the next patch

Never push tags with `--tags`: a clone that has fetched other forks holds their version tags, and
every `v*` tag that reaches this repository starts a release under that version.

### A rehearsal

Run `release` by hand from the Actions page, on `main`. It builds and checks the package as a
release would and publishes it to TestPyPI under a development version of its own,
`X.Y.Z.dev` and the run's number with its attempt in the last two digits (`0.3.0.dev1201` for run
12). A rehearsal that failed is re-run whole, with "Re-run all jobs", since the version decided by
the first attempt may be taken on TestPyPI already. Rehearse after a change to `release.yml` and
before the first release.

### Once, before the first release

These are settings, not files, so none of them is in the repository; a release fails at the step
that needs one until it is made.

1. **PyPI**: under the account's Publishing, a pending publisher for the project `grocy-mcp-ng`,
   with owner `mfrnd`, repository `grocy-mcp-ng`, workflow `release.yml` and environment `pypi`.
   The first release creates the project. No API token, for the account or the project: one would
   be a second way to publish that passes by the tag and the checks before it
2. **TestPyPI**, which has accounts of its own: the same pending publisher there, with the
   environment `testpypi`
3. **GitHub**, under Settings, Environments: `pypi`, its deployments limited to tags matching `v*`,
   and `testpypi`, limited to the branch `main`. A required reviewer on `pypi` adds one more click
   before anything is published
4. **GitHub**, under Settings, Rules, Rulesets: a ruleset for tags matching `v*` that blocks their
   update and deletion, so that a published tag never moves, and restricts their creation to the
   maintainer
