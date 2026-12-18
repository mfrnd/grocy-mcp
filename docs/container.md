# Container image

A multi-architecture image (`linux/amd64` and `linux/arm64`) is published to the GitHub Container
Registry on every push to `main` and for every `v*` tag. It runs the MCP server over streamable
HTTP on port 8000 at `/mcp`, as a non-root user, and reads the same environment variables as the
rest of the project.

```yaml
services:
  grocy-mcp:
    image: ghcr.io/mfrnd/grocy-mcp:latest
    environment:
      - GROCY_URL=http://grocy:80
      - GROCY_API_KEY=${GROCY_MCP_API_KEY}
    restart: unless-stopped
```

> [!WARNING]
> The server has no authentication. Anyone who can reach port 8000 can call every tool, including
> those that change or delete data, with the Grocy API key the container holds. Do not publish the
> port (the example has no `ports:`). Keep the container on a private network where only a reverse
> proxy that authenticates its callers can reach it.

## Command

No `command:` is needed; the default is
`grocy-mcp --transport streamable-http --host 0.0.0.0 --port 8000 --path /mcp`. Pass other
arguments as the `command:` to change it, or use `--entrypoint grocy` to run the CLI instead.

## Name and tags

The image is published under the owner of the repository that runs the workflow, so the name is
`ghcr.io/<owner>/grocy-mcp`: `mfrnd` for this repository, and a fork publishes under its own
owner. For a fork, replace the owner in the example.

| Tag | Meaning |
| --- | --- |
| `latest` | the current `main` (a release tag does not move it) |
| `sha-<short commit>` | one specific commit, for pinning (e.g. `sha-cc4eec1`) |
| `1.2.3`, `1.2` | a released `v1.2.3` tag |

## How it is built

Every pull request builds the image for both architectures and smoke-tests it, as part of the
gate, and publishes nothing. The image installs exactly the runtime dependency versions pinned in
`uv.lock` (hash-checked), and is built with the uv that `uv.lock` pins; only the build backend,
hatchling, is fetched unpinned when the wheel is built. The installed package carries the
`LICENSE`.

To build the image locally: `docker build -t grocy-mcp .`.
