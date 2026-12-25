"""Tests for the server's start and its HTTP auth modes."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import httpx2
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from grocy_mcp import client as client_module
from grocy_mcp.config import _load_toml as load_toml
from grocy_mcp.mcp import server as server_module

KEY = "secret-test-key"


@pytest.fixture
def start(monkeypatch, mock_api):
    """Run `main()` over stdio with a fresh stderr log and a mocked MCP server.

    The mock's `create` records the arguments the server was created with.
    """
    for name, value in (("handlers", []), ("disabled", False), ("propagate", True)):
        monkeypatch.setattr(server_module._log, name, value)
    monkeypatch.setattr(server_module._log, "level", logging.NOTSET)
    server_module._log.manager._clear_cache()
    monkeypatch.setattr(client_module, "_known_versions", {})
    monkeypatch.setattr(client_module, "_RETRY_BACKOFF", 0)
    monkeypatch.setattr("grocy_mcp.config._load_toml", dict)
    mcp = MagicMock()
    monkeypatch.setattr(
        server_module, "create_mcp_server", lambda **kwargs: (mcp.create(**kwargs), mcp)[1]
    )
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "stdio"])

    # OpenSSL on Windows needs it to create a TLS context
    system = {name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ}

    def run(**env: str) -> MagicMock:
        given = {**system, "GROCY_URL": "http://grocy.test", **env}
        with patch.dict(os.environ, given, clear=True):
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


@pytest.mark.parametrize("key", [f" {KEY}", f"{KEY}\r", f"{KEY}ü"])
def test_a_key_no_header_can_carry_exits_without_naming_it(start, mock_api, capsys, key):
    with pytest.raises(SystemExit, match="holds a space, a line break") as stop:
        start(GROCY_API_KEY=key)
    assert not mock_api.calls
    assert KEY not in str(stop.value) + capsys.readouterr().err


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


def test_http_shared_checks_the_key_like_stdio(start, mock_api, monkeypatch, capsys):
    _grocy(mock_api)
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "streamable-http"])
    mcp = start(GROCY_API_KEY=KEY, GROCY_MCP_AUTH="shared")
    assert mcp.run.call_args.kwargs["transport"] == "streamable-http"
    assert "Connected to Grocy 4.7.1 as 'agent'" in capsys.readouterr().err


@pytest.mark.parametrize("env", [{}, {"GROCY_MCP_AUTH": "nobody"}])
def test_http_without_a_valid_auth_mode_does_not_start(start, mock_api, monkeypatch, env):
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "streamable-http"])
    with pytest.raises(SystemExit, match="needs --auth or GROCY_MCP_AUTH") as stop:
        start(GROCY_API_KEY=KEY, **env)
    assert "Modes: passthrough" in str(stop.value)
    assert not mock_api.calls


def test_stdio_refuses_an_auth_mode(start, mock_api):
    with pytest.raises(SystemExit, match="HTTP transport only"):
        start(GROCY_API_KEY=KEY, GROCY_MCP_AUTH="shared")
    assert not mock_api.calls


async def test_healthz_answers_without_a_key_or_grocy(mock_api):
    app = server_module.create_mcp_server().http_app(path="/mcp", stateless_http=True)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://mcp") as http:
        response = await http.get("/healthz")
    assert (response.status_code, response.text) == (200, "ok")
    assert not mock_api.calls


def test_passthrough_starts_with_only_the_url(start, mock_api, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "streamable-http"])
    mcp = start(GROCY_MCP_AUTH="passthrough")
    mcp.create.assert_called_once_with(passthrough_url="http://grocy.test", toolsets=None)
    assert not mock_api.calls
    assert "Pass-through to Grocy at http://grocy.test" in capsys.readouterr().err


@pytest.mark.parametrize("status", [401, 500])
def test_a_password_in_the_url_is_not_shown(start, mock_api, monkeypatch, capsys, status):
    url = "http://user:pw-secret@grocy.test"
    _grocy(mock_api, user_status=status)
    with pytest.raises(SystemExit, match=r"Grocy at http://\*{3}:\*{3}@grocy.test ") as stop:
        start(GROCY_URL=url, GROCY_API_KEY=KEY)
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "streamable-http"])
    start(GROCY_URL=url, GROCY_MCP_AUTH="passthrough")
    logged = capsys.readouterr().err
    assert "Grocy at http://***:***@grocy.test:" in logged
    assert "pw-secret" not in str(stop.value) + logged


@pytest.mark.parametrize(
    ("env", "toml", "named"),
    [
        ({"GROCY_API_KEY": KEY}, {}, "GROCY_API_KEY"),
        ({"GROCY_API_KEY_FILE": "/run/secrets/key"}, {}, "GROCY_API_KEY_FILE"),
        ({}, {"api_key": KEY}, "config file"),
    ],
)
def test_passthrough_refuses_a_key_from_any_source(start, mock_api, monkeypatch, env, toml, named):
    monkeypatch.setattr("grocy_mcp.config._load_toml", lambda: toml)
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "streamable-http"])
    with pytest.raises(SystemExit, match="holds no Grocy API key") as stop:
        start(GROCY_MCP_AUTH="passthrough", **env)
    assert named in str(stop.value) and KEY not in str(stop.value)
    assert not mock_api.calls


@pytest.mark.parametrize("auth", ["shared", "passthrough"])
def test_an_unusable_config_file_exits_in_one_line(start, monkeypatch, tmp_path, auth):
    monkeypatch.setattr("grocy_mcp.config._load_toml", load_toml)
    monkeypatch.setattr("grocy_mcp.config.user_config_dir", lambda name: str(tmp_path))
    (tmp_path / "config.toml").write_text("[grocy")
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--transport", "streamable-http"])
    with pytest.raises(SystemExit, match="^grocy-mcp: The config file .* is not valid TOML"):
        start(GROCY_MCP_AUTH=auth)


# --- pass-through over HTTP, in memory: FastMCP's client runs on httpx2, so respx (httpx)
# mocks only the calls to Grocy

USERS = {"key-anna": (1, "anna", "4.7.1"), "key-ben": (2, "ben", "4.4.1")}


def _grocy_per_key(mock_api, *, info_used: bool = True) -> list[str]:
    """A Grocy that knows two keys and answers each with its own data; returns the keys of the
    `/system/info` requests in order."""
    seen: list[str] = []

    def user(request: httpx.Request) -> httpx.Response:
        found = USERS.get(request.headers.get("GROCY-API-KEY", ""))
        if found is None:
            return httpx.Response(401, json={"error_message": "Unauthorized"})
        return httpx.Response(200, json=[{"id": found[0], "username": found[1]}])

    def info(request: httpx.Request) -> httpx.Response:
        key = request.headers["GROCY-API-KEY"]
        seen.append(key)
        return httpx.Response(200, json={"grocy_version": {"Version": USERS[key][2]}})

    mock_api.get("/user").mock(side_effect=user)
    if info_used:
        mock_api.get("/system/info").mock(side_effect=info)
        mock_api.get("/system/time").respond(
            200, json={"timezone": "UTC", "time_local": "2026-12-20 18:00:00"}
        )
    return seen


@contextlib.asynccontextmanager
async def _passthrough_app(monkeypatch) -> AsyncIterator[Any]:
    """The HTTP app of a pass-through server, running. A context manager in the test itself,
    not a fixture: the app's lifespan must end in the task it started in."""
    monkeypatch.setattr("grocy_mcp.config._load_toml", dict)
    monkeypatch.setenv("GROCY_URL", "http://grocy.test")
    for name in ("GROCY_API_KEY", "GROCY_API_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)
    server = server_module.create_mcp_server(passthrough_url="http://grocy.test")
    # JSON answers instead of an event stream, which the in-memory transport only hands over
    # after a delay; authentication is the same for both
    app = server.http_app(path="/mcp", stateless_http=True, json_response=True)
    async with app.lifespan(app):
        yield app


def _http(app, **kwargs) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://mcp", **kwargs
    )


def _mcp_client(app, key: str) -> Client:
    def factory(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        **kwargs: Any,
    ) -> httpx2.AsyncClient:
        return _http(app, headers=headers, timeout=timeout, auth=auth, **kwargs)

    return Client(StreamableHttpTransport("http://mcp/mcp", auth=key, httpx_client_factory=factory))


async def _grocy_version(client: Client) -> str:
    result = await client.call_tool("system_info", {})
    return str(result.data).splitlines()[1]


async def test_passthrough_refuses_a_request_without_a_valid_key(monkeypatch, mock_api, caplog):
    _grocy_per_key(mock_api, info_used=False)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    async with _passthrough_app(monkeypatch) as app, _http(app) as http:
        missing = await http.post("/mcp", json=body)
        # identity from headers a client sets is never trusted
        forwarded = await http.post(
            "/mcp", json=body, headers={"Remote-User": "anna", "X-Forwarded-User": "anna"}
        )
        wrong = await http.post("/mcp", json=body, headers={"Authorization": "Bearer nope"})
        not_ascii = await http.post(
            "/mcp", json=body, headers={"Authorization": "Bearer schlüssel".encode("latin-1")}
        )
        asked = len(mock_api.calls)
        # a valid key after one space too many; the HTTP library's error would quote it
        spaced = await http.post("/mcp", json=body, headers={"Authorization": "Bearer  key-anna"})
        assert len(mock_api.calls) == asked and "key-anna" not in caplog.text
        health = await http.get("/healthz")
    for response in (missing, forwarded, wrong, not_ascii, spaced):
        assert response.status_code == 401
        assert response.headers["www-authenticate"].startswith("Bearer")
    assert health.status_code == 200


async def test_passthrough_keeps_each_callers_key_apart(monkeypatch, mock_api):
    seen = _grocy_per_key(mock_api)
    async with (
        _passthrough_app(monkeypatch) as app,
        _mcp_client(app, "key-anna") as anna,
        _mcp_client(app, "key-ben") as ben,
    ):
        calls = [_grocy_version(anna if i % 2 == 0 else ben) for i in range(6)]
        versions = await asyncio.gather(*calls)
    assert versions == ["  Grocy version: 4.7.1", "  Grocy version: 4.4.1"] * 3
    assert sorted(seen) == ["key-anna"] * 3 + ["key-ben"] * 3


async def test_passthrough_reports_a_permission_grocy_denies(monkeypatch, mock_api):
    # the key is valid (`/api/user`), but its Grocy user may not read the system info
    _grocy_per_key(mock_api, info_used=False)
    mock_api.get("/system/info").respond(403, json={"error_message": "Permission denied"})
    async with _passthrough_app(monkeypatch) as app, _mcp_client(app, "key-ben") as ben:
        result = await ben.call_tool("system_info", {}, raise_on_error=False)
    assert result.is_error
    text = result.content[0].model_dump()["text"]
    assert "Grocy denied this request to the key's user (403)" in text
