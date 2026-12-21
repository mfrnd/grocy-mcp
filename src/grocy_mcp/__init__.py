"""grocy-mcp-ng: MCP server and CLI for Grocy."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    # The version of the installed package, which `pyproject.toml` sets; nothing else holds it.
    __version__ = version("grocy-mcp-ng")
except PackageNotFoundError:  # run from a source tree that was never installed
    __version__ = "unknown"
