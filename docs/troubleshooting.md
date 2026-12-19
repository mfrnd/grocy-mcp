# Troubleshooting

**"Grocy URL not configured"**
Set `GROCY_URL` via environment variable, config file, or `--url` flag. The URL
should be the base URL of the Grocy instance (e.g. `https://grocy.example.com`),
not the API endpoint.

**"Auth failed (401)"**
The API key is invalid or expired. Generate a new one in Grocy under
Settings → Manage API keys. Pass it via `GROCY_API_KEY`, `GROCY_API_KEY_FILE`, config file, or
`--api-key`. The first of `--api-key`, the environment and the config file wins; the MCP server
logs at start which one it used (`grocy-mcp: Grocy API key from ...` on stderr), never the key.

**"Auth failed (401)" with Grocy 4.7.0 under a path prefix**
Grocy 4.7.0 ignores every API key when it runs under a path prefix (e.g.
`https://example.com/grocy`), so every call is refused. Grocy 4.7.1 fixes this; earlier versions
are not affected.

**"... needs Grocy X.Y.Z or newer; the connected Grocy is ..."**
The tool uses a Grocy feature that the connected Grocy does not have yet. Its description names
the minimum version. Updating Grocy makes it work without restarting grocy-mcp.

**"Connection failed" or timeouts**
Check that the Grocy URL is reachable from the machine running grocy-mcp. Common
causes: wrong port, firewall rules, Grocy behind a reverse proxy without proper
forwarding.

**"No products found matching '...'"**
The name resolver uses case-insensitive substring matching. Check `grocy stock search`
to see available product names. Numeric IDs can also be passed directly.

**"Multiple products match '...'"**
Be more specific with the name, or use the numeric ID shown in the error message.

**MCP server not connecting in Claude Desktop**
Make sure the `command` in the MCP config points to the `grocy-mcp` executable
and that `GROCY_URL` and `GROCY_API_KEY` are set in the `env` block. Check
Claude Desktop logs for error details.
