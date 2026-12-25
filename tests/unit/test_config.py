"""Tests of ``config show`` (DEV-18.6): the effective settings, run as a command.

Ported from Hydrolog's ``tests/unit/test_config.py`` to the toy tool: its own
variables are ``TOY_*``, its section of ``nogat.toml`` is ``[toy]`` and its credentials
are the server's ``TOY_FRONT_KEY`` and ``TOY_API_KEY``, then its own ``TOY_ADMIN_KEY``
and ``PROVIDER_TOKEN`` (``Tool.credentials``).
"""

from __future__ import annotations

import dataclasses
import json
import os
from typing import Any

import platformdirs
import pytest

from szkarpawa import InvalidParameterError, Store, SzkarpawaError
from tests.toy import TOOL

CREDENTIALS = {
    "TOY_FRONT_KEY": "keys/toy-front.key",
    "TOY_API_KEY": "keys/toy-api.key",
    "TOY_ADMIN_KEY": "keys/toy-admin.key",
    "PROVIDER_TOKEN": "keys/toy-provider-token.key",
}
"""Each credential of the toy and its fixed file."""


def _show() -> dict[str, Any]:
    document = json.loads(TOOL.run_command("config show", {}).to_json())
    assert document["status"] == "ok"
    result: dict[str, Any] = document["result"]
    return result


def _settings(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in result["settings"]}


def _setting(key: str, value: str, source: str, name: str | None) -> dict[str, Any]:
    return {"key": key, "value": value, "source": source, "name": name}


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
            "port",
            "hosts",
            "request_limit",
            "request_window",
            "job_limit",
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
            "port": _setting("port", "8079", "default", None),
            "hosts": _setting("hosts", "", "default", None),
            "request_limit": _setting("request_limit", "300", "default", None),
            "request_window": _setting("request_window", "60", "default", None),
            "job_limit": _setting("job_limit", "2", "default", None),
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
            "request_window", "30", "env", "NOGAT_REQUEST_WINDOW"
        )

    def test_the_variable_of_the_tool_comes_before_the_shared_one_and_the_file(
        self, tmp_path, monkeypatch
    ):
        path = tmp_path / "nogat.toml"
        path.write_text('[toy]\nlang = "pl"\n', encoding="utf-8")
        monkeypatch.setenv("NOGAT_CONFIG", str(path))
        monkeypatch.setenv("NOGAT_LANG", "pl")
        monkeypatch.setenv("TOY_LANG", "en")
        assert _settings(_show())["lang"] == _setting("lang", "en", "env", "TOY_LANG")

    def test_the_store_is_none(self):
        """The toy writes only the files named by the caller."""
        assert _show()["store"] is None

    def test_a_tool_with_a_store_reports_its_root_and_size(self, tmp_path, monkeypatch):
        keeper = dataclasses.replace(
            TOOL, store=Store(directory="toys", marker="toy-store.json")
        )

        def show() -> dict[str, Any]:
            return json.loads(keeper.run_command("config show", {}).to_json())["result"]

        monkeypatch.setenv("NOGAT_DATA_DIR", str(tmp_path))
        root = tmp_path / "toys"
        absent = {"root": str(root), "source": "default", "name": None}
        assert show()["store"] == {**absent, "exists": False, "size_bytes": None}
        assert show()["settings"][-1] == _setting("root", str(root), "default", None)

        own = tmp_path / "own"
        (own / "a" / "versions").mkdir(parents=True)
        (own / "toy-store.json").write_text("{}", encoding="utf-8")
        (own / "a" / "x.bin").write_bytes(b"x" * 100)
        os.link(own / "a" / "x.bin", own / "a" / "versions" / "x.bin")
        monkeypatch.setenv("TOY_ROOT", str(own))
        assert show()["store"] == {
            "root": str(own),
            "source": "env",
            "name": "TOY_ROOT",
            "exists": True,
            "size_bytes": 102,
        }

        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("TOY_ROOT", "own")
        assert show()["store"]["root"] == str(own)

    def test_each_credential_says_where_it_comes_from_and_never_its_value(
        self, monkeypatch, keys, tmp_path
    ):
        """Those of the server and the tool's own alike: a provider's from its fixed
        file, which hides the one its variable names (DEV-18.6)."""
        assert _show()["credentials"] == [
            {
                "name": name,
                "state": "missing",
                "files": [file, f"{name}_FILE"],
                "source": None,
                "hidden": False,
            }
            for name, file in CREDENTIALS.items()
        ]
        for path in (keys / "toy-provider-token.key", tmp_path / "token"):
            path.write_text("sekretny-klucz", encoding="utf-8")
            path.chmod(0o600)
        monkeypatch.setenv("PROVIDER_TOKEN_FILE", str(tmp_path / "token"))
        monkeypatch.setenv("TOY_API_KEY_FILE", str(tmp_path / "token"))

        document = json.loads(TOOL.run_command("config show", {}).to_json())

        assert {
            item["name"]: (item["state"], item["source"], item["hidden"])
            for item in document["result"]["credentials"]
        } == {
            "TOY_FRONT_KEY": ("missing", None, False),
            "TOY_API_KEY": ("present", "TOY_API_KEY_FILE", False),
            "TOY_ADMIN_KEY": ("missing", None, False),
            "PROVIDER_TOKEN": ("present", "keys/toy-provider-token.key", True),
        }
        assert "sekretny-klucz" not in json.dumps(document)

    def test_a_credential_in_the_environment_is_an_error(self, monkeypatch):
        monkeypatch.setenv("PROVIDER_TOKEN", "sekretny-klucz")

        with pytest.raises(SzkarpawaError) as raised:
            TOOL.run_command("config show", {})

        assert raised.value.details["reason"] == "credential_in_environment"
        assert "sekretny-klucz" not in str(raised.value)

    def test_the_environment_is_reported_with_its_variable(self, monkeypatch):
        monkeypatch.setenv("TOY_LANG", "en")
        monkeypatch.setenv("NOGAT_LOG_LEVEL", "debug")
        settings = _settings(_show())
        assert settings["lang"] == _setting("lang", "en", "env", "TOY_LANG")
        assert settings["log_level"]["value"] == "debug"
        assert settings["log_level"]["name"] == "NOGAT_LOG_LEVEL"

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
        document = TOOL.run_command("config show", {}).to_dict()
        result = document["result"]
        assert result["config_file"]["exists"] is True
        assert {s["source"] for s in result["settings"]} == {"default"}
        (told,) = document["notices"]
        assert told["code"] == "settings_file_ignored"
        assert str(path) not in told["message"]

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
