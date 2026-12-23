"""Checks between the container image and the rest of the project that can drift apart.

The image itself is built and smoke-tested by the gate's `image` job and again by the Container
image workflow before it publishes. These tests catch, without Docker, what an ordinary change
elsewhere can break: a default command the server no longer accepts, a build context that leaves
out a file the build copies, a Python bump made in one place only, a workflow that installs a uv
of its own.
"""

import json
import re
from pathlib import Path
from unittest.mock import MagicMock

from grocy_mcp.mcp.server import main

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text()


def _instruction(name: str) -> str:
    matches = re.findall(rf"^{name}\s+(.*)$", DOCKERFILE, flags=re.MULTILINE)
    assert matches, f"Dockerfile has no {name}"
    return matches[-1]  # the last stage is the runtime image


def test_default_command_is_accepted_by_the_server(monkeypatch):
    server = MagicMock()
    monkeypatch.setattr("grocy_mcp.mcp.server.create_mcp_server", lambda **_: server)
    monkeypatch.setattr("grocy_mcp.mcp.server._check_passthrough_start", lambda: "http://grocy")
    entrypoint = json.loads(_instruction("ENTRYPOINT"))
    command = json.loads(_instruction("CMD"))
    assert entrypoint == ["grocy-mcp"]
    monkeypatch.setattr("sys.argv", [*entrypoint, *command])

    main()

    server.run.assert_called_once_with(
        transport="streamable-http", host="0.0.0.0", port=8000, path="/mcp", stateless_http=True
    )


def test_dockerignore_keeps_everything_the_wheel_build_copies():
    ignored = {
        line.strip().rstrip("/")
        for line in (ROOT / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }
    copied = re.findall(r"^COPY (?!--from)(.+?)\s+\S+$", DOCKERFILE, flags=re.MULTILINE)
    needed = {path.strip("./") or "." for line in copied for path in line.split()}
    assert needed >= {"pyproject.toml", "uv.lock", "README.md", "LICENSE", "src"}
    assert not (needed & ignored), f"in both COPY and .dockerignore: {needed & ignored}"


def test_testbed_runs_on_the_python_the_image_has():
    gate = (ROOT / ".github" / "workflows" / "gate.yml").read_text()
    pyproject = (ROOT / "pyproject.toml").read_text()
    bases = set(re.findall(r"^FROM python:(\d+\.\d+)-slim@sha256:", DOCKERFILE, flags=re.MULTILINE))
    assert len(bases) == 1, f"the stages must share one digest-pinned python image, found {bases}"
    (image_python,) = bases
    assert f'\n  IMAGE_PYTHON_VERSION: "{image_python}"\n' in gate
    testbed_job = gate.split("\n  testbed:\n")[1].split("\n  build:\n")[0]
    assert "python-version: ${{ env.IMAGE_PYTHON_VERSION }}" in testbed_job
    assert f"Programming Language :: Python :: {image_python}" in pyproject


def test_workflows_take_their_uv_from_the_lock():
    lock = (ROOT / "uv.lock").read_text()
    assert re.search(r'^name = "uv"\nversion = "\d+\.\d+\.\d+"$', lock, flags=re.MULTILINE)
    uses = 0
    for workflow in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        steps = workflow.read_text().split("uses: astral-sh/setup-uv@")[1:]
        for step in steps:
            inputs = step.split("\n      - ")[0]
            assert "version-file: uv.lock" in inputs, workflow.name
            assert "version:" not in inputs.replace("python-version:", ""), workflow.name
        uses += len(steps)
    assert uses, "no workflow sets up uv any more"
