# Compatibility and versions

What callers of grocy-mcp-ng rely on and when it may break, how its version number moves, and
which Python and Grocy versions it runs with.

## What can break

These are what agents, scripts and configurations rely on:

- the MCP tool names and their parameters
- the CLI's commands and options
- the workflow JSON contracts in [Workflows](./workflows.md#json-contracts)
- the environment variables and the config file
- the container image's name, default command and port

While the version is `0.x.y`, any of them may change in a release when that makes the interface
clearer, for example to keep the names of the CLI and the MCP tools the same. Such a change is
marked "Breaking" in the [changelog](../CHANGELOG.md), with what to change on the caller's side;
no old name is kept beside the new one. Tool descriptions, messages and the wording of text output
may change in any release without a mark.

## Versioning

Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). While the version is
`0.x.y`, a breaking change to one of the above, or to the supported Python or Grocy versions,
raises the minor version (`0.3.0` to `0.4.0`); everything else raises the patch version
(`0.3.0` to `0.3.1`). `pyproject.toml` is the one place the version is set.

## Supported versions

- **Python** `3.12` to `3.15`. The tests run on all four; the container image runs `3.15`.
- **Grocy** `v4.4.1` or newer, with an API key. A tool that needs a newer Grocy says so in its
  description and, on an older one, fails with the version it needs.

The gate runs the end-to-end testbed on both ends of the Grocy range: the newest release, which
Dependabot moves, and `v4.4.1`, pinned in `gate.yml`. Raising the minimum changes this list, the
README's requirements and that pin together, and is a breaking change.
