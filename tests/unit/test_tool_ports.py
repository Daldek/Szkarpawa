"""Tests for the default port a tool declares for its server (Nogat HUB-2.10)."""

from __future__ import annotations

import dataclasses
import importlib
import json
import socket
from typing import Any

import pytest

from szkarpawa import InvalidParameterError, Tool, cli, resolve_setting
from szkarpawa.server import serve
from tests.toy import TOOL

FRAMEWORK_ONLY: dict[str, Any] = {"groups": (), "batch_refused": ()}
OTHER = dataclasses.replace(
    TOOL, name="other", title="Other", port=8078, **FRAMEWORK_ONLY
)
BARE = dataclasses.replace(TOOL, name="bare", title="Bare", port=None, **FRAMEWORK_ONLY)


@pytest.fixture
def ports(monkeypatch) -> list[int]:
    """Replace ``szkarpawa.server.serve``; record the ports it is started with."""
    started: list[int] = []

    def record(tool: Tool, *, host: str, port: int, **kwargs: Any) -> dict[str, Any]:
        started.append(port)
        return {}

    monkeypatch.setattr(importlib.import_module("szkarpawa.server"), "serve", record)
    return started


def _port_shown(tool: Tool) -> dict[str, Any]:
    result = json.loads(tool.run_command("config show", {}).to_json())["result"]
    entry: dict[str, Any] = next(s for s in result["settings"] if s["key"] == "port")
    return entry


def test_two_tools_serve_on_two_ports(ports):
    assert [cli.main(tool, ["server"]) for tool in (TOOL, OTHER)] == [0, 0]
    assert ports == [8079, 8078]
    assert [_port_shown(tool)["value"] for tool in (TOOL, OTHER)] == ["8079", "8078"]


def test_a_setting_of_the_tool_comes_before_its_declared_port(ports, monkeypatch):
    monkeypatch.setenv("OTHER_PORT", "9001")
    assert [cli.main(tool, ["server"]) for tool in (TOOL, OTHER)] == [0, 0]
    assert ports == [8079, 9001]
    setting = resolve_setting("port", tool=OTHER)
    assert (setting.source, setting.detail) == ("environment", "OTHER_PORT")


class TestNoDeclaredPort:
    """The server does not start on a port that another tool declares."""

    def test_the_command_line_asks_for_one(self, ports, capsys):
        assert cli.main(BARE, ["--json", "server"]) == 2
        error = json.loads(capsys.readouterr().err)
        assert error["code"] == "validation_error"
        assert error["details"]["reason"] == "no_default_port"
        assert "--port, BARE_PORT or port in [bare]" in error["hint"]
        assert ports == []

    def test_the_function_too(self, monkeypatch, tmp_path):
        def refuse(*args: object, **kwargs: object) -> None:
            pytest.fail("the server took a port of its own accord")

        monkeypatch.setenv("BARE_STATE_DIR", str(tmp_path))
        monkeypatch.setattr(socket, "socket", refuse)
        with pytest.raises(InvalidParameterError) as caught:
            serve(BARE)
        assert caught.value.details["reason"] == "no_default_port"

    def test_an_option_or_a_setting_gives_it(self, ports, monkeypatch):
        assert cli.main(BARE, ["server", "--port", "9002"]) == 0
        monkeypatch.setenv("BARE_PORT", "9003")
        assert cli.main(BARE, ["server"]) == 0
        assert ports == [9002, 9003]

    def test_the_help_and_config_show_say_that_there_is_none(self, capsys):
        assert cli.main(BARE, ["server", "--help", "--lang", "en"]) == 0
        assert "there is no default" in " ".join(capsys.readouterr().out.split())
        assert (_port_shown(BARE)["value"], _port_shown(BARE)["source"]) == (
            "",
            "default",
        )


@pytest.mark.parametrize("port", [0, 65_536, -1, True, "8079", 80.0])
def test_a_port_that_is_none_is_refused_in_the_declaration(port):
    with pytest.raises(ValueError, match="Tool port"):
        dataclasses.replace(TOOL, port=port)
