"""Tests for configuration loading."""

import os
from unittest.mock import patch

import pytest

from grocy_mcp.config import load_config, load_url, url_to_show
from grocy_mcp.exceptions import GrocyConfigError


def test_config_from_env():
    with patch.dict(os.environ, {"GROCY_URL": "http://localhost:9192", "GROCY_API_KEY": "testkey"}):
        config = load_config()
    assert config.url == "http://localhost:9192"
    assert config.api_key == "testkey"


def test_config_missing_url_raises():
    with patch.dict(os.environ, {}, clear=True):
        try:
            load_config()
            assert False, "Should have raised"
        except ValueError as e:
            assert "GROCY_URL" in str(e)
            assert "--url" not in str(e)


def test_config_missing_api_key_raises():
    with patch.dict(os.environ, {"GROCY_URL": "http://localhost:9192"}, clear=True):
        try:
            load_config()
            assert False, "Should have raised"
        except ValueError as e:
            assert "GROCY_API_KEY" in str(e)
            assert "--api-key" not in str(e)


def test_config_overrides():
    with patch.dict(os.environ, {"GROCY_URL": "http://env-url", "GROCY_API_KEY": "envkey"}):
        config = load_config(url="http://override-url")
    assert config.url == "http://override-url"
    assert config.api_key == "envkey"


@pytest.fixture
def no_config_file(monkeypatch):
    monkeypatch.setattr("grocy_mcp.config._load_toml", dict)


@pytest.fixture
def key_file(tmp_path):
    path = tmp_path / "grocy.key"
    path.write_text("file-key\n", encoding="utf-8")
    return path


def _env(**values: str) -> dict[str, str]:
    return {"GROCY_URL": "http://grocy", **values}


def test_key_from_a_file_without_its_trailing_newline(no_config_file, key_file):
    with patch.dict(os.environ, _env(GROCY_API_KEY_FILE=str(key_file)), clear=True):
        config = load_config()
    assert (config.api_key, config.key_source) == ("file-key", "GROCY_API_KEY_FILE")


def test_key_sources_in_order(monkeypatch, key_file):
    monkeypatch.setattr("grocy_mcp.config._load_toml", lambda: {"api_key": "toml-key"})
    with patch.dict(os.environ, _env(), clear=True):
        assert load_config().key_source == "config file"
    with patch.dict(os.environ, _env(GROCY_API_KEY_FILE=str(key_file)), clear=True):
        assert load_config().api_key == "file-key"
    with patch.dict(os.environ, _env(GROCY_API_KEY="env-key"), clear=True):
        assert load_config().api_key == "env-key"
        config = load_config(api_key="arg-key")
    assert (config.api_key, config.key_source) == ("arg-key", "--api-key")


def test_key_and_key_file_together_are_refused(no_config_file, key_file):
    env = _env(GROCY_API_KEY="env-key", GROCY_API_KEY_FILE=str(key_file))
    with patch.dict(os.environ, env, clear=True), pytest.raises(ValueError, match="Both"):
        load_config()


@pytest.mark.parametrize("content", [None, "", "\n"])
def test_a_missing_or_empty_key_file_is_refused(no_config_file, tmp_path, content):
    path = tmp_path / "grocy.key"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    env = _env(GROCY_API_KEY_FILE=str(path))
    with patch.dict(os.environ, env, clear=True), pytest.raises(ValueError, match="FILE"):
        load_config()


@pytest.mark.parametrize(
    "url",
    [
        "http://a:b",
        "http://a:b/secret-key",
        "secret-key",
        "localhost:9283",
        "http://",
        "https://:80",
    ]
    + ["ftp://grocy", "http://my grocy", "http://[::1"],
)
def test_a_url_that_cannot_work_is_refused_without_quoting_it(url):
    with pytest.raises(GrocyConfigError, match="URL is not valid") as error:
        load_url(url)
    assert "secret-key" not in str(error.value)


@pytest.mark.parametrize(
    "url",
    ["http://grocy_app:80", "HTTPS://Grocy.example.com/sub", "http://[::1]:9283", "http://büro/a b"]
    + ["http://user:secret@grocy"],
)
def test_an_unusual_but_working_url_is_taken(url):
    assert load_url(f" {url}/\n") == url


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("http://grocy:9283/sub", "http://grocy:9283/sub"),
        ("http://user@grocy", "http://***@grocy"),
        ("http://:pw@grocy", "http://:***@grocy"),
        ("https://user:p%40w%3A@[::1]:9283/sub", "https://***:***@[::1]:9283/sub"),
    ],
)
def test_a_url_is_shown_with_its_user_name_and_password_masked(url, shown):
    assert url_to_show(url) == shown


@pytest.mark.parametrize(
    ("content", "said"),
    [
        (b"[secret-key]\n[secret-key]\n", "is not valid TOML (at line 2"),
        (b"[grocy]\napi_key = secret-key\n", "is not valid TOML (at line 2"),
        (b'[grocy]\napi_key = "secret-key\xff"\n', "cannot be read: UnicodeDecodeError"),
        (b'grocy = "secret-key"\n', "grocy must be a table"),
    ],
)
def test_an_unusable_config_file_is_named_without_quoting_it(monkeypatch, tmp_path, content, said):
    monkeypatch.setattr("grocy_mcp.config.user_config_dir", lambda name: str(tmp_path))
    path = tmp_path / "config.toml"
    path.write_bytes(content)
    with pytest.raises(GrocyConfigError) as error:
        load_config(url="http://grocy", api_key="x")
    message = str(error.value)
    assert str(path) in message and said in message and "secret-key" not in message


def test_the_key_stays_out_of_the_config_repr(no_config_file):
    with patch.dict(os.environ, _env(GROCY_API_KEY="secret-key"), clear=True):
        assert "secret-key" not in repr(load_config())
