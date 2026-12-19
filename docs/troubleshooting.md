# Troubleshooting

**"Grocy URL not configured"**
Set `GROCY_URL` via environment variable, config file, or `--url` flag. The URL
should be the base URL of the Grocy instance (e.g. `https://grocy.example.com`),
not the API endpoint.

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

**"No products found matching '...'"**
The name resolver uses case-insensitive substring matching. Check `grocy stock search`
to see available product names. Numeric IDs can also be passed directly.

**"Multiple products match '...'"**
Be more specific with the name, or use the numeric ID shown in the error message.

**MCP server not connecting in Claude Desktop**
Make sure the `command` in the MCP config points to the `grocy-mcp` executable
and that `GROCY_URL` and `GROCY_API_KEY` are set in the `env` block. Check
Claude Desktop logs for error details.
