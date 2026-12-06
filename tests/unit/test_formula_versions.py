"""The versions of the formulas behind a result (Nogat CMP-2.8).

Ported from Hydrolog's ``tests/unit/test_formula_versions.py``; the formula of a real
run is the toy's ``toy_ratio`` (``formula_version`` 3, behind ``calc divide``).
"""

from __future__ import annotations

from nogat_core import CommandResult, record_formula, recording_formulas
from tests.toy import TOOL


def test_a_formula_is_recorded_in_every_block_around_it():
    with recording_formulas() as outer:
        record_formula("first", 1)
        with recording_formulas() as inner:
            record_formula("second", 2)

    assert inner == {"second": 2}
    assert outer == {"first": 1, "second": 2}


def test_nothing_is_recorded_outside_a_block():
    record_formula("first", 1)

    with recording_formulas() as found:
        pass

    assert found == {}


def test_the_envelope_carries_the_versions_sorted_and_only_when_a_formula_ran():
    plain = CommandResult(
        command="calc divide",
        inputs={},
        result={},
        result_schema="toy-x/1",
        tool="toy",
        version="1",
    )
    versioned = CommandResult(
        command="calc divide",
        inputs={},
        result={},
        result_schema="toy-x/1",
        tool="toy",
        version="1",
        formula_versions={"second": 2, "first": 1},
    )

    assert "formula_versions" not in plain.to_dict()
    assert list(versioned.to_dict()["formula_versions"].items()) == [
        ("first", 1),
        ("second", 2),
    ]


def test_a_run_records_the_formulas_of_its_operation_and_no_other():
    divided = TOOL.run_command("calc divide", {"numerator": 3, "denominator": 1.5})
    added = TOOL.run_command("calc add", {"a": 1, "b": 2})

    assert divided.to_dict()["formula_versions"] == {"toy_ratio": 3}
    assert "formula_versions" not in added.to_dict()


def test_a_run_inside_a_block_is_recorded_there_too():
    with recording_formulas() as found:
        TOOL.run_command("calc divide", {"numerator": 3, "denominator": 1.5})

    assert found == {"toy_ratio": 3}
