"""Guards the container image's contract with the rest of the project.

The image itself is built and smoke-tested by the gate's `image` job and again by the Container
image workflow before it publishes; these tests catch the cheap mistakes earlier: a default command
the server no longer accepts, or a build context that leaves out a file the wheel build needs.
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
    monkeypatch.setattr("grocy_mcp.mcp.server.create_mcp_server", lambda: server)
    entrypoint = json.loads(_instruction("ENTRYPOINT"))
    command = json.loads(_instruction("CMD"))
    assert entrypoint == ["grocy-mcp"]
    monkeypatch.setattr("sys.argv", [*entrypoint, *command])

    main()

    server.run.assert_called_once_with(
        transport="streamable-http", host="0.0.0.0", port=8000, path="/mcp", stateless_http=True
    )


def test_exposed_port_matches_the_default_command():
    command = json.loads(_instruction("CMD"))
    assert _instruction("EXPOSE") == command[command.index("--port") + 1]


def test_image_runs_as_a_non_root_user():
    assert _instruction("USER") not in {"root", "0"}


def test_entry_points_the_image_relies_on_exist():
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert 'grocy-mcp = "grocy_mcp.mcp.server:main"' in pyproject
    assert 'grocy = "grocy_mcp.cli.app:main"' in pyproject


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


def test_workflow_publishes_both_architectures_only_from_main_and_version_tags():
    workflow = (ROOT / ".github" / "workflows" / "docker.yml").read_text()
    assert "linux/amd64,linux/arm64" in workflow
    # pull requests are the gate's to build; nothing here runs for one
    assert "pull_request" not in workflow
    # one condition decides publishing, and everything that publishes or logs in uses it
    assert "github.ref == 'refs/heads/main'" in workflow
    assert "startsWith(github.ref, 'refs/tags/v')" in workflow
    assert workflow.count("env.PUBLISH == 'true'") == 4  # login, name, push, summary
    for line in workflow.splitlines():
        if line.strip().startswith("push: "):
            assert line.strip() == "push: ${{ env.PUBLISH == 'true' }}", line


def test_release_tags_do_not_move_latest():
    workflow = (ROOT / ".github" / "workflows" / "docker.yml").read_text()
    # metadata-action adds `latest` to stable semver tags unless flavor says otherwise
    assert re.search(r"flavor:\s*\|\s*\n\s*latest=false", workflow)
    # and `latest` is still produced explicitly, for the default branch only
    assert "type=raw,value=latest,enable={{is_default_branch}}" in workflow


def test_docs_explain_that_the_image_namespace_is_the_repository_owner():
    page = (ROOT / "docs" / "container.md").read_text()
    section = page.split("## Name and tags")[1].split("\n## ")[0]
    flat = " ".join(section.split())
    assert "ghcr.io/<owner>/grocy-mcp" in flat and "a fork publishes under its own owner" in flat
    assert "a release tag does not move it" in flat


def test_testbed_runs_on_the_python_the_image_has():
    gate = (ROOT / ".github" / "workflows" / "gate.yml").read_text()
    pyproject = (ROOT / "pyproject.toml").read_text()
    bases = set(re.findall(r"^FROM python:(\d+\.\d+)-slim@sha256:", DOCKERFILE, flags=re.MULTILINE))
    assert len(bases) == 1, f"both stages must use one digest-pinned python image, found {bases}"
    (image_python,) = bases
    assert f'\n  IMAGE_PYTHON_VERSION: "{image_python}"\n' in gate
    testbed_job = gate.split("\n  testbed:\n")[1].split("\n  build:\n")[0]
    assert "python-version: ${{ env.IMAGE_PYTHON_VERSION }}" in testbed_job
    assert f"Programming Language :: Python :: {image_python}" in pyproject


def test_gate_builds_and_runs_the_image_as_the_publishing_workflow_does():
    workflows = ROOT / ".github" / "workflows"
    gate = (workflows / "gate.yml").read_text()
    image_job = gate.split("\n  image:\n")[1].split("\n  passed:\n")[0]
    smoke = "run: bash .github/scripts/smoke-image.sh grocy-mcp:smoke"
    assert smoke in image_job and smoke in (workflows / "docker.yml").read_text()
    assert "platforms: linux/amd64,linux/arm64" in image_job
    assert "push: false" in image_job and "push: true" not in image_job
    assert "needs: [lint, types, test, testbed, build, image]" in gate
    assert (ROOT / ".github" / "scripts" / "smoke-image.sh").is_file()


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
    assert uses == 6


def test_image_is_built_with_the_uv_the_lock_pins():
    # one uv image, used only to read the lock; Dependabot does not move it
    (stage,) = re.findall(
        r"^FROM ghcr\.io/astral-sh/uv:\S+@sha256:[0-9a-f]{64} AS (\w+)$",
        DOCKERFILE,
        flags=re.MULTILINE,
    )
    assert stage == "bootstrap"
    flat = " ".join(DOCKERFILE.replace("\\\n", " ").split())
    # the bootstrap is mounted for the one step that reads the lock, and copied nowhere
    mount = "RUN --mount=type=bind,from=bootstrap,source=/uv,target=/usr/local/bin/uv-bootstrap"
    assert f"{mount} uv-bootstrap export --frozen --only-group ci --no-emit-project" in flat
    assert "pip install --no-cache-dir --require-hashes --no-deps -r /tmp/uv.txt" in flat
    assert "--from=bootstrap" not in flat
    assert flat.count("uv-bootstrap") == 2
    dependabot = (ROOT / ".github" / "dependabot.yml").read_text()
    assert "      - dependency-name: astral-sh/uv\n" in dependabot
    assert 'ci = ["uv' in (ROOT / "pyproject.toml").read_text()
