"""Configuration loading from explicit overrides, env vars, and TOML files."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import httpx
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
    try:
        if not config_path.exists():
            return {}
        with open(config_path, "rb") as f:
            table = tomllib.load(f).get("grocy", {})
    except tomllib.TOMLDecodeError as e:
        # only the place: the parser's own words can quote the file, which holds the key
        place = re.search(r" \(at [^()]*\)$", str(e))
        raise GrocyConfigError(
            f"The config file {config_path} is not valid TOML{place[0] if place else ''}."
        ) from None
    except (OSError, UnicodeDecodeError) as e:
        raise GrocyConfigError(
            f"The config file {config_path} cannot be read: {type(e).__name__}."
        ) from None
    if not isinstance(table, dict):
        raise GrocyConfigError(
            f"In the config file {config_path}, grocy must be a table: a line [grocy] with url and "
            "api_key below it."
        )
    return table


def _checked_url(value: object) -> str:
    """The configured Grocy URL without spaces around it or a slash at its end.

    The errors do not quote it: a URL can hold a password, and a mistaken one the API key.
    """
    if not value:
        raise GrocyConfigError(
            "Grocy URL not configured. Set the GROCY_URL environment variable "
            "or add url to the config file."
        )
    text = str(value).strip()
    try:
        url = httpx.URL(text)
        # httpx escapes what a host name cannot hold; only an IPv6 address may have a "%"
        host_ok = bool(url.host) and ("%" not in url.host or ":" in url.host)
        valid = url.scheme in ("http", "https") and host_ok
    except httpx.InvalidURL:
        valid = False
    if not valid:
        raise GrocyConfigError(
            "The Grocy URL is not valid. It takes http:// or https://, a host and, where needed, a "
            "port number and a path, such as https://grocy.example.com or http://192.168.1.5:9283."
        )
    return text.rstrip("/")


def url_to_show(url: str) -> str:
    """A configured URL for a log line or an error: `***` for each of user name and password."""
    parsed = httpx.URL(url)
    masked = {part: "***" for part in ("username", "password") if getattr(parsed, part)}
    return str(parsed.copy_with(**masked))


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
        GrocyConfigError: No URL is configured, or not a valid one.
    """
    return _checked_url(url or os.environ.get("GROCY_URL") or _load_toml().get("url"))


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
        GrocyConfigError: The URL, the key, its environment variables or the config file is
            missing or not usable. The message never contains the key.
    """
    toml = _load_toml()

    resolved_url = _checked_url(url or os.environ.get("GROCY_URL") or toml.get("url"))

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

    return Config(url=resolved_url, api_key=found[0], key_source=found[1])
