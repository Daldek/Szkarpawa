"""The library API a tool's formula and result modules import (Nogat AGI-7.1).

Statystyk's formula modules check their inputs and outputs, end a failed result and
serialize their result dataclasses with these names, and its tests read the declared
ranges of applicability constraints. They are public in ``szkarpawa.__all__``; the
private modules ``szkarpawa._formulas`` and ``szkarpawa._serialization`` behind them
change without notice. Each test below keeps the behaviour a tool relies on, through
the public name only.
"""

from __future__ import annotations

import dataclasses
import json
import math
import warnings

import numpy as np
import pytest

import szkarpawa
from szkarpawa import (
    FORMULA_ERRORS,
    CalculationError,
    InvalidParameterError,
    JsonResultMixin,
    OutsideApplicability,
    checked_inputs,
    checked_outputs,
    constraint_range,
    constraint_ranges,
    recording_formulas,
)
from szkarpawa.nogat_formulas import Constraint, Source
from tests.toy.formulas import RATIO

LIBRARY_API = {
    "FORMULA_ERRORS",
    "JsonResultMixin",
    "checked_inputs",
    "checked_outputs",
    "constraint_ranges",
}
"""The names a tool takes for its formulas and results (Statystyk's imports)."""


def test_the_library_names_are_public():
    assert set(szkarpawa.__all__) >= LIBRARY_API


@pytest.mark.filterwarnings("ignore::szkarpawa.UnreferencedFormula")
class TestCheckedInputs:
    def test_the_checked_inputs_are_returned(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error", OutsideApplicability)
            values = checked_inputs(RATIO, numerator=3.0, denominator=2.0)

        assert values.real("numerator") == 3.0
        assert values.real("denominator") == 2.0

    def test_a_refused_input_is_an_invalid_parameter_naming_it(self):
        with pytest.raises(InvalidParameterError) as caught:
            checked_inputs(RATIO, numerator=3.0, denominator=-1.0)

        assert caught.value.details["option"] == "denominator"

    def test_an_input_outside_its_applicability_warns(self):
        with pytest.warns(OutsideApplicability) as caught:
            checked_inputs(RATIO, numerator=3.0, denominator=0.1)

        assert caught[0].message.details["parameter"] == "denominator"


class TestCheckedOutputs:
    def test_a_result_records_the_formula_version(self):
        with recording_formulas() as record:
            checked = checked_outputs(RATIO, {"ratio": 1.5})

        assert checked.real("ratio") == 1.5
        assert record == {"toy_ratio": 3}

    def test_a_result_beyond_its_physical_range_is_a_calculation_error(self):
        with pytest.raises(CalculationError):
            checked_outputs(RATIO, {"ratio": -1.0})

    def test_a_result_that_is_not_finite_is_a_calculation_error(self):
        with pytest.raises(CalculationError):
            checked_outputs(RATIO, {"ratio": math.inf})


class TestFormulaErrors:
    """A formula module ends a failed result with ``FORMULA_ERRORS.calculation``."""

    def test_calculation_is_a_calculation_error_with_its_details(self):
        error = FORMULA_ERRORS.calculation("no fit", {"method": "toy"})

        assert isinstance(error, CalculationError)
        assert error.details == {"method": "toy"}

    def test_validation_is_an_invalid_parameter_naming_the_input(self):
        error = FORMULA_ERRORS.validation("refused", {"variable": "denominator"})

        assert isinstance(error, InvalidParameterError)
        assert error.details["option"] == "denominator"


class TestJsonResultMixin:
    @dataclasses.dataclass
    class Result(JsonResultMixin):
        values: np.ndarray
        count: int

    def test_to_dict_gives_plain_json_values(self):
        result = self.Result(values=np.array([1.0, np.nan]), count=np.int64(2))

        assert result.to_dict() == {"values": [1.0, None], "count": 2}

    def test_to_json_is_the_dict_as_json(self):
        result = self.Result(values=np.array([1.0, 2.0]), count=2)

        assert json.loads(result.to_json()) == result.to_dict()

    def test_the_mixin_adds_no_field(self):
        assert [field.name for field in dataclasses.fields(self.Result)] == [
            "values",
            "count",
        ]


def test_constraint_ranges_lists_a_declared_range():
    """A tool's test checks that each applicability constraint declares its range."""
    spec = dataclasses.replace(
        RATIO,
        name="toy_ratio_library_api",
        constraints=(
            Constraint(
                name="numerator_small",
                cls="applicability",
                check=lambda values: values.real("numerator") <= 10.0,
                text="n <= 10",
                source=Source(citation="A source of the tests", locator="p. 1"),
                satisfied={"numerator": 1.0, "denominator": 1.0},
                violated={"numerator": 20.0, "denominator": 1.0},
            ),
        ),
    )
    declared = constraint_range(
        spec,
        "numerator_small",
        parameter="numerator",
        value=lambda values: values.real("numerator"),
        maximum=10.0,
    )

    ranges = constraint_ranges()

    assert ranges[("toy_ratio_library_api", "numerator_small")] is declared
    assert declared.maximum == 10.0
    assert declared.minimum is None
