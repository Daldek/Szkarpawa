"""The example calls of the catalog are canonical lines that read back and run.

A consumer stores and passes on the lines of the catalog (Nogat ECO-054, the command
line a GUI shows): ``parse_command`` must read every one into a call that
``format_command`` writes as the same line, and that call must run.

Ported from Hydrolog's ``tests/contract/test_command_lines.py`` onto the toy tool; the
round trip ``format_command(tool, *parse_command(tool, line)) == line`` of every
example is in ``tests/unit/test_catalog_lines.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nogat_core import Command
from nogat_core.catalog.document import catalog_document
from nogat_core.catalog.lines import format_command, parse_command
from tests.toy import TOOL

ROOT = Path(__file__).resolve().parents[2]
COMMANDS = TOOL.commands()
CALLS = {
    entry["name"]: [example["call"] for example in entry["examples"]]
    for entry in catalog_document(TOOL, COMMANDS)["commands"]
}


def _examples() -> list[Any]:
    return [
        pytest.param(command, number, id=f"{command.name}#{number}")
        for command in COMMANDS
        for number in range(len(command.examples))
    ]


def _outputs_into(command: Command, options: dict, directory: Path) -> dict:
    moved = dict(options)
    for name, value in options.items():
        if command.option(name).path_role == "output":
            moved[name] = str(directory / Path(str(value)).name)
    return moved


@pytest.mark.parametrize(("command", "number"), _examples())
def test_the_example_call_is_the_canonical_line_of_its_options(command, number):
    call = CALLS[command.name][number]
    example = {k: v for k, v in command.examples[number].items() if v is not None}

    parsed = parse_command(TOOL, call)

    assert call == format_command(TOOL, command.name, example)
    assert parsed.command == command.name
    assert parsed.run == {}
    assert TOOL.validate_command(command, parsed.options) == TOOL.validate_command(
        command, example
    )


@pytest.mark.parametrize(("command", "number"), _examples())
def test_the_call_read_from_the_line_runs(command, number, tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)  # examples name their inputs from the repository
    parsed = parse_command(TOOL, CALLS[command.name][number])

    envelope = TOOL.run_command(
        parsed.command, _outputs_into(command, parsed.options, tmp_path)
    ).to_dict()

    assert envelope["status"] == "ok"
    assert envelope["command"] == command.name
