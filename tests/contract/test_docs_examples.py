"""Executable examples of the user documentation (DOC-2.6), ported from Hydrolog's.

``docs/USAGE.md`` holds fenced code blocks. This module runs them, so an example
that stops working fails the gate. Each block is one test, named
``docs/USAGE.md:L42`` after the line of its opening fence. Blocks are independent
(a fresh directory and namespace each).

The usage guide's example tool is ``demo``: its files are the blocks whose info
string is
``python <path>`` (``python demo/tool.py``). They are not run by themselves; every
block runs in a directory that holds all of them, first on ``sys.path``, so a block
imports ``demo.tool`` as a tool's own code would. The other info strings:

``bash``
    Executed. A line that starts with ``demo `` runs in-process as
    ``szkarpawa.cli.main(TOOL, shlex.split(line)[1:])`` with the ``TOOL`` of
    ``demo.tool`` and must exit with 0. Empty and comment lines are skipped, a trailing
    ``\\`` continues the line on the next one and a trailing ``# comment`` is dropped.
    Lines that do not start with ``demo `` are ignored; a block without any is not a
    test. A server (``demo mcp``, ``demo server``) is never started: show it in an
    ``sh`` block.
``python``
    Executed with ``exec`` in a fresh namespace.
``json``
    Not executed; it must parse as JSON. A block with a line that is only ``...`` (an
    ellipsis) is skipped.
``json output``
    The output of the block it directly follows (the previous fenced block of the
    document, which must run: ``bash`` or ``python``). That block runs again and its
    stdout, which must be one JSON document, has to contain this one: object keys may
    be left out; scalars are equal (floats to a relative 1e-9); the string ``"..."`` as
    a value matches anything; lists have the same length, unless the last element is
    ``"..."``, which leaves the rest of the list free.

Any other info string (``sh``, ``console``, ``text``, ``toml``...) is not executed.

Every block runs with the variables of the settings unset (``DEMO_*``, ``NOGAT_*``)
and ``NOGAT_CONFIG`` pointing at a file that does not exist. A last check keeps the
usage guide's list of environment variables in step with the settings (DEV-18.3).
"""

from __future__ import annotations

import importlib
import json
import math
import os
import re
import shlex
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from szkarpawa import _settings
from szkarpawa.cli import main

REPOSITORY = Path(__file__).resolve().parents[2]
DOCUMENTS = ("docs/USAGE.md",)
PROGRAM = "demo"
"""The usage guide's example tool: its program name and its package."""
WILDCARD = "..."
ELLIPSIS_LINES = {"...", "…"}
FENCE = re.compile(r"^(?P<indent>\s*)(?P<ticks>`{3,})(?P<info>[^`]*)$")
FILE_INFO = re.compile(r"^python (?P<path>[\w/]+\.py)$")


@dataclass(frozen=True)
class Block:
    """A fenced code block of a document."""

    document: str
    line: int
    info: str
    code: str
    previous: Block | None

    @property
    def name(self) -> str:
        """Test id: the document and the line of the opening fence."""
        return f"{self.document}:L{self.line}"

    @property
    def path(self) -> str | None:
        """The path of a file block (``python demo/tool.py``), else ``None``."""
        found = FILE_INFO.match(self.info)
        return None if found is None else found["path"]


def closes(line: str, ticks: str) -> bool:
    """Whether ``line`` closes a fence opened with ``ticks``."""
    text = line.strip()
    return len(text) >= len(ticks) and set(text) == {"`"}


def parse_blocks(document: str, text: str) -> list[Block]:
    """Return the fenced blocks of ``text`` in order; ``previous`` links them."""
    lines = text.splitlines()
    blocks: list[Block] = []
    index = 0
    while index < len(lines):
        opening = FENCE.match(lines[index])
        if opening is None:
            index += 1
            continue
        start = index
        body: list[str] = []
        index += 1
        while index < len(lines) and not closes(lines[index], opening["ticks"]):
            body.append(lines[index].removeprefix(opening["indent"]))
            index += 1
        if index == len(lines):
            raise ValueError(f"{document}:L{start + 1}: the code fence is not closed")
        index += 1
        info = " ".join(opening["info"].split())
        previous = blocks[-1] if blocks else None
        blocks.append(
            Block(document, start + 1, info, "\n".join(body) + "\n", previous)
        )
    return blocks


def commands_of(code: str) -> list[str]:
    """The ``demo`` command lines of a ``bash`` block, continuations joined."""
    commands: list[str] = []
    line = ""
    for raw in code.splitlines():
        text = raw.strip()
        if not line and (not text or text.startswith("#")):
            continue
        if text.endswith("\\"):
            line += text[:-1].strip() + " "
            continue
        line = (line + text).strip()
        if line == PROGRAM or line.startswith(f"{PROGRAM} "):
            commands.append(line)
        line = ""
    return commands


def runs(block: Block) -> bool:
    """Whether the block is executed: ``python``, or ``bash`` with a command."""
    return block.info == "python" or (
        block.info == "bash" and bool(commands_of(block.code))
    )


def blocks_of(document: str) -> list[Block]:
    """The blocks of a document of the repository."""
    text = (REPOSITORY / document).read_text(encoding="utf-8")
    return parse_blocks(document, text)


def collect() -> list[Any]:
    """One test parameter per block that is executed or checked."""
    return [
        pytest.param(block, id=block.name)
        for document in DOCUMENTS
        for block in blocks_of(document)
        if runs(block) or block.info in ("json", "json output")
    ]


def run_line(block: Block, line: str, capsys: pytest.CaptureFixture[str]) -> str:
    """Run one ``demo`` line in-process; return its stdout."""
    words = shlex.split(line, comments=True)
    if words[1:2] in (["mcp"], ["server"]) and not {"-h", "--help"} & set(words):
        pytest.fail(f"{block.name}: `{line}` starts a server; fence it as `sh`")
    tool = importlib.import_module(f"{PROGRAM}.tool").TOOL
    capsys.readouterr()
    status = main(tool, words[1:])
    captured = capsys.readouterr()
    if status != 0:
        pytest.fail(f"{block.name}: `{line}` exited with {status}\n{captured.err}")
    return captured.out


def run_python(block: Block, capsys: pytest.CaptureFixture[str]) -> str:
    """Execute a ``python`` block in a fresh namespace; return its stdout."""
    capsys.readouterr()
    namespace: dict[str, Any] = {"__name__": "__documentation__"}
    exec(compile(block.code, block.name, "exec"), namespace)
    return capsys.readouterr().out


def execute(block: Block, capsys: pytest.CaptureFixture[str]) -> str:
    """Run a block; return the stdout that a ``json output`` block shows."""
    if block.info == "python":
        return run_python(block, capsys)
    output = ""
    for line in commands_of(block.code):
        output = run_line(block, line, capsys)
    return output


def mismatches(expected: Any, actual: Any, path: str = "$") -> list[str]:
    """Where ``expected`` is not contained in ``actual`` (rules: module docstring)."""
    if isinstance(expected, str) and expected == WILDCARD:
        return []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path}: expected an object, found {actual!r}"]
        problems: list[str] = []
        for key, value in expected.items():
            if key in actual:
                problems += mismatches(value, actual[key], f"{path}.{key}")
            else:
                problems.append(f"{path}.{key}: missing")
        return problems
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return [f"{path}: expected a list, found {actual!r}"]
        open_ended = bool(expected) and expected[-1] == WILDCARD
        shown = expected[:-1] if open_ended else expected
        if len(actual) < len(shown) or (not open_ended and len(actual) > len(shown)):
            more = "or more " if open_ended else ""
            return [f"{path}: expected {len(shown)} {more}items, found {len(actual)}"]
        return [
            problem
            for index, value in enumerate(shown)
            for problem in mismatches(value, actual[index], f"{path}[{index}]")
        ]
    return (
        []
        if same_scalar(expected, actual)
        else [f"{path}: expected {expected!r}, found {actual!r}"]
    )


def same_scalar(expected: Any, actual: Any) -> bool:
    """Equality of JSON scalars: ``True`` is not ``1``; floats to a relative 1e-9."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    numbers = (int, float)
    if isinstance(expected, numbers) and isinstance(actual, numbers):
        if isinstance(expected, int) and isinstance(actual, int):
            return expected == actual
        return math.isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-12)
    return bool(expected == actual)


def check_json(block: Block) -> None:
    """A ``json`` block parses, unless it holds an ellipsis line."""
    lines = {line.strip().rstrip(",") for line in block.code.splitlines()}
    if lines & ELLIPSIS_LINES:
        pytest.skip(f"{block.name} holds an ellipsis line")
    try:
        json.loads(block.code)
    except ValueError as error:
        pytest.fail(f"{block.name} is not valid JSON: {error}")


def check_output(block: Block, capsys: pytest.CaptureFixture[str]) -> None:
    """A ``json output`` block is contained in the stdout of the block before it."""
    source = block.previous
    if source is None or not runs(source):
        pytest.fail(
            f"{block.name}: `json output` must directly follow a block that runs"
        )
    try:
        expected = json.loads(block.code)
    except ValueError as error:
        pytest.fail(
            f"{block.name} is not valid JSON ('...' is a value, not a line): {error}"
        )
    output = execute(source, capsys)
    try:
        actual = json.loads(output)
    except ValueError:
        pytest.fail(
            f"{block.name}: the stdout of {source.name} is not one JSON document "
            f"(use --json, print only JSON): {output[:200]!r}"
        )
    problems = mismatches(expected, actual)
    assert not problems, f"{block.name} differs from the output of {source.name}:\n" + (
        "\n".join(problems)
    )


def _forget_the_example() -> None:
    for name in [*sys.modules]:
        if name == PROGRAM or name.startswith(f"{PROGRAM}."):
            del sys.modules[name]


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A fresh directory with the example tool's files, first on ``sys.path``."""
    for document in DOCUMENTS:
        for block in blocks_of(document):
            if block.path is not None:
                target = tmp_path / block.path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(block.code, encoding="utf-8")
    for name in list(os.environ):
        if name.startswith((f"{PROGRAM.upper()}_", "NOGAT_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("NOGAT_CONFIG", str(tmp_path / "absent.toml"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    _forget_the_example()
    yield tmp_path
    _forget_the_example()


@pytest.mark.parametrize("block", collect())
def test_documented_example_works(
    block: Block, workdir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if block.info == "json":
        check_json(block)
    elif block.info == "json output":
        check_output(block, capsys)
    else:
        execute(block, capsys)


def test_the_usage_guide_shows_a_whole_tool() -> None:
    paths = [block.path for block in blocks_of("docs/USAGE.md") if block.path]
    assert f"{PROGRAM}/tool.py" in paths
    assert len(paths) == len(set(paths))


def test_output_match_is_a_subset_with_wildcards() -> None:
    actual = {"a": 1, "b": {"c": [1, 2, 3], "d": 0.30000000000000004}, "e": None}
    shown = {"a": 1, "b": {"c": [1, "..."], "d": 0.3}, "e": None}
    assert mismatches(shown, actual) == []
    assert mismatches({"a": "...", "b": {"c": [1, 2, 3]}}, actual) == []
    wrong = [{"a": 2}, {"x": 1}, {"b": {"c": [1, 2]}}, {"b": {"c": [1, 2, 4]}}]
    wrong += [{"b": {"c": []}}, {"e": 0}, {"a": True}, {"b": {"d": 0.31}}]
    for document in wrong:
        assert mismatches(document, actual), document


def test_fences_files_and_commands_are_found_in_a_document() -> None:
    text = (
        "intro\n```bash\ndemo series mean --values 1\n```\n\n- item\n\n"
        "  ````text\n  ```\n  ````\n  ```json output\n  {}\n  ```\n"
        "```python demo/tool.py\nTOOL = None\n```\n"
    )
    blocks = parse_blocks("x.md", text)
    assert [(block.line, block.info) for block in blocks] == [
        (2, "bash"),
        (8, "text"),
        (11, "json output"),
        (14, "python demo/tool.py"),
    ]
    assert blocks[1].code == "```\n"
    assert blocks[2].previous is blocks[1]
    assert [block.path for block in blocks] == [None, None, None, "demo/tool.py"]
    assert not runs(blocks[3])
    code = (
        "uv sync\n# note\ndemo series mean \\\n  --values 1,2\n\ndemo commands list\n"
    )
    assert commands_of(code) == [
        "demo series mean --values 1,2",
        "demo commands list",
    ]


class ReadVariables(Mapping[str, str]):
    """An empty environment that records the variables asked for."""

    def __init__(self) -> None:
        self.read: set[str] = set()

    def __getitem__(self, key: str) -> str:
        self.read.add(key)
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0


def _as_documented(name: str) -> str:
    """How the documents write a variable that the settings read for the tool ``x``."""
    if name.startswith("X_"):
        return "<TOOL>_" + name.removeprefix("X_")
    if name == "NOGAT_CONFIG":
        return name
    assert name.removeprefix("NOGAT_").lower() in _settings.KEYS, name
    return "NOGAT_<KEY>"


def test_usage_guide_and_env_example_name_every_variable_the_settings_read() -> None:
    environment = ReadVariables()
    for key in _settings.KEYS:
        _settings.resolve_setting(key, tool="x", environ=environment, file_data={})
    _settings.config_path(environment)
    _settings.api_key("x", environment)
    _settings.credential_source("x", "X_FRONT_KEY", environment)
    # where a system keeps the user's configuration
    systems = {"XDG_CONFIG_HOME", "LOCALAPPDATA"}
    shown = {_as_documented(name) for name in environment.read - systems}
    assert {
        "<TOOL>_LANG",
        "<TOOL>_API_KEY_FILE",
        "NOGAT_<KEY>",
        "NOGAT_CONFIG",
    } <= shown
    usage = (REPOSITORY / "docs" / "USAGE.md").read_text(encoding="utf-8")
    example = (REPOSITORY / ".env.example").read_text(encoding="utf-8")
    assert not {name for name in shown if f"`{name}`" not in usage}
    assert not {name for name in shown - {"NOGAT_<KEY>"} if name not in example}
