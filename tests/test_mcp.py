"""Tests for the MCP server."""

import json
import logging
import re
from contextlib import asynccontextmanager
from importlib import metadata
from unittest.mock import MagicMock

import fastmcp
import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError, ValidationError

from grocy_mcp.client import GrocyClient
from grocy_mcp.exceptions import GrocyResolveError
from grocy_mcp.mcp.server import create_mcp_server, http_guard, main, parse_allowed_hosts


def test_main_stdio_default(monkeypatch):
    """Default transport is stdio."""
    server = MagicMock()
    monkeypatch.setattr("grocy_mcp.mcp.server.create_mcp_server", lambda **_: server)
    monkeypatch.setattr("grocy_mcp.mcp.server._check_key_at_start", lambda: None)
    monkeypatch.setattr("sys.argv", ["grocy-mcp"])
    main()
    server.run.assert_called_once_with(transport="stdio")


def test_main_http_with_defaults(monkeypatch):
    """HTTP transport passes host, port, path, stateless_http."""
    server = MagicMock()
    monkeypatch.setattr("grocy_mcp.mcp.server.create_mcp_server", lambda **_: server)
    monkeypatch.setattr("grocy_mcp.mcp.server._check_key_at_start", lambda: None)
    monkeypatch.setattr(
        "sys.argv", ["grocy-mcp", "--transport", "streamable-http", "--auth", "shared"]
    )
    main()
    server.run.assert_called_once_with(
        transport="streamable-http",
        host="127.0.0.1",
        port=8000,
        path="/mcp",
        stateless_http=True,
    )


def test_main_http_custom_args(monkeypatch):
    """HTTP transport respects --host, --port, --path."""
    server = MagicMock()
    monkeypatch.setattr("grocy_mcp.mcp.server.create_mcp_server", lambda **_: server)
    monkeypatch.setattr(
        "sys.argv",
        [
            "grocy-mcp",
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            "9193",
            "--path",
            "/private_abc",
            "--auth",
            "shared",
        ],
    )
    monkeypatch.setattr("grocy_mcp.mcp.server._check_key_at_start", lambda: None)
    main()
    server.run.assert_called_once_with(
        transport="streamable-http",
        host="127.0.0.1",
        port=9193,
        path="/private_abc",
        stateless_http=True,
    )


async def _failing_call(caplog, tool: str, arguments: dict) -> tuple[str, bool]:
    """The error a client gets for a call, and whether the log has a traceback for it."""
    log = logging.getLogger("fastmcp")  # does not propagate to the root logger
    log.addHandler(caplog.handler)
    try:
        with pytest.raises(ToolError) as error:
            await create_mcp_server().call_tool(tool, arguments)
    finally:
        log.removeHandler(caplog.handler)
    return str(error.value), "Traceback" in caplog.text


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        # an answer to the caller: its own words, and no crash report in the server's log
        (
            GrocyResolveError("No product is named 'Milch'."),
            ("No product is named 'Milch'.", False),
        ),
        # a bug: the traceback is needed to find it
        (KeyError("bug"), ("Error calling tool 'stock_overview': 'bug'", True)),
    ],
)
async def test_only_an_unexpected_error_logs_a_traceback(monkeypatch, caplog, failure, expected):
    @asynccontextmanager
    async def fake_client():
        yield MagicMock()

    async def fail(client):
        raise failure

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)
    monkeypatch.setattr("grocy_mcp.mcp.server.stock_overview", fail)
    assert await _failing_call(caplog, "stock_overview", {}) == expected


async def test_an_argument_refused_before_grocy_is_asked_logs_no_traceback(grocy, caplog):
    data = {"entity": "products", "obj_id": 87, "data": "{}"}
    reply, traceback = await _failing_call(caplog, "entity_set_userfields", data)
    assert reply.startswith("entity_set_userfields requires") and not traceback


async def test_a_key_file_that_is_gone_while_the_server_runs_is_a_refusal(
    monkeypatch, tmp_path, caplog
):
    monkeypatch.setattr("grocy_mcp.config._load_toml", dict)
    monkeypatch.setenv("GROCY_URL", "http://grocy.test")
    monkeypatch.delenv("GROCY_API_KEY", raising=False)
    monkeypatch.setenv("GROCY_API_KEY_FILE", str(tmp_path / "gone.key"))
    reply, traceback = await _failing_call(caplog, "stock_overview", {})
    assert reply.startswith("GROCY_API_KEY_FILE cannot be read") and not traceback


@pytest.fixture
def grocy(monkeypatch, base_url, api_key, mock_api):
    """The Grocy that the server is configured for, as `mock_api` answers for it."""
    monkeypatch.setattr("grocy_mcp.config._load_toml", dict)
    monkeypatch.setenv("GROCY_URL", base_url)
    monkeypatch.setenv("GROCY_API_KEY", api_key)
    return mock_api


@pytest.mark.parametrize("given", [{"name": "Shed"}, '{"name": "Shed"}'])
async def test_an_object_is_taken_as_such_and_as_a_string_of_json(grocy, given):
    created = grocy.post("/objects/locations").respond(json={"created_object_id": "5"})

    await create_mcp_server().call_tool("entity_create", {"entity": "locations", "data": given})

    assert json.loads(created.calls.last.request.content) == {"name": "Shed"}


@pytest.mark.parametrize("given", [[{"product_id": 3}], '[{"product_id": 3}]'])
async def test_an_array_is_taken_as_such_and_as_a_string_of_json(grocy, given):
    grocy.post("/objects/recipes").respond(json={"created_object_id": 5})
    added = grocy.post("/objects/recipes_pos").respond(json={"created_object_id": "6"})

    await create_mcp_server().call_tool("recipe_create", {"name": "Soup", "ingredients": given})

    assert json.loads(added.calls.last.request.content) == {"recipe_id": 5, "product_id": 3}


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("entity_create", {"entity": "tasks", "data": "{bad"}, r"data\n.*Invalid JSON"),
        ("entity_create", {"entity": "tasks", "data": "[1]"}, r"data\n.*valid dictionary"),
        ("entity_create", {"entity": "tasks", "data": [1]}, r"data\n.*valid dictionary"),
        ("workflow_stock_apply", {"actions": "[bad"}, r"actions\n.*Invalid JSON"),
        ("workflow_stock_apply", {"actions": {"action": "open"}}, r"actions\n.*valid list"),
        ("workflow_stock_apply", {"actions": ["open"]}, r"actions\.0\n.*valid dictionary"),
    ],
)
async def test_what_is_no_object_or_array_is_refused_with_the_parameters_name(
    tool, arguments, message
):
    with pytest.raises(ValidationError, match=message):
        await create_mcp_server().call_tool(tool, arguments)


async def test_every_parameter_described_as_json_takes_it_as_such_and_as_a_string():
    for tool in await create_mcp_server().list_tools():
        for name, schema in tool.parameters["properties"].items():
            described = re.match(r"JSON (object|array)", schema.get("description", ""))
            if described:
                kinds = [option.get("type") for option in schema.get("anyOf", [schema])]
                assert [described[1], "string"] in kinds, (tool.name, name)


async def test_entity_set_userfields_tool_empty_object_returns_clear_error(grocy):
    mcp = create_mcp_server()

    with pytest.raises(Exception, match="non-empty object"):
        await mcp.call_tool(
            "entity_set_userfields", {"entity": "products", "obj_id": 87, "data": "{}"}
        )


async def test_entity_set_userfields_tool_calls_client(monkeypatch):
    mcp = create_mcp_server()

    calls = []

    @asynccontextmanager
    async def fake_client():
        class Client:
            async def update_userfields(self, entity, obj_id, data):
                calls.append((entity, obj_id, data))

        yield Client()

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    result = await mcp.call_tool(
        "entity_set_userfields",
        {"entity": "products", "obj_id": 87, "data": '{"ai_notes": "Prefer paprika flavour"}'},
    )

    assert calls == [("products", 87, {"ai_notes": "Prefer paprika flavour"})]
    assert "87" in result.content[0].text


async def test_workflow_match_products_preview_tool_returns_structured_data(monkeypatch):
    mcp = create_mcp_server()

    @asynccontextmanager
    async def fake_client():
        class Client:
            async def get_objects(self, entity: str):
                if entity == "products":
                    return [{"id": 12, "name": "Whole Milk"}]
                if entity == "product_barcodes":
                    return [{"id": 2, "product_id": 12, "barcode": "5000112637922"}]
                return []

        yield Client()

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    result = await mcp.call_tool(
        "workflow_match_products_preview",
        {"items": '[{"label": "whole milk", "quantity": 2, "barcode": "5000112637922"}]'},
    )

    preview = result.structured_content["result"]
    assert preview[0]["status"] == "matched"
    assert preview[0]["matched_product_id"] == 12


async def test_catalog_list_tool_returns_structured_data(monkeypatch):
    mcp = create_mcp_server()

    @asynccontextmanager
    async def fake_client():
        class Client:
            async def get_objects(self, entity: str):
                assert entity == "shopping_lists"
                return [{"id": 1, "name": "Weekly"}]

        yield Client()

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    result = await mcp.call_tool("catalog_list", {"entity": "shopping_lists"})

    rows = result.structured_content["result"]
    assert rows == [{"id": 1, "name": "Weekly"}]


async def test_calendar_summary_tool_returns_structured_data(monkeypatch):
    mcp = create_mcp_server()

    @asynccontextmanager
    async def fake_client():
        class Client:
            async def get_tasks(self):
                return [{"id": 1, "name": "Buy milk", "due_date": "2026-04-05"}]

            async def get_chores(self):
                return []

            async def get_batteries(self):
                return []

            async def get_objects(self, entity: str):
                if entity == "meal_plan":
                    return []
                if entity == "recipes":
                    return []
                return []

        yield Client()

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    result = await mcp.call_tool("calendar_summary", {})

    summary = result.structured_content.get("result", result.structured_content)
    assert summary["tasks"][0]["id"] == 1


def _product_client(calls):
    class Client:
        instance = "http://grocy-test/api"

        async def get_objects(self, entity, query=None):
            return {
                "quantity_units": [{"id": 3, "name": "Pack"}],
                "locations": [{"id": 2, "name": "Fridge"}],
                "product_groups": [],
                "products": [],
            }[entity]

        async def create_object(self, entity, data):
            calls.append(("create", data["name"]))
            return "77"

        async def update_userfields(self, entity, obj_id, data):
            calls.append(("userfields", obj_id, data))

    return Client()


async def test_product_create_tool_accepts_null_userfield_values_and_skips_them(monkeypatch):
    mcp = create_mcp_server()
    calls = []

    @asynccontextmanager
    async def fake_client():
        yield _product_client(calls)

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    result = await mcp.call_tool(
        "product_create",
        {
            "name": "Skyr natural",
            "stock_unit": "Pack",
            "location": "Fridge",
            "userfields": {"ai_notes": None, "bilkatogo_ids": "19753", "bilkatogo": None},
        },
    )

    payload = result.structured_content
    assert payload["created"] is True and payload["userfields_set"] == ["bilkatogo_ids"]
    assert ("userfields", 77, {"bilkatogo_ids": "19753"}) in calls


async def test_product_create_tool_with_only_null_userfields_makes_no_userfield_request(
    monkeypatch,
):
    mcp = create_mcp_server()
    calls = []

    @asynccontextmanager
    async def fake_client():
        yield _product_client(calls)

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    result = await mcp.call_tool(
        "product_create",
        {
            "name": "Plain thing",
            "stock_unit": "Pack",
            "location": "Fridge",
            "userfields": {"ai_notes": None},
        },
    )

    payload = result.structured_content
    assert payload["created"] is True and "userfields_set" not in payload
    assert not [c for c in calls if c[0] == "userfields"]


async def test_equipment_tools_read_and_write_markdown_by_default(monkeypatch):
    # an agent reads Markdown and gives it back, and Grocy gets HTML
    mcp = create_mcp_server()
    updates = []

    @asynccontextmanager
    async def fake_client():
        class Client:
            async def get_object(self, entity: str, obj_id: int):
                return {"id": obj_id, "name": "Scale", "description": "<p>Use <b>AAA</b></p>"}

            async def update_object(self, entity: str, obj_id: int, data: dict):
                updates.append((entity, obj_id, data))

        yield Client()

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    details = await mcp.call_tool("equipment_details", {"equipment": "1"})
    await mcp.call_tool("equipment_update", {"equipment": "1", "description": "Use **AA**"})

    assert details.structured_content["description"] == "Use **AAA**"
    assert updates == [("equipment", 1, {"description": "<p>Use <strong>AA</strong></p>"})]


async def test_recipe_details_tool_shows_the_description_last_as_markdown(monkeypatch):
    mcp = create_mcp_server()

    @asynccontextmanager
    async def fake_client():
        class Client:
            async def get_objects(self, entity: str, query: str | None = None):
                return []

            async def get_recipe(self, recipe_id: int):
                return {"id": 1, "name": "Pancakes", "description": "<ul><li>Mix</li></ul>"}

        yield Client()

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    result = await mcp.call_tool("recipe_details", {"recipe": "1"})

    assert result.content[0].text.endswith("  Description:\n- Mix")


@pytest.mark.parametrize(
    ("length", "description"),
    [(25, "- Mix the flour - then..."), ("full", "- Mix the flour\n- then fry it")],
)
async def test_recipe_list_tool_gives_excerpts_or_whole_markdown(monkeypatch, length, description):
    mcp = create_mcp_server()

    @asynccontextmanager
    async def fake_client():
        class Client:
            async def get_recipes(self):
                html = "<ul><li>Mix the flour</li><li>then fry it</li></ul>"
                return [{"id": 1, "name": "Pancakes", "description": html}]

        yield Client()

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)

    result = await mcp.call_tool("recipe_list", {"description_length": length})

    assert result.structured_content["result"] == [
        {"id": 1, "name": "Pancakes", "description": description}
    ]


@pytest.mark.parametrize(
    ("given", "resolved"), [(5, "5"), (5.0, "5"), ("5", "5"), ("Milk", "Milk")]
)
async def test_a_name_or_id_may_be_sent_as_a_json_number(monkeypatch, given, resolved):
    seen = []

    @asynccontextmanager
    async def fake_client():
        yield object()

    async def fake_stock_info(client, product):
        seen.append(product)
        return "ok"

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", fake_client)
    monkeypatch.setattr("grocy_mcp.mcp.server.stock_info", fake_stock_info)

    await create_mcp_server().call_tool("stock_info", {"product": given})

    assert seen == [resolved]


async def test_a_name_or_id_is_not_taken_from_true_or_false():
    with pytest.raises(ValidationError):
        await create_mcp_server().call_tool("stock_info", {"product": True})


# "name or ID" in either order, with a few words between, such as "name (e.g. "Milk") or
# numeric product ID"
_NAME_OR_ID = re.compile(
    r"\bname\b.{0,40}?\bor\b.{0,25}?\bid\b|\bid\b.{0,25}?\bor\b.{0,40}?\bname\b",
    re.DOTALL | re.IGNORECASE,
)


async def test_every_parameter_described_as_a_name_or_id_takes_a_number_too():
    for tool in await create_mcp_server().list_tools():
        for name, schema in tool.parameters["properties"].items():
            description = schema.get("description", "")
            # a JSON parameter's items are checked by their own models
            if _NAME_OR_ID.search(description) and not description.startswith("JSON"):
                types: set[str] = set()
                for option in schema.get("anyOf", [schema]):
                    kind = option.get("type")
                    types.update(kind if isinstance(kind, list) else [kind])
                assert "integer" in types, (tool.name, name)


async def test_every_tool_is_tagged_only_with_known_toolsets():
    from grocy_mcp.mcp.server import TOOLSETS

    for tool in await create_mcp_server().list_tools():
        assert tool.tags and tool.tags <= {"core", *TOOLSETS}, tool.name


_TAKING_AWAY = ("delete", "remove", "clear", "undo", "consume", "apply", "inventory", "update")
_ONLY_READING = ("_list", "_details", "_view", "_preview", "_overdue", "_due", "_history")


async def test_annotations_agree_with_what_each_tool_name_says_it_does():
    for tool in await create_mcp_server().list_tools():
        assert tool.annotations is not None, tool.name
        # As a client receives them
        hints = tool.annotations.model_dump(by_alias=True)
        # Only the barcode lookup has Grocy reach beyond itself, to the internet
        assert hints["openWorldHint"] is (tool.name == "product_barcode_lookup"), tool.name
        words = tool.name.split("_")
        if tool.name.endswith(_ONLY_READING) and "add" not in words:
            assert hints["readOnlyHint"] is True, tool.name
        elif any(word in words for word in _TAKING_AWAY):
            assert hints["readOnlyHint"] is False, tool.name
            # An apply step may only add, as the meal-plan shopping one does
            if "apply" not in words:
                assert hints["destructiveHint"] is True, tool.name


async def _offered(*toolsets: str) -> set[str]:
    return {
        tool.name for tool in await create_mcp_server(toolsets=frozenset(toolsets)).list_tools()
    }


async def test_toolsets_offer_only_their_tools_and_the_core_ones():
    names = await _offered("chore")

    assert "chore_execute" in names and "discover_candidates" in names
    assert "system_info" in names
    assert "stock_add" not in names and "entity_delete" not in names


async def test_a_toolset_also_offers_the_tools_of_other_groups_that_work_on_it():
    shopping = await _offered("shopping-list")
    stock = await _offered("stock")

    assert {"recipe_add_to_shopping_list", "meal_plan_add_to_shopping_list"} <= shopping
    assert "workflow_shopping_reconcile_apply" in shopping and "recipe_consume" not in shopping
    assert {"product_create", "location_list", "workflow_stock_intake_apply"} <= stock
    assert "recipe_list" not in stock and "print_product_label" not in stock


@pytest.mark.parametrize(
    ("argv", "env", "expected"),
    [
        ([], None, None),
        (["--toolsets", " Stock, shopping-list "], None, frozenset({"stock", "shopping-list"})),
        ([], "recipe", frozenset({"recipe"})),
        (["--toolsets", "task"], "recipe", frozenset({"task"})),  # the option wins
    ],
)
def test_main_takes_the_toolsets_from_the_option_or_the_environment(
    monkeypatch, argv, env, expected
):
    created = {}
    monkeypatch.setattr(
        "grocy_mcp.mcp.server.create_mcp_server",
        lambda **kwargs: created.update(kwargs) or MagicMock(),
    )
    monkeypatch.setattr("grocy_mcp.mcp.server._check_key_at_start", lambda: None)
    if env is None:
        monkeypatch.delenv("GROCY_MCP_TOOLSETS", raising=False)
    else:
        monkeypatch.setenv("GROCY_MCP_TOOLSETS", env)
    monkeypatch.setattr("sys.argv", ["grocy-mcp", *argv])

    main()

    assert created["toolsets"] == expected


def test_main_refuses_an_unknown_toolset(monkeypatch):
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--toolsets", "stock,pantry"])

    with pytest.raises(SystemExit, match="Unknown toolset 'pantry'. Toolsets: stock, product"):
        main()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (" ", None),
        (" grocy.example.com , *.lan ", ["grocy.example.com", "*.lan"]),
        ("*", ["*"]),
        ("fe80::1,[::1]", ["fe80::1", "[::1]"]),
        ("grocy_mcp", ["grocy_mcp"]),  # a Compose service name
    ],
)
def test_allowed_hosts_are_comma_separated_names(value, expected):
    assert parse_allowed_hosts(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "grocy.example.com:8443",
        "[::1]:8000",
        "https://grocy.example.com",
        "grocy.example.com/mcp",
        "grocy.example.com,,other.example.com",
        "grocy example.com",
        "[ab]c.example.com",
    ],
)
def test_an_allowed_host_with_a_port_scheme_or_path_is_refused(value):
    """FastMCP strips a port from the name too, so with a port it would allow every port."""
    with pytest.raises(ValueError, match="host names"):
        parse_allowed_hosts(value)


async def _status_for_host(allowed_hosts: list[str] | None, host: str) -> int:
    """The status a server bound to all interfaces answers a request with this Host."""
    kwargs = http_guard(allowed_hosts)
    app = create_mcp_server().http_app(
        path="/mcp",
        stateless_http=True,
        host_origin_protection=kwargs.get("host_origin_protection", False),
        allowed_hosts=kwargs.get("allowed_hosts"),
    )
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://0.0.0.0:8000") as client:
        response = await client.get("/mcp", headers={"Host": host})
    return response.status_code


@pytest.mark.parametrize(
    ("allowed_hosts", "host", "refused"),
    [
        (None, "anything.example.com", False),  # FastMCP checks a loopback bind only
        (["grocy.example.com"], "grocy.example.com:443", False),
        (["grocy.example.com"], "127.0.0.1:8000", False),
        (["grocy.example.com"], "evil.example.com", True),
        (["*.example.com"], "grocy.example.com", False),
        (["*.example.com"], "example.com", True),
        (["*"], "anything.example.com", False),
    ],
)
async def test_allowed_hosts_are_checked_at_any_bind_address(allowed_hosts, host, refused):
    assert (await _status_for_host(allowed_hosts, host) == 421) is refused


def test_allowed_hosts_are_refused_when_fastmcp_is_told_to_check_nothing(monkeypatch):
    monkeypatch.setattr(fastmcp.settings, "http_host_origin_protection", False)
    with pytest.raises(ValueError, match="FASTMCP_HTTP_HOST_ORIGIN_PROTECTION"):
        http_guard(["grocy.example.com"])


async def test_allowed_hosts_join_those_fastmcp_is_configured_with(monkeypatch):
    monkeypatch.setattr(fastmcp.settings, "http_allowed_hosts", ["proxy.example.com"])
    assert await _status_for_host(["grocy.example.com"], "proxy.example.com") != 421
    assert await _status_for_host(["grocy.example.com"], "grocy.example.com") != 421


@pytest.mark.parametrize(
    ("argv", "env", "expected"),
    [
        ([], None, None),
        ([], "grocy.example.com", ["grocy.example.com"]),
        (["--allowed-hosts", "a.example.com"], "b.example.com", ["a.example.com"]),
    ],
)
def test_main_takes_the_allowed_hosts_from_the_option_or_the_environment(
    monkeypatch, argv, env, expected
):
    server = MagicMock()
    monkeypatch.setattr("grocy_mcp.mcp.server.create_mcp_server", lambda **_: server)
    monkeypatch.setattr("grocy_mcp.mcp.server._check_key_at_start", lambda: None)
    monkeypatch.setattr(fastmcp.settings, "http_allowed_hosts", None)
    if env is None:
        monkeypatch.delenv("GROCY_MCP_ALLOWED_HOSTS", raising=False)
    else:
        monkeypatch.setenv("GROCY_MCP_ALLOWED_HOSTS", env)
    monkeypatch.setattr(
        "sys.argv",
        ["grocy-mcp", "--transport", "streamable-http", "--auth", "shared", *argv],
    )

    main()

    assert server.run.call_args.kwargs.get("allowed_hosts") == expected


def test_main_refuses_allowed_hosts_over_stdio(monkeypatch):
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--allowed-hosts", "grocy.example.com"])
    with pytest.raises(SystemExit, match="HTTP transport only"):
        main()


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_clients_are_told_the_version_of_the_installed_package(mode):
    """FastMCP, given no version, reports its own; the MCP protocol eras carry it apart."""
    async with Client(create_mcp_server(), mode=mode) as client:
        assert client.server_info.version == metadata.version("grocy-mcp-ng")


def test_the_server_prints_its_version(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["grocy-mcp", "--version"])
    with pytest.raises(SystemExit) as stopped:
        main()
    assert stopped.value.code == 0
    assert capsys.readouterr().out == f"grocy-mcp-ng {metadata.version('grocy-mcp-ng')}\n"


async def test_entity_list_and_details_tools_filter_and_return_the_record(
    monkeypatch, base_url, api_key, mock_api
):
    @asynccontextmanager
    async def grocy_client():
        async with GrocyClient(base_url, api_key) as client:
            yield client

    monkeypatch.setattr("grocy_mcp.mcp.server._get_client", grocy_client)
    rows = mock_api.get("/objects/recipes_pos").mock(
        return_value=httpx.Response(200, json=[{"id": 4, "recipe_id": 2, "product_id": 5}])
    )
    mock_api.get("/objects/recipes_pos/4").mock(
        return_value=httpx.Response(
            200, json={"id": 4, "recipe_id": 2, "product_id": 5, "userfields": None}
        )
    )
    mcp = create_mcp_server()

    listed = await mcp.call_tool(
        "entity_list",
        {"entity": "recipes_pos", "query": ["recipe_id=2", "product_id=5"], "limit": 1},
    )
    details = await mcp.call_tool("entity_details", {"entity": "recipes_pos", "obj_id": 4})

    assert rows.calls.last.request.url.params.get_list("query[]") == ["recipe_id=2", "product_id=5"]
    assert "[4]" in listed.content[0].text
    assert details.structured_content == {
        "id": 4,
        "recipe_id": 2,
        "product_id": 5,
        "userfields": None,
    }
