"""Tests for the server's start: the stdio key check before the protocol starts."""

from __future__ import annotations

import logging
import os
from unittest.mock import MagicMock, patch

import httpx
import pytest

from grocy_mcp import client as client_module
from grocy_mcp.mcp import server as server_module

KEY = "secret-test-key"


@pytest.fixture
def start(monkeypatch, mock_api):
    """Run `main()` over stdio with a fresh stderr log and a mocked MCP server."""
    for name, value in (("handlers", []), ("disabled", False), ("propagate", True)):
        monkeypatch.setattr(server_module._log, name, value)
    monkeypatch.setattr(server_module._log, "level", logging.NOTSET)
    server_module._log.manager._clear_cache()
    monkeypatch.setattr(client_module, "_known_versions", {})
    monkeypatch.setattr(client_module, "_RETRY_BACKOFF", 0)
    monkeypatch.setattr("grocy_mcp.config._load_toml", dict)
    mcp = MagicMock()
    monkeypatch.setattr(server_module, "create_mcp_server", lambda: mcp)
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "stdio"])

    def run(**env: str) -> MagicMock:
        with patch.dict(os.environ, {"GROCY_URL": "http://grocy.test", **env}, clear=True):
            server_module.main()
        return mcp

    return run


def _grocy(mock_api, user_status: int = 200) -> None:
    if user_status != 200:
        mock_api.get("/user").respond(user_status, json={"error_message": "Unauthorized"})
        return
    mock_api.get("/user").respond(200, json=[{"id": 3, "username": "agent"}])
    mock_api.get("/system/info").respond(200, json={"grocy_version": {"Version": "4.7.1"}})


def test_a_working_key_starts_and_logs_the_user(start, mock_api, capsys):
    _grocy(mock_api)
    mcp = start(GROCY_API_KEY=KEY)
    mcp.run.assert_called_once_with(transport="stdio")
    out, err = capsys.readouterr()
    assert out == ""
    assert err == (
        "grocy-mcp: Connected to Grocy 4.7.1 as 'agent' (user 3), key from GROCY_API_KEY\n"
    )
    assert client_module._known_versions == {"http://grocy.test/api": (4, 7, 1)}


def test_a_refused_key_exits_before_the_protocol(start, mock_api, capsys):
    _grocy(mock_api, user_status=401)
    with pytest.raises(SystemExit) as stop:
        start(GROCY_API_KEY=KEY)
    assert str(stop.value) == (
        "grocy-mcp: Grocy at http://grocy.test refused the API key from GROCY_API_KEY (401)."
    )
    assert capsys.readouterr().out == ""


def test_a_missing_key_exits_before_any_request(start, mock_api, capsys):
    with pytest.raises(SystemExit, match="API key not configured"):
        start()
    assert not mock_api.calls
    assert capsys.readouterr().out == ""


def test_an_unreachable_grocy_exits_without_the_key(start, mock_api, capsys):
    mock_api.get("/user").mock(side_effect=httpx.ConnectError("connection refused"))
    with pytest.raises(SystemExit) as stop:
        start(GROCY_API_KEY=KEY)
    assert str(stop.value).startswith(
        "grocy-mcp: Checking the API key against Grocy at http://grocy.test failed: "
        "Connection failed"
    )
    out, err = capsys.readouterr()
    assert out == "" and KEY not in err + str(stop.value)


def test_http_starts_without_checking_the_key(start, mock_api, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "streamable-http"])
    mcp = start(GROCY_API_KEY=KEY)
    assert mcp.run.called and not mock_api.calls
    assert capsys.readouterr().err == "grocy-mcp: Grocy API key from GROCY_API_KEY\n"
