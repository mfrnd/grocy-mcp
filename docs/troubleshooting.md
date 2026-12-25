# Troubleshooting

**"Grocy URL not configured"**
Set `GROCY_URL` via environment variable, config file, or `--url` flag. The URL
should be the base URL of the Grocy instance (e.g. `https://grocy.example.com`),
not the API endpoint.

**"The Grocy URL is not valid"**
The URL has no `http://` or `https://` before it, no host, a port that is not a number, or a space
in its host. The message does not repeat it, since a URL can hold a password.

**"The config file ... is not valid TOML", "... cannot be read" or "... grocy must be a table"**
The message names the file and, where it can, the line. The [README](../README.md#configure)
shows what the file holds.

**"Grocy refused the API key (401)"**
The API key is invalid or expired. Generate a new one in Grocy under
Settings → Manage API keys. Pass it via `GROCY_API_KEY`, `GROCY_API_KEY_FILE`, config file, or
`--api-key`. The first of `--api-key`, the environment and the config file wins; the MCP server
logs at start which one it used (`grocy-mcp: Grocy API key from ...` on stderr), never the key.

**"Grocy refused the API key (401)" with Grocy 4.7.0 under a path prefix**
Grocy 4.7.0 ignores every API key when it runs under a path prefix (e.g.
`https://example.com/grocy`), so every call is refused. Grocy 4.7.1 fixes this; earlier versions
are not affected.

**"... needs Grocy X.Y.Z or newer; the connected Grocy is ..."**
The tool uses a Grocy feature that the connected Grocy does not have yet. Its description names
the minimum version. Updating Grocy makes it work without restarting grocy-mcp.

**The MCP server exits at start**
Over stdio and with `--auth shared`, the server checks the API key against Grocy before it
answers a client, and exits
with one line on stderr when the check fails: the key is missing, Grocy refused it (the line
names its source, e.g. `GROCY_API_KEY_FILE`), or Grocy cannot be reached at `GROCY_URL`. On
success it logs the Grocy user and version instead (`grocy-mcp: Connected to Grocy ...`). A key
revoked while the server runs does not stop it; each tool call then reports the refusal.

**"The HTTP transport needs --auth or GROCY_MCP_AUTH"**
The HTTP transport has no default mode: give `--auth passthrough` (each caller sends its own
Grocy API key as a Bearer token) or `--auth shared` (the server's key for every caller).

**"--auth passthrough holds no Grocy API key, but one is set in ..."**
In pass-through, the server must hold no key. Remove the variable or the config file's `api_key`
that the message names.

**HTTP 401 from `/mcp` with `--auth passthrough`**
The request had no `Authorization: Bearer <key>` header, or Grocy refused that key. Each request
is checked with Grocy, so a revoked key is refused from its next request on.

**A client on another machine cannot connect to the HTTP transport**
The server listens on `127.0.0.1`, this machine only, unless `--host` names another address. Give
`--host 0.0.0.0` (all interfaces) or the address of one interface, and with `--auth shared` only
behind something that authenticates its callers. The container image already listens on all
interfaces.

**HTTP 421 "Misdirected Request"**
The `Host` header of the request names a host the server does not take, and the server logs the
first such name. On a loopback address such as `127.0.0.1`, the default of `--host`, the server
takes only this machine's names (`127.0.0.1`, `localhost`, `::1` and the bind address, with any
port), as a guard against DNS rebinding. A reverse proxy on the same machine that passes on the
public host name, as Caddy does by default and nginx does with `proxy_set_header Host $host`,
gets this answer. Name the public host with `--allowed-hosts grocy.example.com` (or
`GROCY_MCP_ALLOWED_HOSTS`); `*.example.com` takes every name under `example.com`. This keeps the
guard for every other name, which turning the guard off would not.

With `--allowed-hosts`, the check applies at any `--host`, also `0.0.0.0`, so a client that uses
a name or address not in the list, such as the machine's LAN address, gets `421` too: list every
name the clients use. FastMCP's own `FASTMCP_HTTP_ALLOWED_HOSTS`, a JSON list such as
`'["grocy.example.com"]'`, adds names as well, and a value that is not a JSON list stops the server
at start.

**HTTP 403 "Forbidden Origin"**
A client in a browser sends an `Origin` header, and wherever the `Host` header is checked, the
origin must be a loopback one on a loopback `Host`, or the scheme, host and port of the request,
such as `https://grocy.example.com` (port 443). A proxy that passes on the host without the public
port, as `proxy_set_header Host $host` does, makes a public port other than 80 or 443 fail this way.
Behind a proxy that ends HTTPS, the server sees `https` only if the proxy sends `X-Forwarded-Proto`
(Caddy does, nginx needs `proxy_set_header X-Forwarded-Proto $scheme`) from an address that
`FORWARDED_ALLOW_IPS` trusts, by default this machine only, so not a proxy in another container.
Otherwise allow the origin with FastMCP's
`FASTMCP_HTTP_ALLOWED_ORIGINS='["https://grocy.example.com"]'`. Clients outside a browser send no
`Origin` and are not affected.

**"Grocy denied this request to the key's user (403)"**
Grocy accepted the key, but its user lacks the permission for this action. Grant it in Grocy
under the user's permissions, or use the key of a user that has it.

**"Connection failed" or timeouts**
Check that the Grocy URL is reachable from the machine running grocy-mcp. Common
causes: wrong port, firewall rules, Grocy behind a reverse proxy without proper
forwarding.

**"... The action may still have been carried out"**
A change timed out or got a gateway error (502, 503, 504) after it was sent, so Grocy may have
applied it. It is not sent again, because a second attempt could apply it twice. Check the current
state in Grocy before repeating the action. Reads are retried on their own.

**"No product is named '...'. Closest: ..."**
Names are taken only when they are exact, ignoring case and spacing, so that nothing acts on the
wrong item. The error lists the closest names with their IDs; give one of them, or the ID.
`discover_candidates` (`grocy discover candidates`) and `stock_search` (`grocy stock search`) find
names. On the command line, `--best-match` takes the one candidate that holds the name as whole
words or is the name with a typo, and says which on stderr.

**"... and no single candidate is closest"** or **"... no candidate is close enough to take"**
With `--best-match`, more than one candidate could be meant, for example "cream" in "Ice cream"
and "Sour cream", or "tomato" against "Tomatoes" and "Tomato sauce"; or none holds the name as
whole words and none is the name with a typo: "tea" is only inside "Steak", "peas" is
spelt like "Pears" without being it. Give the exact name or the ID.

**"2 products are named '...'"**
Two items have names that differ only in case or spacing, and neither is stored exactly as the
name was given. Give the ID shown in the error message.

**MCP server not connecting in Claude Desktop**
Make sure the `command` in the MCP config points to the `grocy-mcp` executable
and that `GROCY_URL` and `GROCY_API_KEY` are set in the `env` block. Check
Claude Desktop logs for error details.
