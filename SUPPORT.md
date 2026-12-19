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
6. Ensure README, the pages under `docs/`, `AGENTS.md`, and the roadmap match the code
7. Ensure any changed workflow JSON contract is reflected in `docs/workflows.md`
8. Update `CHANGELOG.md`
9. Confirm CLI and MCP parity for newly added first-class surfaces

To cut the release:

1. Set the new version with `uv version --bump minor` or `uv version --bump patch`, chosen by the
   rule under [Versioning](#versioning): it changes `pyproject.toml`, the one place the version is
   set, and `uv.lock` with it. Rename `Unreleased` in `CHANGELOG.md` to that version
2. Merge that change to `main` through a pull request
3. Tag the resulting commit on `main` as `vX.Y.Z`, once its `gate` and `Container image` runs are
   green, and push that one tag (`git push origin vX.Y.Z`). `docker.yml` then publishes the image
   tags `X.Y.Z` and `X.Y`. Nothing is published to PyPI

Never push tags with `--tags`: a clone that has fetched other forks holds their version tags, and
every `v*` tag that reaches this repository publishes an image under that version.
