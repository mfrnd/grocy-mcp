"""The version is set in one place, `pyproject.toml`."""

from __future__ import annotations

import tomllib
from importlib import metadata
from pathlib import Path

import grocy_mcp

ROOT = Path(__file__).resolve().parents[1]


def _declared() -> str:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version: str = project["project"]["version"]
    return version


def test_installed_version_is_the_declared_one():
    assert metadata.version("grocy-mcp") == _declared()


def test_lock_holds_the_declared_version():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    (own,) = [package for package in lock["package"] if package["name"] == "grocy-mcp"]
    assert own["version"] == _declared()


def test_package_keeps_no_second_copy():
    assert not hasattr(grocy_mcp, "__version__")
