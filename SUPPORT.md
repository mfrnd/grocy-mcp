# Support Policy

`grocy-mcp` is moving toward a stable `1.0` surface. This file defines what is treated as compatibility-sensitive and what may still evolve.

## Stability Promise

The following surfaces should be treated as compatibility-sensitive:

- MCP tool names
- CLI command names
- workflow JSON contracts documented in:
  - [2026-04-01-grocy-mcp-workflow-design.md](./docs/specs/2026-04-01-grocy-mcp-workflow-design.md)
- documented catalog, calendar, file, print, and discovery command/tool behaviors

For these surfaces:

- additive changes are preferred over breaking renames
- behavior changes should be documented in `CHANGELOG.md`
- any future breaking change should come with a migration note

## Runtime Support

Current supported baselines:

- Python `3.12` to `3.15`
- Grocy `v4.4.1+`

The project assumes a Grocy instance with API-key access enabled.

## Authoritative Documentation

The current source of truth for design and implementation is:

- [2026-04-01-grocy-mcp-design.md](./docs/specs/2026-04-01-grocy-mcp-design.md)
- [2026-04-01-grocy-mcp-implementation.md](./docs/specs/2026-04-01-grocy-mcp-implementation.md)
- [2026-04-01-grocy-mcp-workflow-design.md](./docs/specs/2026-04-01-grocy-mcp-workflow-design.md)

Older dated specs remain useful as historical artifacts, but they are not the primary source of truth.

## Release Checklist

Before cutting a release:

1. Run `uv run --locked pytest -q`
2. Run `uv run --locked ruff check src tests tools`
3. Run `uv run --locked ruff format --check src tests tools`
4. Run `uv run --locked mypy`
5. Run `uv run --locked python tools/suppressions.py`
6. Ensure README, roadmap, and current design/implementation docs match the code
7. Ensure any changed workflow JSON contract is reflected in the workflow design doc
8. Update `CHANGELOG.md`
9. Confirm CLI and MCP parity for newly added first-class surfaces

To cut the release:

1. Set the new version in `pyproject.toml` and in `src/grocy_mcp/__init__.py`, run `uv lock`, and
   rename `Unreleased` in `CHANGELOG.md` to that version
2. Merge that change to `main` through a pull request
3. Tag the resulting commit on `main` as `vX.Y.Z`, once its `gate` and `Container image` runs are
   green, and push that one tag (`git push origin vX.Y.Z`). `docker.yml` then publishes the image
   tags `X.Y.Z` and `X.Y`. Nothing is published to PyPI

Never push tags with `--tags`: a clone that has fetched other forks holds their version tags, and
every `v*` tag that reaches this repository publishes an image under that version.
