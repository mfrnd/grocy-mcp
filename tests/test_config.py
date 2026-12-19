"""Tests for configuration loading."""

import logging
import os
from unittest.mock import patch

import pytest

from grocy_mcp.config import load_config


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


def test_the_key_stays_out_of_the_config_repr(no_config_file):
    with patch.dict(os.environ, _env(GROCY_API_KEY="secret-key"), clear=True):
        assert "secret-key" not in repr(load_config())


def test_server_logs_the_key_source_not_the_key(no_config_file, key_file, caplog, monkeypatch):
    from grocy_mcp.mcp import server

    monkeypatch.setattr(server._log, "propagate", True)
    monkeypatch.setattr(server._log, "handlers", [logging.NullHandler()])
    monkeypatch.setattr(server._log, "level", logging.INFO)
    env = _env(GROCY_API_KEY_FILE=str(key_file))
    with caplog.at_level(logging.INFO, logger="grocy_mcp"), patch.dict(os.environ, env, clear=True):
        server._log_key_source()
    assert caplog.messages == ["Grocy API key from GROCY_API_KEY_FILE"]
    assert "file-key" not in caplog.text
