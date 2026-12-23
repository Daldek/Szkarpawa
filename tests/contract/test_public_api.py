"""Contract tests of the public Python API of Szkarpawa (AGI-7.1, AGI-7.3).

``szkarpawa.__all__`` and that of each module Szkarpawa names public are the public
API; every name of them imports, lazily: importing the package loads none of its
modules and no heavy library. A tool that declares itself with a
:class:`~szkarpawa.Tool` and calls the functions of AGI-2.1 on it, and one that serves
a GUI and runs its command line from the public modules, type-check under ``mypy
--strict``.

Ported from Hydrolog's ``tests/contract/test_public_api.py``; the behaviour of the
five functions is tested on the toy in ``tests/unit/test_catalog_core.py``.
"""

from __future__ import annotations

import importlib
import subprocess
import sys
import textwrap

import pytest

import szkarpawa
from szkarpawa.testing.interface import PUBLIC_MODULES

CONSUMER = """
from szkarpawa import CommandResult, Tool

TOOL = Tool(
    name="demo",
    title="Demo",
    version="1.0.0",
    package="demo",
    ref="demo:TOOL",
    summary="A demo tool.",
    summary_pl="Narzędzie pokazowe.",
    groups=("demo.calc",),
)


def run_command(command: str, **options: object) -> CommandResult:
    return TOOL.run_command(command, options)


result = run_command("calc add", a=1, b=2).to_dict()
plan = TOOL.check_command("files write", {"output": "r.md"}).to_dict()
options = TOOL.validate_command("calc add", {"a": 1})
listing = TOOL.list_commands().to_json()
schema = TOOL.command_schema("calc add").to_dict()
page = TOOL.list_commands(limit=3).to_dict()
line = TOOL.format_command("calc add", {"a": 1}, run={"json": True})
call = TOOL.parse_command(line)
reveal_type(result)
reveal_type(options)
reveal_type(listing)
reveal_type(schema)
reveal_type(line)
reveal_type(call.options)
"""
"""A tool's own module: its declaration and the AGI-2.1 functions on it."""

GUI_CONSUMER = """
from pathlib import Path

import szkarpawa.cli
import szkarpawa.mcp
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from szkarpawa import CHECK, CONFIG_GROUP, FORCE, META_GROUP, Lang, Option, Tool
from szkarpawa import config_path, load_config, operator_table
from szkarpawa.guide import agent_guide
from szkarpawa.nogat_formulas import FormulaSpec, convert
from szkarpawa.nogat_logging import ServerLog
from szkarpawa.schemas import validator
from szkarpawa.server import Page, ServerState, create_app, error_response
from szkarpawa.server import language_of, problem_response, rest_problem
from szkarpawa.testing.contract import ToolContract

WRITING: tuple[Option, ...] = (FORCE, CHECK)
GROUPS: tuple[str, ...] = ("demo.calc", CONFIG_GROUP, META_GROUP)


class TestDemo(ToolContract):
    tool = Tool(
        name="demo", title="Demo", version="1.0.0", package="demo", ref="demo:TOOL",
        summary="A demo.", summary_pl="Pokaz.", groups=GROUPS,
    )


async def refused(request: Request) -> Response:
    lang: Lang = language_of(request.headers.get("accept-language"))
    body = rest_problem(
        "rate_limited", "Wait.", {}, tool="demo", instance=request.url.path, lang=lang
    )
    return problem_response(body, lang, {"Retry-After": "1"})


async def failed(request: Request, error: Exception) -> Response:
    return error_response(error, request, tool="demo")


def app(tool: Tool, log: ServerLog, state_dir: Path) -> Starlette:
    public = operator_table(file_data=load_config(config_path())) is not None
    page = Page(routes=[Route("/", refused)], public=public)
    served = create_app(tool, page=page, log=log, state_dir=state_dir)
    state: ServerState = served.state.server
    state.runner.start()
    state.close()
    return served


def main(tool: Tool) -> int:
    return szkarpawa.cli.main(tool) or szkarpawa.mcp.main(tool)


reveal_type(agent_guide)
reveal_type(convert)
reveal_type(validator)
reveal_type(FormulaSpec)
"""
"""A tool's GUI, command line and tests, from the public modules and the top level."""


def _python(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        capture_output=True,
        text=True,
        check=False,
    )


def _mypy(snippet, tmp_path) -> tuple[str, int]:
    from mypy import api

    stdout, stderr, status = api.run(
        [
            "--strict",
            "--no-incremental",
            "--cache-dir",
            str(tmp_path / "mypy-cache"),
            "--config-file",
            "",
            str(snippet),
        ]
    )
    return stdout + stderr, status


class TestAll:
    """``szkarpawa.__all__`` is the public API."""

    @pytest.mark.parametrize("name", szkarpawa.__all__)
    def test_every_name_is_importable(self, name):
        module = importlib.import_module("szkarpawa")
        assert getattr(module, name) is not None

    @pytest.mark.parametrize("name", PUBLIC_MODULES)
    def test_every_name_of_a_public_module_is_importable(self, name):
        module = importlib.import_module(name)

        assert len(set(module.__all__)) == len(module.__all__)
        assert [n for n in module.__all__ if not hasattr(module, n)] == []

    def test_the_names_a_tool_declares_itself_with_are_exported(self):
        assert {
            "Tool",
            "Command",
            "Option",
            "OperationOutput",
            "CommandResult",
            "Guide",
            "Flow",
            "Step",
            "NoticeRegistry",
        } <= set(szkarpawa.__all__)

    def test_the_error_classes_and_the_registry_are_exported(self):
        assert issubclass(szkarpawa.InvalidParameterError, szkarpawa.SzkarpawaError)
        assert "validation_error" in szkarpawa.ERROR_CODES

    def test_there_are_no_duplicates(self):
        assert len(set(szkarpawa.__all__)) == len(szkarpawa.__all__)

    def test_dir_lists_the_public_names(self):
        assert set(szkarpawa.__all__) <= set(dir(szkarpawa))

    def test_an_unknown_name_is_an_attribute_error(self):
        with pytest.raises(AttributeError):
            szkarpawa.no_such_name  # type: ignore[attr-defined]  # noqa: B018


class TestImport:
    """Importing the package is cheap: no module of it, no heavy library."""

    HEAVY = ("numpy", "scipy", "jsonschema", "hypothesis", "mcp", "starlette")

    def test_import_szkarpawa_loads_no_module_of_it_and_no_heavy_library(self):
        done = _python(
            f"""
            import sys
            import szkarpawa
            loaded = [m for m in {self.HEAVY!r} if m in sys.modules]
            assert not loaded, loaded
            own = [m for m in sys.modules if m.startswith("szkarpawa.")]
            assert not own, own
            """
        )
        assert done.returncode == 0, done.stderr

    def test_declaring_a_tool_loads_no_heavy_library(self):
        done = _python(
            f"""
            import sys
            from szkarpawa import Command, Option, OperationOutput, Tool
            Tool(
                name="demo", title="Demo", version="1", package="demo",
                ref="demo:TOOL", summary="s", summary_pl="s", groups=(),
            )
            loaded = [m for m in {self.HEAVY!r} if m in sys.modules]
            assert not loaded, loaded
            """
        )
        assert done.returncode == 0, done.stderr

    def test_a_name_loads_its_module_when_first_used(self):
        done = _python(
            """
            import sys
            import szkarpawa
            assert "szkarpawa.guide" not in sys.modules
            szkarpawa.Guide
            assert "szkarpawa.guide" in sys.modules
            """
        )
        assert done.returncode == 0, done.stderr


class TestTypes:
    """A tool that calls the functions of the API type-checks under ``--strict``."""

    def test_consumer_snippet_passes_mypy_strict(self, tmp_path):
        snippet = tmp_path / "consumer.py"
        snippet.write_text(textwrap.dedent(CONSUMER), encoding="utf-8")

        output, status = _mypy(snippet, tmp_path)

        errors = [line for line in output.splitlines() if ": error:" in line]
        assert errors == [], output
        revealed = [line for line in output.splitlines() if "Revealed type" in line]
        assert [line.split('"')[1] for line in revealed] == [
            "dict[str, Any]",
            "dict[str, Any]",
            "str",
            "dict[str, Any]",
            "str",
            "dict[str, Any]",
        ]
        assert status == 0

    def test_the_public_modules_pass_mypy_strict(self, tmp_path):
        snippet = tmp_path / "gui.py"
        snippet.write_text(GUI_CONSUMER, encoding="utf-8")

        output, status = _mypy(snippet, tmp_path)

        assert status == 0, output
        assert '"Any"' not in output

    def test_a_wrong_call_is_rejected_by_mypy(self, tmp_path):
        """The check is real: misuse of the API is a type error."""
        snippet = tmp_path / "wrong.py"
        snippet.write_text(
            textwrap.dedent(CONSUMER).split("\nresult =")[0]
            + "\nTOOL.command_schema(3)\nTOOL.list_commands(limit='x')\n",
            encoding="utf-8",
        )

        output, status = _mypy(snippet, tmp_path)

        assert status == 1
        assert output.count("error:") == 2, output
