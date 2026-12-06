"""A tool's side of the computation standard (Nogat CMP): specs, checks and notices.

A tool lists its Tier A formulas in the ``SPECS`` of its formula modules
(``Tool.formula_specs``, ``Tool.tier_b``); each spec and its function keep the
standard (``spec_problems``) and give a card of Nogat's schema. ``checked_inputs``
turns a refusal into ``validation_error`` naming the input (``constraint_option`` for
a constraint between inputs) and issues the notices as warnings: an input outside its
applicability range or a violated applicability constraint as
``OutsideApplicability`` (``constraint_range`` names the quantity it bounds), an
unreferenced formula as ``UnreferencedFormula``; ``checked_outputs`` refuses a result
the formula must not return (``calculation_error``) and records the version. Nogat's
generated tests of a spec run on the toy's ``toy_ratio``.

Ported from Hydrolog's ``tests/contract/test_formulas.py``, the formula notices of its
``tests/unit/test_notices.py`` and its ``tests/unit/_formula_checks.py``.
"""

from __future__ import annotations

import math
import sys
import warnings
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import assume, example, given, settings

from nogat_core import _formulas
from nogat_core._formula_versions import recording
from nogat_core._formulas import (
    ERRORS,
    checked_inputs,
    checked_outputs,
    constraint_option,
    constraint_options,
    constraint_range,
    constraint_ranges,
    specs,
    tier_b,
)
from nogat_core._warnings import OutsideApplicability, UnreferencedFormula
from nogat_core.catalog.envelope import capture_warnings
from nogat_core.exceptions import CalculationError, InvalidParameterError
from nogat_core.nogat_formulas import (
    Case,
    Constraint,
    FormulaSpec,
    Output,
    Properties,
    Range,
    Scaling,
    Source,
    TierBSpec,
    Tolerance,
    Variable,
    assert_limits,
    assert_properties,
    assert_property_contract,
    card,
    range_cases,
    run_case,
    spec_problems,
    strategies,
    tolerance_problems,
    type_cases,
)
from nogat_core.schemas import validator
from tests.toy import TOOL
from tests.toy.formulas import RATIO, ratio

ROOT = Path(__file__).resolve().parents[2]
FORMULA_TESTS = sorted((ROOT / "tests").rglob("test_formulas*.py"))
"""The test files of the formulas of the toy."""

SOURCE = Source(citation="A source of the tests", locator="p. 1")


def _function(spec: FormulaSpec) -> Callable[..., object]:
    """Return the function a spec declares, by its import path."""
    module, name = spec.function.rsplit(".", 1)
    found: Callable[..., object] = getattr(sys.modules[module], name)
    return found


def _toy(
    name: str,
    applicability: Range | str = "unstated",
    constraints: tuple[Constraint, ...] = (),
    status: str = "oracle only",
) -> FormulaSpec:
    """A spec of y = x with the applicability and constraints of a test."""
    return FormulaSpec(
        name=name,
        title="A formula of the tests",
        function="tests.unit.test_formulas.identity",
        family="index",
        equation="y = x",
        latex="y = x",
        variables=(
            Variable(
                name="x",
                symbol="x",
                unit="-",
                physical=Range(test_low=-100.0, test_high=100.0, test_reason="a test"),
                applicability=applicability,  # type: ignore[arg-type]
                typical=Range(low=0.0, high=10.0, source=SOURCE),
            ),
        ),
        outputs=(Output(name="y", unit="-", physical=Range()),),
        sources=(SOURCE,),
        properties=Properties(
            units="homogeneous",
            scalings=(
                Scaling(
                    name="x",
                    inputs={"x": 1},
                    outputs={"y": 1},
                    tolerance=Tolerance(abs=0.0, reason="a test"),
                ),
            ),
        ),
        validation="none",
        formula_version=3,
        status=status,  # type: ignore[arg-type]
        constraints=constraints,
        no_traps_reason="a test",
    )


AT_LEAST_TWO = Constraint(
    name="x_at_least_two",
    cls="applicability",
    check=lambda values: values.real("x") >= 2.0,
    text="x >= 2",
    source=SOURCE,
    satisfied={"x": 5.0},
    violated={"x": 1.0},
)
NOT_NINE = Constraint(
    name="x_not_nine",
    cls="precondition",
    check=lambda values: values.real("x") != 9.0,
    text="x != 9",
    source=SOURCE,
    satisfied={"x": 5.0},
    violated={"x": 9.0},
)


@pytest.fixture
def registries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Empty the declarations of constraints for the time of a test."""
    monkeypatch.setattr(_formulas, "_CONSTRAINT_OPTIONS", {})
    monkeypatch.setattr(_formulas, "_CONSTRAINT_RANGES", {})


# --- the specs of a tool -------------------------------------------------------------


class TestSpecs:
    def test_the_tool_lists_the_specs_of_its_formula_modules(self):
        assert TOOL.formula_specs() == (RATIO,)
        assert TOOL.tier_b() == ()

    def test_specs_and_tier_b_follow_the_order_of_the_modules(self, monkeypatch):
        first, second = _toy("toy_first"), _toy("toy_second")
        rule = TierBSpec(
            name="toy_rule",
            function="tests.toy.rule",
            definition="a rule of the tests",
            convention="none",
            source=SOURCE,
        )
        one, two = ModuleType("toy_one"), ModuleType("toy_two")
        one.SPECS = (second,)  # type: ignore[attr-defined]
        one.TIER_B = (rule,)  # type: ignore[attr-defined]
        two.SPECS = (first, RATIO)  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "toy_one", one)
        monkeypatch.setitem(sys.modules, "toy_two", two)

        assert specs(["toy_one", "toy_two"]) == (second, first, RATIO)
        assert specs(["toy_two", "toy_one"]) == (first, RATIO, second)
        assert tier_b(["toy_two", "toy_one"]) == (rule,)
        assert specs([]) == tier_b([]) == ()

    def test_spec_names_are_unique(self):
        names = [spec.name for spec in TOOL.formula_specs()]

        assert len(names) == len(set(names))

    @pytest.mark.parametrize("spec", TOOL.formula_specs(), ids=lambda spec: spec.name)
    def test_the_spec_and_its_function_keep_the_standard(self, spec):
        assert spec_problems(spec, _function(spec), root=ROOT) == []

    @pytest.mark.parametrize("spec", TOOL.formula_specs(), ids=lambda spec: spec.name)
    def test_the_card_follows_nogats_schema(self, spec):
        validator("card-1").validate(card(spec))

    def test_every_applicability_constraint_names_the_range_its_notice_gives(self):
        """A violated applicability constraint is issued as ``outside_applicability``
        of the quantity it bounds, declared by ``constraint_range``."""
        declared = constraint_ranges()
        undeclared = [
            f"{spec.name}.{constraint.name}"
            for spec in TOOL.formula_specs()
            for constraint in spec.constraints
            if constraint.cls == "applicability"
            and (spec.name, constraint.name) not in declared
        ]

        assert undeclared == []

    @pytest.mark.parametrize(
        "path", FORMULA_TESTS, ids=lambda path: str(path.relative_to(ROOT))
    )
    def test_the_tests_of_a_formula_state_their_tolerances(self, path):
        assert tolerance_problems(path.read_text(encoding="utf-8"), str(path)) == []


# --- Nogat's generated tests of a spec ------------------------------------------------


class _Applicability(UserWarning):
    """The notice ``outside_applicability`` as Nogat's reference module reads it."""

    code = "outside_applicability"

    def __init__(self, details: Mapping[str, object]) -> None:
        super().__init__(f"outside_applicability: {dict(details)}")
        self.details = dict(details)


def as_standard(function: Callable[..., object]) -> Callable[..., object]:
    """Return ``function`` with its ``OutsideApplicability`` read as the standard's.

    The reference module reads ``details.variable`` of an input outside its range, or
    ``details.constraint`` of a violated constraint; the framework's warning names
    the input ``parameter``. Every other warning is issued as it was.
    """

    def call(**inputs: object) -> object:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = function(**inputs)
        for item in caught:
            message = item.message
            if isinstance(message, OutsideApplicability) and message.details:
                details = dict(message.details)
                if details.get("constraint") is None:
                    details = {"variable": details["parameter"], **details}
                warnings.warn(_Applicability(details), stacklevel=2)
            else:
                warnings.warn_explicit(
                    message, item.category, item.filename, item.lineno
                )
        return result

    call.__qualname__ = getattr(function, "__qualname__", "call")
    return call


RATIO_STANDARD = as_standard(ratio)
ZERO_DENOMINATOR = "denominator-physical_low"
"""The case of a zero denominator: the spec accepts it and the toy ends it in
``calculation_error`` on purpose, so that ``calc divide`` can fail with it."""
CASES = [
    case
    for case in range_cases(RATIO) + type_cases(RATIO)
    if case.id != ZERO_DENOMINATOR
]


class TestGeneratedTests:
    @pytest.mark.parametrize("case", CASES)
    def test_ranges_and_types(self, case: Case):
        run_case(RATIO, RATIO_STANDARD, case, ERRORS)

    def test_a_calculation_error_for_accepted_inputs_is_a_defect_of_the_spec(self):
        (zero,) = [c for c in range_cases(RATIO) if c.id == ZERO_DENOMINATOR]

        with pytest.raises(AssertionError):
            run_case(RATIO, RATIO_STANDARD, zero.values[0], ERRORS)  # type: ignore[arg-type]

    def test_a_notice_the_reference_module_cannot_read_fails_the_case(self):
        """Without :func:`as_standard` the notice names no input of the spec."""
        (low,) = [
            c
            for c in range_cases(RATIO)
            if c.id == "denominator-applicability_low_beyond"
        ]

        with pytest.raises(AssertionError):
            run_case(RATIO, ratio, low.values[0], ERRORS)  # type: ignore[arg-type]

    def test_limits_and_oracles(self):
        assert_limits(RATIO, RATIO_STANDARD, ERRORS)

    @settings(max_examples=50, derandomize=True, database=None, deadline=None)
    @given(inputs=strategies(RATIO))
    @example(inputs={"numerator": 3.0, "denominator": 0.2})
    def test_properties(self, inputs):
        numerator, denominator = inputs["numerator"], inputs["denominator"]
        assume(denominator > 0 and math.isfinite(numerator / denominator))

        assert_property_contract(RATIO, RATIO_STANDARD, inputs, ERRORS)
        assert_properties(RATIO, RATIO_STANDARD, inputs, ERRORS)


# --- checked_inputs and checked_outputs -----------------------------------------------


@pytest.mark.usefixtures("registries")
class TestCheckedInputs:
    def test_an_input_outside_its_applicability_range_warns_with_the_spec(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            ratio(3.0, 0.2)

        (warned,) = [w for w in caught if isinstance(w.message, OutsideApplicability)]
        assert warned.message.details == {
            "method": "toy_ratio",
            "parameter": "denominator",
            "field": "denominator",
            "value": 0.2,
            "minimum": 0.5,
            "maximum": 100.0,
            "constraint": None,
            "condition": None,
            "source": None,
        }

    def test_an_input_inside_its_range_gives_no_applicability_warning(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            assert ratio(3.0, 1.5) == pytest.approx(2.0, rel=1e-12)

        assert not [w for w in caught if isinstance(w.message, OutsideApplicability)]

    def test_an_input_outside_a_half_open_range_has_a_null_end(self):
        spec = _toy("toy_half_open", Range(low=2.0, high=math.inf, source=SOURCE))

        with pytest.warns(OutsideApplicability) as caught:
            checked_inputs(spec, x=1.0)

        assert caught[0].message.details == {
            "method": "toy_half_open",
            "parameter": "x",
            "field": "x",
            "value": 1.0,
            "minimum": 2.0,
            "maximum": None,
            "constraint": None,
            "condition": None,
            "source": None,
        }

    def test_an_open_end_has_no_warning(self):
        spec = _toy(
            "toy_open_end",
            Range(low=2.0, high=8.0, low_inclusive=False, source=SOURCE),
        )

        with pytest.raises(TypeError):
            checked_inputs(spec, x=1.0)

    def test_a_violated_constraint_warns_with_its_quantity(self):
        spec = _toy("toy_constraint", constraints=(AT_LEAST_TWO,))
        declared = constraint_range(
            spec,
            "x_at_least_two",
            parameter="twice_x",
            value=lambda values: 2.0 * values.real("x"),
            minimum=4.0,
        )

        with pytest.warns(OutsideApplicability) as caught:
            checked_inputs(spec, x=1.5)

        assert constraint_ranges()[("toy_constraint", "x_at_least_two")] is declared
        assert caught[0].message.details == {
            "method": "toy_constraint",
            "parameter": "twice_x",
            "field": "twice_x",
            "value": 3.0,
            "minimum": 4.0,
            "maximum": None,
            "constraint": "x_at_least_two",
            "condition": "x >= 2",
            "source": "A source of the tests, p. 1",
        }

    def test_a_held_constraint_gives_no_warning(self):
        spec = _toy("toy_held", constraints=(AT_LEAST_TWO,))
        constraint_range(
            spec,
            "x_at_least_two",
            parameter="x",
            value=lambda v: v.real("x"),
            minimum=2,
        )

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert checked_inputs(spec, x=2.0).real("x") == 2.0

    def test_an_undeclared_constraint_has_no_warning(self):
        spec = _toy("toy_undeclared", constraints=(AT_LEAST_TWO,))

        with pytest.raises(TypeError):
            checked_inputs(spec, x=1.0)

    def test_a_constraint_range_is_declared_once_for_an_applicability_constraint(self):
        spec = _toy("toy_declared", constraints=(AT_LEAST_TWO, NOT_NINE))

        with pytest.raises(ValueError):
            constraint_range(spec, "x", parameter="x", value=float, minimum=2.0)
        with pytest.raises(ValueError):
            constraint_range(spec, "x_not_nine", parameter="x", value=float, minimum=2)
        with pytest.raises(ValueError):
            constraint_range(spec, "x_at_least_two", parameter="x", value=float)
        constraint_range(spec, "x_at_least_two", parameter="x", value=float, minimum=2)
        with pytest.raises(ValueError):
            constraint_range(
                spec, "x_at_least_two", parameter="x", value=float, maximum=9
            )

    def test_the_declarations_are_returned_as_a_copy(self):
        spec = _toy("toy_copy", constraints=(AT_LEAST_TWO, NOT_NINE))
        constraint_range(spec, "x_at_least_two", parameter="x", value=float, minimum=2)
        constraint_option(spec, "x_not_nine", "x")

        constraint_ranges().clear()  # type: ignore[attr-defined]
        constraint_options().clear()  # type: ignore[attr-defined]

        assert list(constraint_ranges()) == [("toy_copy", "x_at_least_two")]
        assert constraint_options() == {("toy_copy", "x_not_nine"): "x"}

    def test_an_unreferenced_formula_warns_on_every_result(self):
        spec = _toy("toy_unreferenced", status="unreferenced")

        with capture_warnings() as notices:
            checked_inputs(spec, x=5.0)
            checked_inputs(spec, x=6.0)

        assert [(n.level, n.code, n.details) for n in notices] == [
            (
                "info",
                "unreferenced_formula",
                {
                    "formula": "toy_unreferenced",
                    "title": "A formula of the tests",
                    "formula_version": 3,
                },
            )
        ]

    def test_a_referenced_formula_gives_no_notice(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            checked_inputs(_toy("toy_oracle"), x=5.0)

    def test_the_toys_unreferenced_formula_warns(self):
        with pytest.warns(UnreferencedFormula) as caught:
            ratio(3.0, 1.5)

        assert caught[0].message.details["formula"] == "toy_ratio"


@pytest.mark.usefixtures("registries")
class TestRefusals:
    def test_an_input_outside_its_physical_range_is_a_validation_error_on_it(self):
        with pytest.raises(InvalidParameterError) as caught:
            ratio(3.0, -1.0)

        assert caught.value.code == "validation_error"
        assert caught.value.details["reason"] == "outside_physical_range"
        assert caught.value.details["option"] == "denominator"

    def test_an_input_of_a_wrong_type_is_a_validation_error_on_it(self):
        with pytest.raises(InvalidParameterError) as caught:
            ratio("three", 1.5)  # type: ignore[arg-type]

        assert caught.value.details["reason"] == "invalid_type"
        assert caught.value.details["option"] == "numerator"

    def test_a_failed_precondition_names_the_input_its_declaration_gives(self):
        spec = _toy("toy_precondition", constraints=(NOT_NINE,))
        with pytest.raises(InvalidParameterError) as before:
            checked_inputs(spec, x=9.0)

        constraint_option(spec, "x_not_nine", "x")
        with pytest.raises(InvalidParameterError) as after:
            checked_inputs(spec, x=9.0)

        assert before.value.details["reason"] == "precondition_failed"
        assert before.value.details["constraint"] == "x_not_nine"
        assert "option" not in before.value.details
        assert after.value.details["option"] == "x"
        assert checked_inputs(spec, x=8.0).real("x") == 8.0

    def test_a_constraint_option_is_declared_once_for_a_refusing_constraint(self):
        spec = _toy("toy_option", constraints=(AT_LEAST_TWO, NOT_NINE))

        with pytest.raises(ValueError):
            constraint_option(spec, "no_such_constraint", "x")
        with pytest.raises(ValueError):
            constraint_option(spec, "x_at_least_two", "x")
        constraint_option(spec, "x_not_nine", "x")
        with pytest.raises(ValueError):
            constraint_option(spec, "x_not_nine", "x")


class TestCheckedOutputs:
    def test_a_result_the_formula_must_not_return_is_a_calculation_error(self):
        with warnings.catch_warnings(), pytest.raises(CalculationError) as caught:
            warnings.simplefilter("ignore")
            ratio(3.0, 0.0)

        assert caught.value.code == "calculation_error"

    def test_an_output_beyond_its_physical_range_is_a_calculation_error(self):
        with pytest.raises(CalculationError):
            checked_outputs(RATIO, {"ratio": -1.0})

    def test_the_checked_output_is_returned_and_its_version_recorded(self):
        with recording() as used:
            checked = checked_outputs(RATIO, {"ratio": 2.5})

        assert checked.real("ratio") == 2.5
        assert used == {"toy_ratio": 3}

    def test_a_refused_output_records_no_version(self):
        with recording() as used, pytest.raises(CalculationError):
            checked_outputs(RATIO, {"ratio": math.nan})

        assert used == {}


def identity(x: float) -> float:
    """Return ``x``, the function of the specs of the tests (``y = x``)."""
    return x
