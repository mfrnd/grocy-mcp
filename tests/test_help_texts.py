"""The help of a tool and of its command, which are written apart and say the same."""

from __future__ import annotations

import re
from os.path import commonprefix
from typing import Any

from typer.main import get_command

from grocy_mcp.cli.app import app
from grocy_mcp.mcp.server import create_mcp_server

# Words that only one side has, wherever they stand, and why. They are left out of the comparison.
ONE_SIDED = {
    r" With --json\b.*": "what a command prints with --json, at the end of its text",
    r" --best-match does not apply\.?": "an option of the CLI",
    r"; plain by default, Grocy's own value with --json": "the CLI's own default",
    r" \(the default\)": "the tool's own default",
    r", so confirm with the user before using it": "advice to an agent",
    r" with the user": "advice to an agent",
    r"(?<= )'(?=[\[{])|(?<=[\]}])'": "the quotes a shell needs around JSON",
}

# Parameters whose texts differ, or that one side does not have, and why.
SWITCH = "an on/off pair of options in the CLI, true or false in the tool"
REPEATED = "an option given several times in the CLI, a list or an object in the tool"
DIFFERENT = {
    "stock_edit_entry.open": SWITCH,
    "product_list.fields": REPEATED,
    "product_list.userfields_set": REPEATED,
    "product_list.userfields_match": REPEATED,
    "product_list.userfields_contains": REPEATED,
    "chore_create.weekdays": REPEATED,
    "entity_list.query": REPEATED,
    "file_upload.content_base64": "the command takes the path of a file instead",
    "file_download.output": "only the command writes a file",
    "catalog_list.description_length": "only the command shortens descriptions",
}

# Parameters of the CLI that the tool has under another name.
RENAMED = {"weekday": "weekdays", "path": "content_base64"}


def _plain(text: str, names: dict[str, str]) -> str:
    """The text without markup, line breaks and what only one side has.

    `names` maps each spelling of a parameter in the CLI, such as `--field`, to its name.
    """
    for spelling, name in names.items():
        text = re.sub(rf"(?<![\w-]){re.escape(spelling)}(?![\w-])", name, text)
    text = " ".join(text.replace("`", "").split())
    for words in ONE_SIDED:
        text = re.sub(words, "", text)
    return text.rstrip(".")


async def _tool_texts() -> dict[str, str]:
    """The description of every tool (`stock_add`) and of its parameters (`stock_add.amount`)."""
    texts = {}
    for tool in await create_mcp_server().list_tools():
        texts[tool.name] = _plain(tool.description or "", {})
        for name, schema in tool.parameters["properties"].items():
            texts[f"{tool.name}.{name}"] = _plain(schema.get("description", ""), {})
    return texts


def _command_texts() -> dict[str, str]:
    """The help of every command and of its parameters, under the names of the tools."""
    texts = {}
    groups: Any = get_command(app)
    for group, commands in groups.commands.items():
        for command, info in commands.commands.items():
            tool = f"{group}_{command}".replace("-", "_")
            helps: dict[str, str] = {}
            names: dict[str, str] = {}
            for param in info.params:
                if param.name == "help":
                    continue
                name = RENAMED.get(param.name, param.name)
                helps[name] = param.help or ""
                if param.param_type_name == "argument":
                    names[param.name.upper()] = name
                else:
                    names.update((option, name) for option in param.opts if option[:2] == "--")
            texts[tool] = _plain(info.help or "", names)
            texts |= {f"{tool}.{name}": _plain(text, names) for name, text in helps.items()}
    return texts


async def test_a_tool_and_its_command_say_the_same():
    tools, commands = await _tool_texts(), _command_texts()
    differing = {
        key for key in tools.keys() | commands.keys() if tools.get(key) != commands.get(key)
    }
    unexpected = ""
    for key in sorted(differing - DIFFERENT.keys()):
        tool, command = tools.get(key, "(not there)"), commands.get(key, "(not there)")
        start = max(0, len(commonprefix([tool, command])) - 40)  # a little before they part
        unexpected += (
            f"\n\n{key}, from character {start}\n  tool:    {tool[start : start + 160]}"
            f"\n  command: {command[start : start + 160]}"
        )
    assert not unexpected, (
        "The help of a tool in mcp/server.py and of its command in cli/app.py differ. Change one "
        "to say what the other says. Only where the tool and the command really work differently, "
        f"add the difference to DIFFERENT or ONE_SIDED in this file, with the reason.{unexpected}"
    )
    settled = sorted(DIFFERENT.keys() - differing)
    assert not settled, f"No longer different; remove from DIFFERENT in this file: {settled}"
