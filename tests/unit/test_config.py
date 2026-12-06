"""Tests of ``config show`` (DEV-18.6): the effective settings, run as a command.

Ported from Hydrolog's ``tests/unit/test_config.py`` to the toy tool: its own
variables are ``TOY_*``, its section of ``nogat.toml`` is ``[toy]`` and its credentials
are the server's ``TOY_API_KEY``/``TOY_API_KEY_FILE``, then its own
``TOY_ADMIN_API_KEY``/``TOY_ADMIN_API_KEY_FILE`` (``Tool.credentials``).
"""

from __future__ import annotations

import json
from typing import Any

import platformdirs
import pytest

from nogat_core import InvalidParameterError
from tests.toy import TOOL

CREDENTIALS = (
    "TOY_API_KEY",
    "TOY_API_KEY_FILE",
    "TOY_ADMIN_API_KEY",
    "TOY_ADMIN_API_KEY_FILE",
)


def _show() -> dict[str, Any]:
    document = json.loads(TOOL.run_command("config show", {}).to_json())
    assert document["status"] == "ok"
    result: dict[str, Any] = document["result"]
    return result


def _settings(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in result["settings"]}


def _setting(key: str, value: str, source: str, detail: str | None) -> dict[str, Any]:
    return {"key": key, "value": value, "source": source, "detail": detail}


class TestConfigShow:
    """The report of the settings, their sources, the credentials and the store."""

    def test_the_document_keys(self):
        result = _show()
        assert result["schema"] == "toy-config/1"
        assert set(result) == {
            "schema",
            "settings",
            "config_file",
            "credentials",
            "store",
        }

    def test_the_defaults_without_environment_or_file(self, tmp_path):
        result = _show()
        assert [item["key"] for item in result["settings"]] == [
            "lang",
            "log_level",
            "data_dir",
            "state_dir",
            "request_limit",
            "request_window",
        ]
        assert _settings(result) == {
            "lang": _setting("lang", "pl", "default", None),
            "log_level": _setting("log_level", "warning", "default", None),
            "data_dir": _setting(
                "data_dir", str(platformdirs.user_data_path("nogat")), "default", None
            ),
            "state_dir": _setting(
                "state_dir",
                str(platformdirs.user_state_path("nogat")),
                "default",
                None,
            ),
            "request_limit": _setting("request_limit", "300", "default", None),
            "request_window": _setting("request_window", "60", "default", None),
        }
        assert result["config_file"] == {
            "path": str(tmp_path / "absent.toml"),
            "exists": False,
        }

    def test_the_section_of_the_tool_comes_before_the_shared_one(
        self, tmp_path, monkeypatch
    ):
        path = tmp_path / "nogat.toml"
        path.write_text(
            "[nogat]\nrequest_limit = 0\n[toy]\nrequest_limit = 120\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("NOGAT_CONFIG", str(path))
        monkeypatch.setenv("NOGAT_REQUEST_WINDOW", "30")
        settings = _settings(_show())
        assert settings["request_limit"] == _setting(
            "request_limit", "120", "file", "[toy] request_limit"
        )
        assert settings["request_window"] == _setting(
            "request_window", "30", "environment", "NOGAT_REQUEST_WINDOW"
        )

    def test_the_variable_of_the_tool_comes_before_the_shared_one_and_the_file(
        self, tmp_path, monkeypatch
    ):
        path = tmp_path / "nogat.toml"
        path.write_text('[toy]\nlang = "pl"\n', encoding="utf-8")
        monkeypatch.setenv("NOGAT_CONFIG", str(path))
        monkeypatch.setenv("NOGAT_LANG", "pl")
        monkeypatch.setenv("TOY_LANG", "en")
        assert _settings(_show())["lang"] == _setting(
            "lang", "en", "environment", "TOY_LANG"
        )

    def test_the_store_is_none(self):
        """The toy writes only the files named by the caller."""
        assert _show()["store"] is None

    def test_the_credentials_are_reported_present_never_shown(self, monkeypatch):
        assert _show()["credentials"] == [
            {"name": name, "present": False} for name in CREDENTIALS
        ]
        monkeypatch.setenv("TOY_ADMIN_API_KEY", "sekretny-klucz")
        monkeypatch.setenv("TOY_API_KEY_FILE", "/run/secrets/toy-key")
        document = json.loads(TOOL.run_command("config show", {}).to_json())
        assert document["result"]["credentials"] == [
            {"name": name, "present": name in {"TOY_ADMIN_API_KEY", "TOY_API_KEY_FILE"}}
            for name in CREDENTIALS
        ]
        assert "sekretny-klucz" not in json.dumps(document)
        assert "/run/secrets/toy-key" not in json.dumps(document)

    def test_a_blank_credential_is_missing(self, monkeypatch):
        monkeypatch.setenv("TOY_API_KEY", "  ")
        assert _show()["credentials"][0] == {"name": "TOY_API_KEY", "present": False}

    def test_the_environment_is_reported_with_its_variable(self, monkeypatch):
        monkeypatch.setenv("TOY_LANG", "en")
        monkeypatch.setenv("NOGAT_LOG_LEVEL", "debug")
        settings = _settings(_show())
        assert settings["lang"] == _setting("lang", "en", "environment", "TOY_LANG")
        assert settings["log_level"]["value"] == "debug"
        assert settings["log_level"]["detail"] == "NOGAT_LOG_LEVEL"

    def test_the_variables_of_another_tool_are_not_read(self, monkeypatch):
        monkeypatch.setenv("HYDROLOG_LANG", "en")
        assert _settings(_show())["lang"]["source"] == "default"

    def test_the_file_is_reported_with_its_section(self, tmp_path, monkeypatch):
        path = tmp_path / "nogat.toml"
        path.write_text('[nogat]\nlog_level = "info"\n', encoding="utf-8")
        monkeypatch.setenv("NOGAT_CONFIG", str(path))
        result = _show()
        assert result["config_file"] == {"path": str(path), "exists": True}
        assert _settings(result)["log_level"] == _setting(
            "log_level", "info", "file", "[nogat] log_level"
        )

    def test_a_broken_file_still_exists_but_gives_the_defaults(
        self, tmp_path, monkeypatch
    ):
        path = tmp_path / "nogat.toml"
        path.write_text("not = [toml", encoding="utf-8")
        monkeypatch.setenv("NOGAT_CONFIG", str(path))
        result = _show()
        assert result["config_file"]["exists"] is True
        assert {s["source"] for s in result["settings"]} == {"default"}

    def test_a_command_line_option_is_not_part_of_the_report(self):
        """``--lang`` applies to a call only; the command takes no such option."""
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.run_command("config show", {"lang": "en"})
        assert caught.value.details["option"] == "lang"
        assert caught.value.details["reason"] == "unknown_option"

    def test_the_command_reads_only(self):
        command = TOOL.get_command("config show")
        assert command.effects.read_only is True
        assert command.check is None
