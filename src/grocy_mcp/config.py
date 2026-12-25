"""Configuration loading from explicit overrides, env vars, and TOML files."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from platformdirs import user_config_dir

from grocy_mcp.exceptions import GrocyConfigError


@dataclass(frozen=True)
class Config:
    url: str
    api_key: str = field(repr=False)
    # Where the key came from, safe to log: "--api-key", "GROCY_API_KEY", "GROCY_API_KEY_FILE"
    # or "config file". Never the key itself.
    key_source: str


def _load_toml() -> dict:
    config_path = Path(user_config_dir("grocy-mcp")) / "config.toml"
    if config_path.exists():
        with open(config_path, "rb") as f:
            data = tomllib.load(f)
        return data.get("grocy", {})
    return {}


def _key_from_env() -> tuple[str, str] | None:
    """The key from `GROCY_API_KEY` or the file `GROCY_API_KEY_FILE` names, with its source."""
    key = os.environ.get("GROCY_API_KEY")
    path = os.environ.get("GROCY_API_KEY_FILE")
    if key and path:
        raise GrocyConfigError(
            "Both GROCY_API_KEY and GROCY_API_KEY_FILE are set. Set only one of them."
        )
    if key:
        return key, "GROCY_API_KEY"
    if not path:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        # the error names the variable and the kind of failure, never the file's content
        raise GrocyConfigError(
            f"GROCY_API_KEY_FILE cannot be read: {type(e).__name__}. It must name a file that "
            "holds only the API key."
        ) from None
    key = text.rstrip("\r\n")
    if not key.strip():
        raise GrocyConfigError("GROCY_API_KEY_FILE names an empty file. It must hold the API key.")
    return key, "GROCY_API_KEY_FILE"


def load_url(url: str | None = None) -> str:
    """The Grocy URL alone, for a server that holds no key (`--auth passthrough`).

    Raises:
        GrocyConfigError: No URL is configured.
    """
    resolved = url or os.environ.get("GROCY_URL") or _load_toml().get("url")
    if not resolved:
        raise GrocyConfigError(
            "Grocy URL not configured. Set the GROCY_URL environment variable "
            "or add url to the config file."
        )
    return resolved.rstrip("/")


def configured_key_sources() -> list[str]:
    """The names of the key sources that are set, never their values: for a server that must
    hold no key."""
    sources = [name for name in ("GROCY_API_KEY", "GROCY_API_KEY_FILE") if os.environ.get(name)]
    if _load_toml().get("api_key"):
        sources.append("config file")
    return sources


def load_config(
    url: str | None = None,
    api_key: str | None = None,
) -> Config:
    """Load config with priority: explicit args > env vars > TOML file.

    The key comes from the first of `api_key`, `GROCY_API_KEY` or `GROCY_API_KEY_FILE` (both
    set is an error), and the config file's `api_key`. `Config.key_source` names the one
    used.

    Raises:
        GrocyConfigError: The URL or the key is missing, or the key's environment variables are not
            usable. The message never contains the key.
    """
    toml = _load_toml()

    resolved_url = url or os.environ.get("GROCY_URL") or toml.get("url")
    if not resolved_url:
        raise GrocyConfigError(
            "Grocy URL not configured. Set the GROCY_URL environment variable "
            "or add url to the config file."
        )

    found: tuple[str, str] | None
    if api_key:
        found = api_key, "--api-key"
    else:
        found = _key_from_env()
        if found is None and toml.get("api_key"):
            found = str(toml["api_key"]), "config file"
    if found is None:
        raise GrocyConfigError(
            "Grocy API key not configured. Set the GROCY_API_KEY or GROCY_API_KEY_FILE "
            "environment variable, or add api_key to the config file."
        )

    return Config(url=resolved_url.rstrip("/"), api_key=found[0], key_source=found[1])
