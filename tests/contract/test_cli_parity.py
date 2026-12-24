"""Generic tests over *every* catalog command: the CLI and MCP against Python.

The tests are parametrized over the toy tool's catalog (``TOOL.commands()``), so a
command added to it is covered without touching this file. Conventions for examples:
paths are relative to the repository root and point to files that exist there
(``tests/toy/data``); options that write a file (``path_role="output"``) are
redirected to a scratch directory. The envelopes are compared in full; the only field
left out is the SHA-256 of a written file (``result.files``; a generated file may embed
the date or time), which is instead checked against the file on disk.

The MCP server is the toy's, in memory (:func:`szkarpawa.mcp.create_server`), with
the repository and the scratch directory allowed and writes allowed, so that it runs
every example as Python does.

Ported from Hydrolog's ``tests/contract/test_cli_parity.py``; the MCP side is new.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from szkarpawa.catalog.envelope import sha256_file
from szkarpawa.catalog.lines import format_command, option_arguments
from szkarpawa.catalog.spec import SWITCHES
from szkarpawa.cli import main
from szkarpawa.cli.args import MCP_WORD, SERVER_WORD
from szkarpawa.cli.parser import (
    GLOBAL_FLAGS,
    build_command_parser,
    parse_command_line,
)
from szkarpawa.cli.texts import text
from szkarpawa.exceptions import InvalidParameterError, error_document
from tests.toy import TOOL

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMANDS = TOOL.commands()
EXAMPLES = [
    pytest.param(command, index, id=f"{command.name}#{index}")
    for command in COMMANDS
    for index in range(len(command.examples))
]
AGENT_EXAMPLES = [
    pytest.param(command, index, id=f"{command.name}#{index}")
    for command in COMMANDS
    if command.agent_tool
    for index in range(len(command.examples))
]
CHECKED_EXAMPLES = [
    pytest.param(command, index, id=f"{command.name}#{index}")
    for command in COMMANDS
    if command.check is not None
    for index in range(len(command.examples))
]
FRAMEWORK_SCHEMAS = {
    TOOL.schema(kind)
    for kind in ("plan", "command-list", "commands", "config", "guide")
}


@pytest.fixture(autouse=True)
def _repository_root(monkeypatch):
    """Examples use paths relative to the repository root; a fixed terminal width."""
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.setenv("COLUMNS", "100")


def _scratch_outputs(command, example, directory: Path) -> dict:
    """The example with every output path moved into ``directory``."""
    adjusted = dict(example)
    for option in command.options:
        if option.writes and option.name in adjusted:
            suffix = Path(str(adjusted[option.name])).suffix
            adjusted[option.name] = str(directory / f"{option.name}{suffix}")
    return adjusted


def _written(envelope: dict) -> list[dict]:
    """The ``files`` of an envelope: ``result.files``, absent from most results."""
    result = envelope["result"]
    return result.get("files", []) if isinstance(result, dict) else []


def _without_digests(envelope: dict) -> dict:
    """The envelope without the SHA-256 of written files (a file may embed a time)."""
    stripped = json.loads(json.dumps(envelope))
    for record in _written(stripped):
        del record["sha256"]
    return stripped


def _api_envelope(command, example) -> dict:
    """The envelope of ``run_command``, with the files it wrote removed again.

    The CLI and MCP refuse to replace a file without ``force``, so they have to start
    from the state ``run_command`` started from.
    """
    envelope = TOOL.run_command(command, example).to_dict()
    for record in _written(envelope):
        os.remove(record["path"])
    return envelope


def _mcp_call(command, arguments, *allowed_dirs: Path) -> tuple[bool, dict]:
    """``(is_error, document)`` of one call of the toy's MCP server."""
    pytest.importorskip("mcp")
    import anyio
    from mcp import Client

    from szkarpawa.mcp import create_server

    server = create_server(TOOL, allowed_dirs=allowed_dirs, allow_writes=True)

    async def scenario():
        async with Client(server) as client:
            return await client.call_tool(command.operation_id, arguments)

    result = anyio.run(scenario)
    document = result.structured_content
    assert json.loads(result.content[0].text) == document
    return bool(result.is_error), document


def test_the_catalog_is_not_empty():
    assert COMMANDS and EXAMPLES and AGENT_EXAMPLES and CHECKED_EXAMPLES


@pytest.mark.parametrize(("command", "index"), EXAMPLES)
def test_json_envelope_equals_run_command(command, index, capsys, tmp_path):
    example = _scratch_outputs(command, command.examples[index], tmp_path)
    expected = _api_envelope(command, example)

    argv = [*command.name.split(), *option_arguments(command, example), "--json"]
    code = main(TOOL, [*argv, "--quiet"])
    out, err = capsys.readouterr()

    assert (code, err) == (0, "")
    assert out.count("\n") == 1, "the envelope is one line"
    envelope = json.loads(out)
    assert _without_digests(envelope) == _without_digests(expected)
    for record in _written(envelope):
        assert sha256_file(record["path"]) == record["sha256"]


@pytest.mark.parametrize(("command", "index"), AGENT_EXAMPLES)
def test_mcp_envelope_equals_run_command(command, index, tmp_path):
    example = _scratch_outputs(command, command.examples[index], tmp_path)
    expected = _api_envelope(command, example)

    is_error, envelope = _mcp_call(command, example, REPO_ROOT, tmp_path)

    assert is_error is False
    assert _without_digests(envelope) == _without_digests(expected)
    for record in _written(envelope):
        assert sha256_file(record["path"]) == record["sha256"]


@pytest.mark.parametrize("lang", ["pl", "en"])
@pytest.mark.parametrize(("command", "index"), EXAMPLES)
def test_human_summary_of_every_example(command, index, lang, capsys, tmp_path):
    example = _scratch_outputs(command, command.examples[index], tmp_path)
    result = _api_envelope(command, example)["result"]

    code = main(
        TOOL,
        [
            *command.name.split(),
            *option_arguments(command, example),
            *("--lang", lang, "--quiet"),
        ],
    )
    out, err = capsys.readouterr()

    assert (code, err) == (0, "")
    assert out.endswith("\n") and not out.endswith("\n\n")
    lines = out.splitlines()
    schema = result.get("schema") if isinstance(result, dict) else None
    if schema == TOOL.schema("commands"):
        # The description of commands has no title line: it starts with a command.
        assert lines[0].startswith(f"{result['commands'][0]['name']} (toy_")
    elif schema == TOOL.schema("guide") and "text" in result:
        # The guide is the text itself, ready to be redirected into a file.
        assert out == result["text"].rstrip("\n") + "\n"
    else:
        assert lines[0] == f"{command.name}: {command.summarize(lang)}"
    if schema in TOOL.renderers:
        own = TOOL.renderers[schema](result, lang)
        assert lines[1 : 1 + len(own)] == own
    elif schema == TOOL.schema("plan"):
        assert lines[1] == text("plan_title", lang)
    elif schema == TOOL.schema("command-list"):
        assert all(entry["name"] in out for entry in result["commands"])
    elif schema not in FRAMEWORK_SCHEMAS:
        assert any(line.startswith(text("result", lang)) for line in lines)


@pytest.mark.parametrize(("command", "index"), CHECKED_EXAMPLES)
def test_check_flag_prints_the_plan_of_check_command(command, index, capsys, tmp_path):
    example = _scratch_outputs(command, command.examples[index], tmp_path)
    expected = TOOL.check_command(command, example).to_dict()

    argv = [*command.name.split(), *option_arguments(command, example)]
    code = main(TOOL, [*argv, "--check", "--json"])
    out, err = capsys.readouterr()

    assert (code, err) == (0, "")
    assert json.loads(out) == expected
    assert expected["check"] is True
    assert expected["result"]["schema"] == TOOL.schema("plan")
    assert list(tmp_path.iterdir()) == [], "a plan writes nothing"


@pytest.mark.parametrize(("command", "index"), EXAMPLES)
def test_example_survives_the_round_trip_through_the_command_line(command, index):
    example = command.examples[index]
    line = parse_command_line(command, option_arguments(command, example))
    carried = {k: v for k, v in example.items() if v is not None}
    assert TOOL.validate_command(command, line.options) == TOOL.validate_command(
        command, carried
    )


def _missing_options_error(command) -> InvalidParameterError:
    """The error of ``run_command`` without options; skip a command that needs none."""
    try:
        TOOL.run_command(command, {})
    except InvalidParameterError as exc:
        return exc
    pytest.skip("the command needs no options")


@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command.name)
def test_missing_options_fail_like_run_command(command, capsys):
    expected = _missing_options_error(command)

    code = main(TOOL, ["--json", *command.name.split()])
    out, err = capsys.readouterr()

    assert out == ""
    assert code == expected.exit_code == 2
    # The last line of stderr is the English document (AGI-3.3).
    assert json.loads(err.splitlines()[-1]) == error_document(
        expected, command.name, "en", tool=TOOL.name
    )


@pytest.mark.parametrize(
    "command",
    [command for command in COMMANDS if command.agent_tool],
    ids=lambda command: command.name,
)
def test_mcp_refuses_missing_options_like_run_command(command):
    expected = _missing_options_error(command)

    is_error, document = _mcp_call(command, {})

    assert is_error is True
    assert document == error_document(expected, command.name, "en", tool=TOOL.name)


@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command.name)
def test_schema_flag_prints_the_command_schema(command, capsys):
    assert main(TOOL, [*command.name.split(), "--schema"]) == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert json.loads(out) == TOOL.command_schema(command).to_dict()


@pytest.mark.parametrize("lang", ["pl", "en"])
@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command.name)
def test_help_names_every_option_and_example(command, lang, capsys):
    assert main(TOOL, [*command.name.split(), "--help", "--lang", lang]) == 0
    out, _ = capsys.readouterr()
    options, _, rest = out.partition(text("former_title", lang))
    for option in command.options:
        assert option.flag in out, option.name
        if option.type == "boolean":
            assert ("--no-" + option.flag[2:] in out) is (option.name not in SWITCHES)
        for former in option.deprecated_flags:
            assert former not in options, "a former name is not among the options"
            assert former in rest
    for example in command.examples[:3]:
        # a reader has files of their own, not those of the tool's repository
        files = {
            option.name: Path(example[option.name]).name
            for option in command.options
            if option.path_role == "input" and example.get(option.name)
        }
        assert format_command(TOOL, command, {**example, **files}) in out
    assert command.summarize(lang) in out.replace("\n", " ")


@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command.name)
def test_no_option_collides_with_the_general_flags(command):
    taken = set(GLOBAL_FLAGS)
    for option in command.options:
        flags = {option.flag, *option.deprecated_flags}
        if option.type == "boolean":
            flags |= {"--no-" + flag[2:] for flag in tuple(flags)}
        assert not flags & taken, f"{command.name}: {option.name} collides"
        taken |= flags
    build_command_parser(command)  # raises ValueError on a collision


def test_no_group_is_called_like_a_server_word():
    groups = {command.group for command in COMMANDS}
    assert not groups & {MCP_WORD, SERVER_WORD}
