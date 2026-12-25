"""The contract suite a tool runs on itself (:mod:`szkarpawa.testing.contract`).

The toy tool passes it, as a real tool does. The suite also has to find the faults it is
for: each test below breaks one interface of the toy and expects the test about it to
name the fault.
"""

from __future__ import annotations

import copy
import dataclasses
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("mcp")
pytest.importorskip("starlette")

from szkarpawa import Tool  # noqa: E402
from szkarpawa.testing import contract  # noqa: E402
from szkarpawa.testing.contract import ToolContract  # noqa: E402
from tests.toy import TOOL  # noqa: E402
from tests.toy.__main__ import run  # noqa: E402

SCRIPT = "tests.toy.__main__:run"


TOY_INSTALL = "uv add 'toy @ git+https://github.com/Daldek/Toy.git@v1.2.3'\n"
"""How the documents of the toy's repository install it."""


def _repository(root: Path, **files: str) -> Path:
    """Write the toy's repository, or one with other ``files`` (``a__b`` is a/b)."""
    texts = {
        "README.md": TOY_INSTALL,
        "docs/USAGE.md": TOY_INSTALL,
        "pyproject.toml": '[project]\nname = "toy"\n',
    }
    texts |= {name.replace("__", "/", 1): text for name, text in files.items()}
    for name, text in texts.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


class TestToy(ToolContract):
    tool = TOOL
    script = SCRIPT
    consumer = """
from tests.toy import run_command
from tests.toy.samples import sample_values

values: list[float] = sample_values()
mean: str = run_command("calc mean", values=values).to_json()
"""


@pytest.fixture(autouse=True)
def _toy_repository(tmp_path_factory, monkeypatch):
    """Give the toy, which has no repository of its own, one with its documents."""
    root = _repository(tmp_path_factory.mktemp("toy"))
    monkeypatch.setattr(TestToy, "root", root, raising=False)


# --- command lines that break the contract of an error --------------------------------


def exits_with_one() -> int:
    """End with 1 whatever the registry says."""
    return 1 if run() else 0


def says_more_after_the_error() -> int:
    """Write a line of its own after the error document."""
    status = run()
    print("done", file=sys.stderr)
    return status


def prints_on_stdout() -> int:
    """Write to standard output although the call failed."""
    print("starting")
    return run()


def exits_with_a_message() -> None:
    """End as ``sys.exit("...")``: status 1 and no document."""
    raise SystemExit("bad usage")


class TestCommandLineFaults:
    @pytest.mark.parametrize(
        ("script", "fault"),
        [
            (exits_with_one, "exit code 1; the registry gives validation_error 2"),
            (says_more_after_the_error, "no JSON document: 'done'"),
            (prints_on_stdout, "standard output is not empty"),
            (exits_with_a_message, "no JSON document"),
        ],
    )
    def test_a_broken_error_is_named(self, script, fault):
        class Broken(ToolContract):
            tool = TOOL

        Broken.script = f"{__name__}:{script.__name__}"

        with pytest.raises(AssertionError, match=fault):
            Broken().test_cli_refuses_an_unknown_option(TOOL.get_command("calc add"))

    def test_a_missing_file_must_be_a_declared_error(self, tmp_path):
        command = TOOL.get_command("files read")
        silent = dataclasses.replace(command, errors=("validation_error",))

        with pytest.raises(AssertionError, match="does not declare not_found"):
            TestToy().test_cli_reports_a_missing_file((silent, "input_file"), tmp_path)

    def test_a_package_without_its_console_script_is_named(self):
        class Uninstalled(ToolContract):
            tool = TOOL

        with pytest.raises(AssertionError, match="no console script 'toy'"):
            Uninstalled().test_mcp_starts_in_time()


# --- an MCP server that is not its catalog --------------------------------------------


def _served(monkeypatch, **changes: Any) -> None:
    """Make the suite see the toy's MCP session with ``changes``."""
    session = dataclasses.replace(contract._session(TOOL, SCRIPT), **changes)
    monkeypatch.setattr(contract, "_session", lambda tool, script: session)


def _changed(name: str, **changes: Any) -> tuple[Any, ...]:
    """Return the toy's MCP tools, the one called ``name`` changed."""
    return tuple(
        tool.model_copy(update=copy.deepcopy(changes)) if tool.name == name else tool
        for tool in contract._session(TOOL, SCRIPT).tools
    )


class TestMcpFaults:
    COMMAND = TOOL.get_command("calc add")

    def _schema(self) -> dict[str, Any]:
        tools = {t.name: t for t in contract._session(TOOL, SCRIPT).tools}
        return copy.deepcopy(tools[self.COMMAND.operation_id].input_schema)

    def test_a_missing_tool_is_named(self, monkeypatch):
        _served(monkeypatch, tools=contract._session(TOOL, SCRIPT).tools[1:])

        with pytest.raises(AssertionError, match="tools/list is"):
            TestToy().test_mcp_lists_the_agent_tools_of_the_catalog()

    @pytest.mark.parametrize(
        ("change", "fault"),
        [
            (lambda s: s["properties"].pop("b"), r"options \['a'\]"),
            (lambda s: s["properties"]["a"].update(type="string"), "a: .*'string'"),
            (lambda s: s["properties"]["a"].update(description="?"), "a: the descr"),
            (lambda s: s.update(required=["a"]), r"required \['a'\]"),
            (lambda s: s.pop("additionalProperties"), "no closed object"),
        ],
    )
    def test_an_input_schema_beside_the_catalog_is_named(
        self, monkeypatch, change: Callable[[dict[str, Any]], object], fault
    ):
        schema = self._schema()
        change(schema)
        name = self.COMMAND.operation_id
        _served(monkeypatch, tools=_changed(name, input_schema=schema))

        with pytest.raises(AssertionError, match=fault):
            TestToy().test_mcp_tool_is_its_command(self.COMMAND)

    def test_an_error_that_is_a_result_is_named(self, monkeypatch):
        session = contract._session(TOOL, SCRIPT)
        _served(monkeypatch, refusal=session.results["toy_commands_list"])

        with pytest.raises(AssertionError, match="isError is not true"):
            TestToy().test_mcp_refuses_an_unknown_option()

    @pytest.mark.parametrize("length", [0, 4_097])
    def test_instructions_beyond_the_budget_are_named(self, monkeypatch, length):
        _served(monkeypatch, instructions="x" * length)

        with pytest.raises(AssertionError, match=f"{length} characters"):
            TestToy().test_mcp_instructions_are_within_the_budget()

    @staticmethod
    def _started(monkeypatch, *seconds: float) -> None:
        """Make the first start and those after it take ``seconds``."""
        session = contract._session(TOOL, SCRIPT)
        first, *later = [dataclasses.replace(session, start_s=s) for s in seconds]
        monkeypatch.setattr(contract, "_session", lambda tool, script: first)
        monkeypatch.setattr(contract, "_start", lambda tool, script: later.pop(0))

    def test_a_start_slow_every_time_is_named(self, monkeypatch):
        self._started(monkeypatch, 9.0, 6.0, 7.0)

        with pytest.raises(AssertionError, match=r"took 6\.0 s"):
            TestToy().test_mcp_starts_in_time()

    def test_a_start_slow_once_passes(self, monkeypatch):
        self._started(monkeypatch, 9.0, 2.0)

        TestToy().test_mcp_starts_in_time()


# --- an OpenAPI document that is not its catalog --------------------------------------


@pytest.fixture
def document(monkeypatch) -> dict[str, Any]:
    """The toy's OpenAPI document, which the suite sees as the test changes it."""
    found = copy.deepcopy(contract._openapi(TOOL))
    monkeypatch.setattr(contract, "_openapi", lambda tool: found)
    return found


class TestOpenapiFaults:
    def test_an_invalid_document_is_named(self, document):
        del document["info"]["title"]

        with pytest.raises(AssertionError, match="title"):
            TestToy().test_openapi_is_valid()

    def test_a_reference_to_nothing_is_named(self, document):
        """Only a request body uses this schema: the validator does not see it."""
        del document["components"]["schemas"]["JobStart"]

        with pytest.raises(AssertionError, match="JobStart names nothing"):
            TestToy().test_openapi_is_valid()

    def test_a_missing_and_an_unknown_operation_are_named(self, document):
        item = document["paths"].pop("/calc/add")
        item["get"]["operationId"] = "toy_calc_other"
        document["paths"]["/calc/other"] = item

        with pytest.raises(AssertionError) as caught:
            TestToy().test_openapi_operations_are_the_catalogs()

        assert "no operation toy_calc_add" in str(caught.value)
        assert "toy_calc_other is no command" in str(caught.value)

    def test_a_query_beside_the_catalog_is_named(self, document):
        parameters = document["paths"]["/calc/add"]["get"]["parameters"]
        parameters[0]["schema"]["type"] = "string"
        parameters[1]["required"] = False

        with pytest.raises(AssertionError) as caught:
            TestToy().test_openapi_options_are_the_catalogs(
                TOOL.get_command("calc add")
            )

        assert "a: {'type': 'string'" in str(caught.value)
        assert "required ['a']" in str(caught.value)

    def test_a_body_beside_the_catalog_is_named(self, document):
        body = document["paths"]["/calc/mean"]["post"]["requestBody"]
        schema = body["content"]["application/json"]["schema"]
        schema["properties"]["mode"]["enum"].append("harmonic")

        with pytest.raises(AssertionError, match="harmonic"):
            TestToy().test_openapi_options_are_the_catalogs(
                TOOL.get_command("calc mean")
            )


# --- a server beside the layer --------------------------------------------------------


def test_a_server_that_ignores_its_clients_keys_is_named(monkeypatch, tmp_path):
    from szkarpawa import server

    made = server.create_app

    def open_to_all(tool, **settings):
        monkeypatch.delenv("TOY_FRONT_KEY_FILE", raising=False)
        return made(tool, **settings)

    monkeypatch.setattr(server, "create_app", open_to_all)

    with pytest.raises(AssertionError, match="failed +key_missing"):
        TestToy().test_server_conforms_to_the_layer(tmp_path)


# --- a library whose names or types fail ----------------------------------------------


def _package(tmp_path, monkeypatch, name: str, *, typed: bool, text: str) -> Tool:
    """Install a package on the path and return a tool of it."""
    package = tmp_path / name
    package.mkdir()
    (package / "__init__.py").write_text(text, encoding="utf-8")
    (package / "extra.py").write_text("__all__: list[str] = []\n", encoding="utf-8")
    if typed:
        (package / "py.typed").touch()
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    return dataclasses.replace(
        TOOL, package=name, public_modules=(f"{name}.extra",), groups=()
    )


class TestLibraryFaults:
    def test_a_name_the_module_lacks_is_named(self, tmp_path, monkeypatch):
        text = '__all__ = ["present", "absent", "present"]\npresent = 1\n'
        _package(tmp_path, monkeypatch, "faulty_names", typed=True, text=text)

        with pytest.raises(AssertionError) as caught:
            TestToy().test_public_names_import("faulty_names")

        assert "__all__ names 'absent'" in str(caught.value)
        assert "__all__ repeats a name" in str(caught.value)

    @pytest.mark.parametrize("imported", ["faulty_import.extra", "numpy"])
    def test_an_import_that_loads_too_much_is_named(
        self, tmp_path, monkeypatch, imported
    ):
        class Loaded(ToolContract):
            pass

        text = f"import {imported}\n"
        Loaded.tool = _package(
            tmp_path, monkeypatch, "faulty_import", typed=True, text=text
        )

        with pytest.raises(AssertionError, match=f"loads: {imported}"):
            Loaded().test_import_loads_no_public_module_and_nothing_heavy()

    def test_a_consumer_with_a_type_error_is_named(self, tmp_path):
        class Mistyped(ToolContract):
            tool = TOOL
            consumer = (
                "from tests.toy.samples import sample_values\n"
                "values: list[str] = sample_values()\n"
            )

        with pytest.raises(AssertionError, match=r"consumer\.py:2: error"):
            Mistyped().test_consumer_passes_mypy_strict(tmp_path)

    def test_a_package_whose_types_mypy_does_not_read_is_named(
        self, tmp_path, monkeypatch
    ):
        """Its functions are ``Any``: every consumer would pass."""
        monkeypatch.setattr(contract, "_CATALOG_CONSUMER", "import {package}\n")

        class Untyped(ToolContract):
            pass

        text = "from typing import Any\n\nrun_command: Any = None\n"
        Untyped.tool = _package(
            tmp_path, monkeypatch, "faulty_types", typed=True, text=text
        )
        monkeypatch.setenv("MYPYPATH", str(tmp_path))
        work = tmp_path / "work"
        work.mkdir()

        with pytest.raises(AssertionError, match="does not read the types"):
            Untyped().test_consumer_passes_mypy_strict(work)


# --- documents that give a computation version ----------------------------------------


class TestVersionFaults:
    def _run(self, root: Path) -> None:
        TestToy.root = root
        TestToy().test_documents_state_no_computation_version(None)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("text", "found"),
        [
            ("Every command has `computation_version` 2.", "`computation_version` 2"),
            (
                "`computation_version` is an integer (CMP-2.9): 4 for\n`calc add`.",
                "4 for",
            ),
            ("- **Computation versions.** 1 for each.", "1 for"),
        ],
    )
    def test_a_number_is_named_with_its_file(self, tmp_path, text, found):
        root = _repository(tmp_path, docs__SPEC_md=text)
        (root / "docs/SPEC_md").rename(root / "docs/SPEC.md")

        with pytest.raises(AssertionError, match="toy commands schema") as caught:
            self._run(root)

        assert f"docs/SPEC.md: {found}" in str(caught.value)

    def test_what_is_no_version_of_a_command_is_left_alone(self, tmp_path):
        text = (
            "`computation_version`, an integer from 1 (CMP-2.9), 1 at first; compared "
            "within 1e-6 for a fit.\n\nA run takes 30 for each station.\n\n"
            '```json\n{"computation_version": 3}\n```\n'
        )
        root = _repository(tmp_path, docs__SPEC_md=text)
        (root / "docs/SPEC_md").rename(root / "docs/SPEC.md")
        (root / "CHANGELOG.md").write_text(
            "`computation_version` 4 for `calc add`.", encoding="utf-8"
        )

        self._run(root)


# --- install commands that install another program ------------------------------------


GIT = "git+https://github.com/Daldek"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


class TestInstallFaults:
    def _problems(self, root: Path, version: str = "1.2.3") -> str:
        class Installed(ToolContract):
            pass

        Installed.tool = dataclasses.replace(TOOL, version=version)
        Installed.root = root
        with pytest.raises(AssertionError) as caught:
            Installed().test_install_commands_are_exact(None)  # type: ignore[arg-type]
        return str(caught.value)

    @pytest.mark.parametrize(
        "text",
        [
            "hint = \"pip install 'statystyk[mcp]'\"",
            "uv tool install --python 3.12 koga",
            '["--from", "koga[mcp]", "koga"]',
            'hint = (\n    "uv add "\n    "koga"\n)',
            f"uv tool install {GIT}/Koga",
            f'pip install "koga @ {GIT}/Koga.git@develop"',
        ],
    )
    def test_an_inexact_command_is_named_with_its_file(self, tmp_path, text):
        root = _repository(tmp_path, src__hints_py=text)
        (root / "src/hints_py").rename(root / "src/hints.py")

        assert "src/hints.py: " in self._problems(root)

    def test_the_tag_of_an_earlier_release_is_named(self, tmp_path):
        root = _repository(tmp_path)

        found = self._problems(root, version="1.3.0")

        assert "README.md: installs Toy at v1.2.3, not at v1.3.0" in found
        assert "docs/USAGE.md: installs Toy at v1.2.3" in found

    @pytest.mark.parametrize("changelog", ["CHANGELOG.md", "docs/CHANGELOG.md"])
    def test_a_development_version_names_the_last_release_or_a_commit(
        self, tmp_path, changelog
    ):
        root = _repository(tmp_path)
        headings = ("[Unreleased]", "[1.2.4] - Unreleased", "[1.2.3] - 2026-01-02")
        released = "\n\n".join(f"## {heading}\n" for heading in headings)
        (root / changelog).write_text(released, encoding="utf-8")
        readme = TOY_INSTALL.replace("v1.2.3", COMMIT)
        (root / "README.md").write_text(readme, encoding="utf-8")
        tool = dataclasses.replace(TOOL, version="1.3.0.dev0")

        class Development(ToolContract):
            pass

        Development.tool, Development.root = tool, root
        Development().test_install_commands_are_exact(None)  # type: ignore[arg-type]

        old = TOY_INSTALL.replace("v1.2.3", "v1.2.2")
        (root / "README.md").write_text(old, encoding="utf-8")
        found = self._problems(root, version="1.3.0.dev0")
        assert "README.md: installs Toy at v1.2.2, not at v1.2.3 or a commit" in found
        assert "docs/USAGE.md: " not in found

    def test_a_development_version_before_the_first_release_names_a_commit(
        self, tmp_path
    ):
        found = self._problems(_repository(tmp_path), version="0.1.0.dev0")

        assert "README.md: installs Toy at v1.2.3, not at a commit" in found

    def test_a_document_without_a_command_is_named(self, tmp_path):
        root = _repository(tmp_path)
        (root / "README.md").write_text("Toy\n", encoding="utf-8")

        assert "README.md: no command that installs Toy" in self._problems(root)

    @pytest.mark.parametrize("table", ["dependencies", "extra"])
    def test_a_requirement_without_an_address_is_named(self, tmp_path, table):
        listed = '["numpy", "szkarpawa[mcp]>=0.6"]'
        text = f'[project]\nname = "toy"\ndependencies = {listed}\n'
        if table == "extra":
            text = f"[project]\n[project.optional-dependencies]\nmcp = {listed}\n"
        root = _repository(tmp_path)
        (root / "pyproject.toml").write_text(text, encoding="utf-8")

        assert "pyproject.toml: szkarpawa[mcp]>=0.6" in self._problems(root)

    def test_history_and_placeholders_are_left_alone(self, tmp_path):
        root = _repository(tmp_path)
        for name in ("CHANGELOG.md", "docs/decisions/001-cut.md"):
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_text("pip install koga", encoding="utf-8")
        text = f"{TOY_INSTALL}uv add 'toy @ {GIT}/Toy.git@v<version>'\n"
        (root / "docs/USAGE.md").write_text(text, encoding="utf-8")

        TestToy.root = root
        TestToy().test_install_commands_are_exact(None)  # type: ignore[arg-type]
