# grocy-mcp-ng

[![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14%20%7C%203.15-blue.svg)](pyproject.toml)
[![PyPI](https://img.shields.io/pypi/v/grocy-mcp-ng.svg)](https://pypi.org/project/grocy-mcp-ng/)
[![gate](https://github.com/mfrnd/grocy-mcp-ng/actions/workflows/gate.yml/badge.svg)](https://github.com/mfrnd/grocy-mcp-ng/actions/workflows/gate.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An MCP server and a command-line tool for [Grocy](https://grocy.info/), the self-hosted household
and pantry manager.

With it, an AI agent such as Claude, or a person at a terminal, can ask what is in stock, book a
purchase, plan from recipes, tick off chores and keep shopping lists, by product and recipe names
rather than by Grocy's numeric IDs.

```text
"What can I cook tonight?"      ->  recipes, checked against the stock
"I bought 2 milk and 6 bananas" ->  stock added, shopping list cleared
"What expires this week?"       ->  expiring and understocked products
```

## What it covers

- **Stock**: overview, search, add, consume, transfer, inventory, expiring products, corrections
  to entries and bookings, and merging duplicate products
- **Shopping lists**: view, add, remove, and fill from what is below its minimum
- **Recipes and meal plans**: list, create, copy, check against the stock, consume, add what is
  missing to a shopping list
- **Chores, tasks, batteries, equipment**: what is due, and marking it done
- **Workflows**: preview, confirm, apply, for flows that start from a receipt, a photo or a chat
  message ([Workflows](./docs/workflows.md))
- **Everything else in Grocy**: generic access to its entities, userfields, files, calendar and
  print actions

All of it is available twice, from one implementation: as about 100 MCP tools, and as the `grocy`
command with a `--json` mode for scripts. Each tool has a command of the same name and parameters:
`stock_add` is `grocy stock add`, `shopping_list_view` is `grocy shopping-list view`. A file is a
path on the command line, and an option given several times is the singular of the tool's list
(`--field` for `fields`).

## Requirements

- A Grocy instance, `v4.4.1` or newer, and an API key for it (in Grocy under Settings, Manage API
  keys)
- Python `3.12` to `3.15` with [uv](https://docs.astral.sh/uv/) or pip, or Docker for the
  [container image](#run-as-a-container)

## Install

```bash
uv tool install grocy-mcp-ng
```

This installs both commands, `grocy-mcp` (the MCP server) and `grocy` (the CLI).
`pip install grocy-mcp-ng` does the same. To run the server without installing it:

```bash
uvx --from grocy-mcp-ng grocy-mcp --transport stdio
```

The package is named `grocy-mcp-ng` because `grocy-mcp` on PyPI is the original project's, without
this fork's changes. Both install the same commands and the same `grocy_mcp` module, so only one of
them can be installed in one environment. What is not released yet installs from the repository,
`uv tool install git+https://github.com/mfrnd/grocy-mcp-ng`, and `@<ref>` appended to the URL pins
a commit or a tag.

## Configure

Both commands need the address of the Grocy instance and an API key. Environment variables:

```bash
export GROCY_URL="https://grocy.example.com"
export GROCY_API_KEY="grocy-api-key-here"
```

In PowerShell, `$env:GROCY_URL = "..."` and `$env:GROCY_API_KEY = "..."`. `GROCY_URL` is the base
address of Grocy, not of its API. Instead of `GROCY_API_KEY`, `GROCY_API_KEY_FILE` can name a file
that holds only the key; setting both is refused.

Or a config file:

```toml
[grocy]
url = "https://grocy.example.com"
api_key = "grocy-api-key-here"
```

| Platform | Path |
| --- | --- |
| Linux | `~/.config/grocy-mcp/config.toml` |
| macOS | `~/Library/Application Support/grocy-mcp/config.toml` |
| Windows | `grocy-mcp\config.toml` in the user's config directory, as `platformdirs` gives it |

Command-line arguments (`--url`, `--api-key` on `grocy`) take precedence over environment
variables, and those over the config file.

## Use with an MCP client

For a client that starts the server itself, such as Claude Desktop or Claude Code, add it to the
client's MCP configuration:

```json
{
  "mcpServers": {
    "grocy": {
      "command": "grocy-mcp",
      "args": ["--transport", "stdio"],
      "env": {
        "GROCY_URL": "https://grocy.example.com",
        "GROCY_API_KEY_FILE": "/path/to/grocy-api-key"
      }
    }
  }
}
```

Over stdio, the process belongs to whoever starts it, so its key is that caller's own. The server
checks it against Grocy before it answers, and exits with one line on stderr if Grocy refuses it.
This suits a local client or agent harness that holds its own key; the HTTP transport suits
remote clients.

For a client that connects over the network, run the server with the HTTP transport and an
`--auth` mode, which the HTTP transport requires:

```bash
GROCY_URL="https://grocy.example.com" grocy-mcp --transport streamable-http --auth passthrough \
  --port 8000 --path /mcp
```

| `--auth` | Who reaches Grocy | Key held by the server |
| --- | --- | --- |
| `passthrough` | each caller, with its own Grocy API key sent as `Authorization: Bearer <key>` on every request | none; a key in `GROCY_API_KEY`, `GROCY_API_KEY_FILE` or the config file refuses to start |
| `shared` | everyone who reaches the port, with the server's key | one, checked against Grocy at start |

In `passthrough`, every request is checked with Grocy (`GET /api/user`), and a request without a
key that Grocy accepts gets `401` with `WWW-Authenticate: Bearer`. Each caller can do what its
Grocy user may do, and no more. A Grocy key is long-lived and has its user's full rights: give
each agent its own Grocy user with only the rights it needs, and a key with an expiry date.

`GET /healthz` answers `200` without authentication and without calling Grocy, for health checks.

On a loopback `--host` such as the default, the server takes only requests whose `Host` header names
`127.0.0.1`, `localhost`, `::1` or the bind address, as a guard against DNS rebinding.
`--allowed-hosts` (or `GROCY_MCP_ALLOWED_HOSTS`) names further hosts, comma-separated, such as the
public name that a reverse proxy passes on: `--allowed-hosts grocy.example.com`. `*` and `?` are
wildcards (`*.example.com`), and `*` alone takes any name but still checks the `Origin` a browser
sends. Given names are checked at any `--host`, so a name or address the clients use that is not
listed gets `421 Misdirected Request`; the loopback names and the bind address are always taken. A
name with a port, scheme or path stops the server at start.

> [!WARNING]
> `--auth shared` does not authenticate its callers: anyone who can reach the port can call every
> tool, including those that change or delete data, with the server's Grocy API key. `--host`
> defaults to `127.0.0.1`, this machine only; give another address only when something that
> authenticates its callers, such as a reverse proxy, sits in front.

All tools are offered unless `--toolsets` (or `GROCY_MCP_TOOLSETS`) names the sets to offer,
comma-separated, for a client that copes badly with about 100 tools. There is one set per command
group: `stock`, `product`, `location`, `shopping-list`, `recipe`, `meal-plan`, `chore`, `task`,
`battery`, `equipment`, `calendar`, `file`, `print`, `catalog`, `workflow` and `entity` (the
generic entity tools and userfields). A set also brings the tools of other groups that work on it:
`stock` the product and location tools and the stock workflows, `shopping-list` what adds a recipe
or the meal plan to it and the shopping workflows, `meal-plan` its workflow. System information,
the list of users and the discover tools are always on. A kitchen agent might take
`--toolsets stock,shopping-list,recipe,meal-plan`. An unknown name stops the server at start.

Each tool tells clients what it does to Grocy through the MCP tool annotations: `readOnlyHint` on
the tools that only read (the lists, details, views, previews and discover tools), and
`destructiveHint` and `idempotentHint` on the others. `openWorldHint` is on
`product_barcode_lookup` only, whose request Grocy passes on to the internet. A client that groups
or approves tools by these hints can let the read-only ones run without asking. Claude Code
approves MCP tools through its permission rules, such as `mcp__grocy__stock_overview` for one tool
or `mcp__grocy` for all, named after the server's name in its MCP configuration.

[Usage examples](./docs/usage.md) shows how an agent chains the tools for everyday tasks.

## Use the CLI

```bash
grocy stock overview
grocy stock add Milk 2
grocy shopping-list view
grocy recipe list
grocy chore overdue
```

`--json` before the command group gives machine-readable output:

```bash
grocy --json stock overview
```

`grocy --help` and `grocy <group> --help` list every command;
[Usage examples](./docs/usage.md#command-line) has more of them.

## Run as a container

An image for `linux/amd64` and `linux/arm64` is published as `ghcr.io/mfrnd/grocy-mcp-ng`. It runs
the MCP server over HTTP on port 8000 at `/mcp`:

```yaml
services:
  grocy-mcp:
    image: ghcr.io/mfrnd/grocy-mcp-ng:latest
    environment:
      - GROCY_URL=http://grocy:80
    restart: unless-stopped
```

It runs with `--auth passthrough` by default, so it holds no Grocy API key and each caller sends
its own. [Container image](./docs/container.md) has the tags, the default command, `--auth
shared` and how the image is built.

## Documentation

| | |
| --- | --- |
| [Usage examples](./docs/usage.md) | Tool chains for an agent, times and time zones, descriptions, and the CLI's command groups |
| [Workflows](./docs/workflows.md) | Preview, confirm, apply: the stable JSON contracts, the matching policy, examples and sample prompts |
| [Container image](./docs/container.md) | Tags, default command, how the image is built |
| [Troubleshooting](./docs/troubleshooting.md) | The common error messages and what to do about them |
| [Changelog](./CHANGELOG.md) | What changed since the last release |
| [Compatibility and versions](./docs/compatibility.md) | What may break before `1.0`, versioning, supported Python and Grocy versions |
| [Getting help](./SUPPORT.md) | Where a bug, a question or an idea goes |
| [Security policy](./SECURITY.md) | How to report a vulnerability |

## Status

In active development and moving toward a stable `1.0`. Until then a release may rename tools,
commands and options, marked "Breaking" in the [changelog](./CHANGELOG.md).
[Compatibility and versions](./docs/compatibility.md) lists what callers rely on, such as the tool
names and the [workflow JSON contracts](./docs/workflows.md#json-contracts), and how the version
number moves.

## Contributing

[CONTRIBUTING.md](./CONTRIBUTING.md) covers the setup, the checks, the code style and the rules
for pull requests. The end-to-end testbed, which runs the tools against a disposable Grocy, is
described in its own [guide](./testbed/README.md).

## Origin and credits

This repository is a fork of [attmous/grocy-mcp](https://github.com/attmous/grocy-mcp), the
original project by Moustafa Attia, and was named `mfrnd/grocy-mcp` before version 0.3.0. It is
not affiliated with the Grocy project. Its `main` started from the fork kept by Stig Voss at commit
`8c20f5b` and has since adopted work from other forks of the same project. An adopted change is
committed here with its original author as co-author, and its commit message names the commit it
comes from:

- Stig Voss, [stigvoss/grocy-mcp](https://github.com/stigvoss/grocy-mcp): the starting point of
  this fork's `main`
- Graeme Foster, [GraemeF/grocy-mcp](https://github.com/GraemeF/grocy-mcp): the `uv.lock`
  dependency lock, parts of the meal-plan shopping, and a parent product's stock counted with its
  child products
- Eugene Archibald, [earchibald/grocy-mcp](https://github.com/earchibald/grocy-mcp): safer
  retries of writes, recipe, stock, chore and task options, Grocy's local time, exact names,
  refusing a recipe with short ingredients, and the meal-plan shopping
- Nikos Koukis, [bergercookie/grocy-mcp](https://github.com/bergercookie/grocy-mcp): the note on
  stock that is added, and moving one stock entry

## License

MIT, see [LICENSE](./LICENSE). The original project and every fork whose work is adopted here
carry the same license. The copyright notice names the original author and, in one line, everyone
who has contributed since.
