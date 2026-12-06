"""The JSON Schema of the plan of a ``check`` run, ``<tool>-plan/1`` (DEV-19.10).

nogat-core writes the schema of every tool's plan (:func:`nogat_core.plan_json_schema`);
the plans of the toy's writing commands, of one output file or of a directory of
files, obey it.

Ported from the generic parts of Hydrolog's ``tests/contract/test_result_schemas.py``;
that the command list obeys ``command-list-1`` is tested in ``test_catalog.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from nogat_core import plan_directory, plan_json_schema, plan_output
from tests.toy import TOOL

PLAN = "toy-plan/1"
FILE_COMMANDS = [
    command
    for command in TOOL.commands()
    if command.check and "output" in {option.name for option in command.options}
]
"""The toy's commands with ``check`` and an ``output`` file."""


def _violations(document: object) -> list[str]:
    validator = Draft202012Validator(plan_json_schema("toy"))
    return [error.message for error in validator.iter_errors(document)]


def test_the_schema_is_valid_and_names_the_plan_of_its_tool():
    schema = plan_json_schema("toy")
    Draft202012Validator.check_schema(schema)
    assert schema["title"] == PLAN
    assert schema["properties"]["schema"] == {"const": PLAN}
    assert set(schema["required"]) == {"schema", "targets"}
    assert plan_json_schema("other")["properties"]["schema"] == {
        "const": "other-plan/1"
    }


def test_the_plan_schema_accepts_every_action_and_rejects_an_unknown_one():
    for action in ("write", "replace", "conflict"):
        target = {"option": "output", "path": "/tmp/a", "action": action}
        assert _violations({"schema": PLAN, "targets": [target]}) == []
    bad = {"option": "output", "path": "/tmp/a", "action": "delete"}
    assert _violations({"schema": PLAN, "targets": [bad]})


def test_the_plan_schema_takes_the_conflict_reasons_only():
    for reason in ("output_exists", "duplicate_output_name", "output_in_store"):
        target = {"option": "o", "path": "/a", "action": "conflict", "reason": reason}
        assert _violations({"schema": PLAN, "targets": [target]}) == []
    other = {"option": "o", "path": "/a", "action": "conflict", "reason": "busy"}
    assert _violations({"schema": PLAN, "targets": [other]})


def test_the_plan_schema_is_not_vacuous_and_keeps_its_version_for_new_fields():
    target = {"option": "output", "path": "/tmp/a", "action": "write"}
    plan = {"schema": PLAN, "targets": [target]}
    assert _violations({**plan, "added_later": [1]}) == []
    assert _violations({"schema": PLAN})
    assert _violations({**plan, "schema": "other-plan/1"})
    assert _violations({**plan, "targets": [{"option": "output", "action": "write"}]})


@pytest.mark.parametrize("command", FILE_COMMANDS, ids=lambda command: command.name)
def test_the_plan_of_a_check_run_obeys_its_schema(command, tmp_path):
    (tmp_path / "taken.out").write_text("x", encoding="utf-8")
    for target, action in (("fresh.out", "write"), ("taken.out", "conflict")):
        options = {
            name: value
            for name, value in command.examples[0].items()
            if name != "check"
        }
        options["output"] = str(tmp_path / target)
        plan = TOOL.check_command(command, options).to_dict()["result"]

        assert _violations(plan) == []
        assert [item["action"] for item in plan["targets"]] == [action]


def test_the_plan_of_a_directory_obeys_its_schema(tmp_path):
    directory = tmp_path / "out"
    names = ["B.csv", "A.csv"]

    def planned(where: Path = directory, **extra: Any) -> list[dict[str, Any]]:
        plan = plan_directory(
            "output_dir", where, names, force=extra.get("force", False)
        )
        document = plan_output(plan, "toy").result
        assert _violations(document) == []
        assert {item["option"] for item in document["targets"]} == {"output_dir"}
        return list(document["targets"])

    assert {item["action"] for item in planned()} == {"write"}
    assert not directory.exists(), "a plan creates nothing"

    directory.mkdir()
    for name in names:
        (directory / name).write_text("old", encoding="utf-8")
    assert {(item["action"], item["reason"]) for item in planned()} == {
        ("conflict", "output_exists")
    }
    assert {item["action"] for item in planned(force=True)} == {"replace"}

    store = tmp_path / "store"
    store.mkdir()
    (store / "kartograf-store.json").write_text("{}", encoding="utf-8")
    assert {(item["action"], item["reason"]) for item in planned(store / "plain")} == {
        ("conflict", "output_in_store")
    }
