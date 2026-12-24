"""The interface snapshot (Nogat AGI-4.5): Szkarpawa's own and a tool's.

``interface/`` at the repository's root is Szkarpawa's own snapshot; the gate fails
while it differs from the library and error registry it describes. The toy tool shows
what :mod:`szkarpawa.testing.interface` writes for every tool on Szkarpawa: the whole
catalog, a snapshot that the developer's settings do not change, and a freshness check
that names the files to write again.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from szkarpawa.testing import interface
from tests.toy import TOOL

pytest.importorskip("mcp")
pytest.importorskip("starlette")

ROOT = Path(__file__).resolve().parents[2]


def _read(directory: Path, name: str) -> dict:
    return json.loads((directory / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The toy's snapshot, written once for the module."""
    directory = tmp_path_factory.mktemp("toy") / "interface"
    interface.write(directory, TOOL)
    return directory


def test_szkarpawas_own_snapshot_is_fresh():
    interface.assert_fresh(ROOT / "interface")


def test_szkarpawas_own_snapshot_is_its_library_and_error_codes():
    import szkarpawa

    library = _read(ROOT / "interface", "library.json")

    assert [e["name"] for e in library["exports"]] == sorted(szkarpawa.__all__)
    assert [m["name"] for m in library["modules"]] == list(interface.PUBLIC_MODULES)
    assert sorted(p.name for p in (ROOT / "interface").iterdir()) == [
        "README.md",
        "errors.json",
        "library.json",
    ]


class TestToolSnapshot:
    def test_a_fresh_snapshot_has_no_stale_file(self, written):
        assert interface.stale(written, TOOL) == []

    def test_the_catalog_is_every_listed_command_unchanged(self, written):
        """Not the first page of ``commands schema``: each command, as ``--command``."""
        catalog = _read(written, "catalog.json")
        listed = sorted(c.name for c in TOOL.listed_commands())

        assert [c["name"] for c in catalog["commands"]] == listed
        divide = next(c for c in catalog["commands"] if c["name"] == "calc divide")
        assert divide == TOOL.command_schema("calc divide").to_dict()["commands"][0]

    def test_an_installed_mcp_script_is_a_program_of_its_own(
        self, tmp_path, monkeypatch
    ):
        scripts = {"toy", "toy-mcp"}
        monkeypatch.setattr(interface, "_console_scripts", lambda tool: scripts)
        interface.write(tmp_path, TOOL)

        programs = _read(tmp_path, "cli.json")["programs"]
        assert [p["name"] for p in programs] == ["toy", "toy-mcp"]
        (command,) = programs[1]["commands"]
        assert command["name"] == "toy-mcp"
        names = [o["name"] for o in command["options"]]
        assert names == ["--allow-dir", "--allow-writes", "--tools"]

    def test_a_console_script_without_a_parser_is_an_error(self, tmp_path, monkeypatch):
        scripts = {"toy", "toy-worker"}
        monkeypatch.setattr(interface, "_console_scripts", lambda tool: scripts)

        with pytest.raises(RuntimeError, match="toy-worker"):
            interface.write(tmp_path, TOOL)

    def test_the_command_line_has_every_command_mcp_and_server(self, written):
        read = _read(written, "cli.json")["programs"][0]["commands"]
        commands = {c["name"]: {o["name"] for o in c["options"]} for c in read}
        replaced = {c["name"]: c["replaced_by"] for c in read if c.get("deprecated")}
        old = [
            entry
            for command in read
            for entry in (command, *command["options"])
            if entry.get("deprecated")
        ]

        assert len(old) > len(replaced)
        assert {entry["removed_in"] for entry in old} == {TOOL.removed_in}

        assert {c.name for c in TOOL.listed_commands()} | {"toy", "mcp", "server"} == (
            set(commands) - set(replaced)
        )
        assert replaced == {
            "calc plus": "calc add",
            "calc sum": "abacus calc add",
            "legacy mean": "abacus series mean",
        }
        assert {"--host", "--port", "--json"} <= commands["server"]
        assert {"--numerator", "--denominator", "--json"} <= commands["calc divide"]

    def test_an_option_of_the_command_line_has_its_catalog_unit(self, written):
        commands = _read(written, "cli.json")["programs"][0]["commands"]
        scale = next(c for c in commands if c["name"] == "calc scale")
        units = {o["name"]: o.get("unit") for o in scale["options"]}

        assert units["--percent"] == "%"
        assert units["--factor"] == "-"
        assert units["--json"] is None

    def test_config_has_defaults_and_credentials_without_values(self, written):
        keys = _read(written, "config.json")["keys"]

        assert keys["data_dir"] == {"secret": False, "default": "<data_dir>"}
        assert keys["state_dir"] == {"secret": False, "default": "<state_dir>"}
        assert keys["port"] == {"secret": False, "default": 8079}
        assert keys["TOY_API_KEY"] == {
            "secret": True,
            "files": ["keys/toy-api.key", "TOY_API_KEY_FILE"],
        }
        assert keys["PROVIDER_TOKEN"] == {
            "secret": True,
            "files": ["keys/toy-provider-token.key", "PROVIDER_TOKEN_FILE"],
        }

    def test_the_library_has_the_modules_the_tool_names_public(self, written):
        (module,) = _read(written, "library.json")["modules"]

        assert module["name"] == "tests.toy.samples"
        assert [e["name"] for e in module["exports"]] == ["sample_values"]

    def test_the_calls_member_is_absent_with_its_reason(self, written):
        assert not (written / "calls.json").exists()
        assert interface.NO_CALLS in (written / "README.md").read_text("utf-8")


def test_settings_of_the_machine_do_not_change_the_snapshot(
    written, keys, monkeypatch, tmp_path
):
    config = tmp_path / "nogat.toml"
    config.write_text('[toy]\nlang = "en"\nrequest_limit = 5\n', encoding="utf-8")
    monkeypatch.setenv("NOGAT_CONFIG", str(config))
    monkeypatch.setenv("TOY_LOG_LEVEL", "debug")
    monkeypatch.setenv("TOY_API_KEY", "a-secret-of-the-test")
    (keys / "toy-admin.key").write_text("another-secret", encoding="utf-8")
    before = dict(os.environ)

    assert interface.stale(written, TOOL) == []
    assert dict(os.environ) == before
    assert "a-secret-of-the-test" not in (written / "config.json").read_text("utf-8")


class TestFreshness:
    @pytest.fixture
    def copy(self, written, tmp_path):
        directory = tmp_path / "interface"
        directory.mkdir()
        for path in written.iterdir():
            (directory / path.name).write_bytes(path.read_bytes())
        return directory

    def test_a_changed_missing_or_left_over_file_is_named(self, copy):
        (copy / "library.json").write_text("{}\n", encoding="utf-8")
        (copy / "mcp.json").unlink()
        (copy / "calls.json").write_text("{}\n", encoding="utf-8")

        assert interface.stale(copy, TOOL) == ["calls.json", "library.json", "mcp.json"]

    def test_assert_fresh_names_the_files_and_the_command(self, copy):
        (copy / "errors.json").write_text("{}\n", encoding="utf-8")

        with pytest.raises(AssertionError) as caught:
            interface.assert_fresh(copy, TOOL)

        message = str(caught.value)
        assert "errors.json" in message
        assert "write --tool tests.toy:TOOL" in message

    def test_the_command_line_writes_and_checks(self, tmp_path):
        directory = tmp_path / "interface"
        arguments = ["--tool", "tests.toy:TOOL", "--directory", str(directory)]

        assert interface.main(["write", *arguments]) == 0
        assert interface.main(["check", *arguments]) == 0
        (directory / "cli.json").unlink()
        assert interface.main(["check", *arguments]) == 1


def test_a_calls_function_and_named_apps_are_snapshot(tmp_path):
    from starlette.applications import Starlette
    from starlette.routing import Route

    async def page(request):  # pragma: no cover - never served
        raise NotImplementedError

    gui = Starlette(routes=[Route("/", page)])

    def stored_calls():
        return {
            "commands": [{"producer": "Statystyk", "line": "statystyk series trend"}],
            "rest": [],
        }

    interface.write(tmp_path, TOOL, apps={"gui": gui}, calls=stored_calls)

    assert _read(tmp_path, "calls.json")["commands"] == [
        {"producer": "Statystyk", "line": "statystyk series trend"}
    ]
    routes = _read(tmp_path, "routes.json")["apps"]
    assert [app["name"] for app in routes] == ["gui"]
    assert "All members are available." in (tmp_path / "README.md").read_text("utf-8")
