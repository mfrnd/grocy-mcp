# Container image

A multi-architecture image (`linux/amd64` and `linux/arm64`) is published to the GitHub Container
Registry on every push to `main` and for every release. It runs the MCP server over streamable
HTTP on port 8000 at `/mcp`, as a non-root user, and reads the same environment variables as the
rest of the project. By default it runs with `--auth passthrough`: it holds no Grocy API key, and
each caller sends its own as `Authorization: Bearer <key>`.

```yaml
services:
  grocy-mcp:
    image: ghcr.io/mfrnd/grocy-mcp-ng:latest
    environment:
      - GROCY_URL=http://grocy:80
    restart: unless-stopped
```

A request without a key that Grocy accepts gets `401`, and each caller can do what its Grocy user
may do. Setting `GROCY_API_KEY`, `GROCY_API_KEY_FILE` or a config file key in this mode refuses to
start, so a leftover key cannot turn into one shared by every caller. `GET /healthz` answers `200`
without a key and without calling Grocy, for a health check. The image has no `curl`; its Python
makes the request, with `http.client`, which ignores proxy settings such as `HTTP_PROXY`:

```yaml
    healthcheck:
      test:
        - CMD
        - python
        - -c
        - |
          import http.client
          connection = http.client.HTTPConnection("127.0.0.1", 8000, timeout=3)
          connection.request("GET", "/healthz")
          raise SystemExit(connection.getresponse().status != 200)
```

The server also runs with `read_only: true` and `cap_drop: [ALL]`, as the smoke test of every
build checks.

## Command

No `command:` is needed; the default is
`grocy-mcp --transport streamable-http --auth passthrough --host 0.0.0.0 --port 8000 --path /mcp`.
Pass other arguments as the `command:` to change it, or use `--entrypoint grocy` to run the CLI
instead.

The container takes a request for any host name until `GROCY_MCP_ALLOWED_HOSTS` names those its
clients use, such as `GROCY_MCP_ALLOWED_HOSTS=grocy.example.com` behind a reverse proxy; then a
request for another name gets `421 Misdirected Request`, as a guard against DNS rebinding. The
health check that calls `127.0.0.1` or `localhost` is always taken; one that calls the container
by its service name needs that name in the list. A client in a browser behind a proxy container
that ends HTTPS then also needs its origin allowed, as
[troubleshooting](./troubleshooting.md) explains under "403 Forbidden Origin".

With `--auth shared` instead, the container holds one key (`GROCY_API_KEY` or
`GROCY_API_KEY_FILE`), checks it against Grocy at start and exits if Grocy refuses it.

> [!WARNING]
> `--auth shared` does not authenticate its callers. Anyone who can reach port 8000 can call every
> tool, including those that change or delete data, with the Grocy API key the container holds.
> Do not publish the port. Keep the container on a private network where only a reverse proxy that
> authenticates its callers can reach it.

## Name and tags

The image is named after the repository that runs the workflow, `ghcr.io/<owner>/<repository>`:
`ghcr.io/mfrnd/grocy-mcp-ng` for this one, and a fork publishes under its own name. For a fork,
replace the name in the example. Before 0.3.0 this repository was `mfrnd/grocy-mcp`; the image of
that name gets no updates.

| Tag | Meaning |
| --- | --- |
| `latest` | the current `main` (a release tag does not move it) |
| `sha-<short commit>` | one specific commit, for pinning (e.g. `sha-cc4eec1`) |
| `1.2.3`, `1.2` | a released `v1.2.3` tag |

## How it is built

Every pull request builds the image for both architectures and smoke-tests it, as part of the
gate, and publishes nothing. The image installs exactly the runtime dependency versions pinned in
`uv.lock` (hash-checked) into a virtual environment at `/opt/venv`, and is built with the uv and
the build backend, hatchling, that `uv.lock` pins, also hash-checked. The installed package
carries the `LICENSE`. The server runs as the user `grocy`, uid and gid 10001, which cannot write
to `/opt/venv`.

To build the image locally: `docker build -t grocy-mcp-ng .`.
