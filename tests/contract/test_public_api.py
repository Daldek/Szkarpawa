"""Contract tests of the public Python API of nogat-core (AGI-7.1, AGI-7.3).

``nogat_core.__all__`` is the public API; every name of it imports, lazily: importing
the package loads none of its modules and no heavy library. A tool that declares
itself with a :class:`~nogat_core.Tool` and calls the functions of AGI-2.1 on it
type-checks under ``mypy --strict``.

Ported from Hydrolog's ``tests/contract/test_public_api.py``; the behaviour of the
five functions is tested on the toy in ``tests/unit/test_catalog_core.py``.
"""

from __future__ import annotations

import importlib
import subprocess
import sys
import textwrap

import pytest

import nogat_core

CONSUMER = """
from nogat_core import CommandResult, Tool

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
    """``nogat_core.__all__`` is the public API."""

    @pytest.mark.parametrize("name", nogat_core.__all__)
    def test_every_name_is_importable(self, name):
        module = importlib.import_module("nogat_core")
        assert getattr(module, name) is not None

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
        } <= set(nogat_core.__all__)

    def test_the_error_classes_and_the_registry_are_exported(self):
        assert issubclass(nogat_core.InvalidParameterError, nogat_core.NogatCoreError)
        assert "validation_error" in nogat_core.ERROR_CODES

    def test_there_are_no_duplicates(self):
        assert len(set(nogat_core.__all__)) == len(nogat_core.__all__)

    def test_dir_lists_the_public_names(self):
        assert set(nogat_core.__all__) <= set(dir(nogat_core))

    def test_an_unknown_name_is_an_attribute_error(self):
        with pytest.raises(AttributeError):
            nogat_core.no_such_name  # type: ignore[attr-defined]  # noqa: B018


class TestImport:
    """Importing the package is cheap: no module of it, no heavy library."""

    HEAVY = ("numpy", "scipy", "jsonschema", "hypothesis", "mcp", "starlette")

    def test_import_nogat_core_loads_no_module_of_it_and_no_heavy_library(self):
        done = _python(
            f"""
            import sys
            import nogat_core
            loaded = [m for m in {self.HEAVY!r} if m in sys.modules]
            assert not loaded, loaded
            own = [m for m in sys.modules if m.startswith("nogat_core.")]
            assert not own, own
            """
        )
        assert done.returncode == 0, done.stderr

    def test_declaring_a_tool_loads_no_heavy_library(self):
        done = _python(
            f"""
            import sys
            from nogat_core import Command, Option, OperationOutput, Tool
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
            import nogat_core
            assert "nogat_core.guide" not in sys.modules
            nogat_core.Guide
            assert "nogat_core.guide" in sys.modules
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
