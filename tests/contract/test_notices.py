"""Contract tests of the notice codes that the toy's runs emit (Hydrolog plan D16).

Every example of every command runs offline from the repository root, as in
``test_catalog.py``, and so do the calls of :data:`CALLS`, which reach the notices
that no example gives (a former name, a value outside a range). Each notice of their
envelopes has a code of the tool's registry (``Tool.notices``) with the level of the
registry, never the catch-all code of a warning of another library, and the details
and message that the registry promises: exactly the detail keys of the code, and the
registry's wording of them as the message (``NoticeSpec.message``); an ``own_text``
code carries no details.

Ported from Hydrolog's ``tests/contract/test_notices.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from nogat_core import Command
from tests.toy import TOOL

ROOT = Path(__file__).resolve().parents[2]
"""The repository root, which the examples name their input files from."""
COMMANDS = TOOL.commands()
CATCH_ALL = frozenset({"user_warning", "runtime_warning"})
CALLS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("calc divide", {"numerator": 3, "denominator": 0.2}),
    ("calc scale", {"value": 1, "factor": 20}),
    ("calc plus", {"a": 1, "addend": 2}),
    ("calc mean", {"values": [4, -1]}),
    ("commands schema", {"command": "calc plus"}),
)
"""Calls that give the notices the examples do not: each code of the toy's runs."""


def _examples() -> list[Any]:
    return [
        pytest.param(command, number, id=f"{command.name}#{number}")
        for command in COMMANDS
        for number in range(len(command.examples))
    ]


def _example_notices(
    command: Command, number: int, tmp_path: Path
) -> list[dict[str, Any]]:
    """The notices of an example, its outputs moved into ``tmp_path``."""
    options = dict(command.examples[number])
    for name, value in command.examples[number].items():
        if command.option(name).path_role == "output":
            options[name] = str(tmp_path / Path(str(value)).name)
    notices: list[dict[str, Any]] = TOOL.run_command(command, options).to_dict()[
        "notices"
    ]
    return notices


def _problems(notice: dict[str, Any]) -> list[str]:
    """List what is wrong with one notice (empty when nothing)."""
    code = notice["code"]
    spec = TOOL.notices.get(code)
    if spec is None:
        return [f"{code}: not in the registry"]
    problems = []
    if notice["level"] != spec.level:
        problems.append(f"{code}: level {notice['level']}, registered {spec.level}")
    if code in CATCH_ALL:
        problems.append(f"{code}: a warning without a code of its own")
    details = dict(notice.get("details", {}))
    if spec.own_text:
        if details:
            problems.append(f"{code}: carries the details {sorted(details)}")
        return problems
    if set(details) != set(spec.details):
        problems.append(f"{code}: details {sorted(details)}, registered {spec.details}")
    elif notice["message"] != spec.message(details):
        problems.append(f"{code}: the message is not the registry's wording")
    return problems


@pytest.fixture(autouse=True)
def repository_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run from the repository root: examples name their input files relative to it."""
    monkeypatch.chdir(ROOT)


class TestTheNoticesOfTheRuns:
    @pytest.mark.parametrize(("command", "number"), _examples())
    def test_every_notice_of_an_example_has_a_registered_code_details_and_message(
        self, command, number, tmp_path
    ):
        notices = _example_notices(command, number, tmp_path)
        assert [problem for notice in notices for problem in _problems(notice)] == []

    @pytest.mark.parametrize(
        ("name", "options"),
        CALLS,
        ids=[f"{name}#{i}" for i, (name, _) in enumerate(CALLS)],
    )
    def test_every_notice_of_a_call_has_a_registered_code_details_and_message(
        self, name, options
    ):
        notices = TOOL.run_command(name, options).to_dict()["notices"]
        assert notices
        assert [problem for notice in notices for problem in _problems(notice)] == []
