"""Typical ranges of formulas and models, each with its source: a tool's table."""

import dataclasses
import inspect
import warnings

import pytest

from nogat_core._ranges import RangeTable, TypicalRange
from nogat_core._warnings import OutsideApplicability, OutsideUnverifiedRange
from tests.toy import TOOL
from tests.toy.registry import RANGES

LENGTH = TypicalRange("m", "length_km", 0.1, 1.2, "km", "Source", "Źródło")
UNVERIFIED = TypicalRange(
    "m",
    "n",
    1.0,
    10.0,
    "-",
    "Data to be verified",
    "Dane do weryfikacji",
    notice="outside_unverified_range",
    verified=False,
)
SHARE = TypicalRange(
    "m", "share", 0.1, 0.5, "-", "Source", "Źródło", relative_to="area"
)
TABLE = RangeTable([LENGTH, UNVERIFIED, SHARE])


def _formula(length_km: float) -> None:
    """A formula that checks its parameter against its range, as a tool's does."""
    LENGTH.check(length_km)


def _model(length_km: float) -> None:
    """A model that checks its parameter in the table, as a tool's does."""
    TABLE.warn_if_outside("m", "length_km", length_km)


def _next_line() -> int:
    """Return the number of the line after the caller's."""
    frame = inspect.currentframe()
    assert frame is not None and frame.f_back is not None
    return frame.f_back.f_lineno + 1


class TestTypicalRange:
    """One range: its declaration and its check."""

    @pytest.mark.parametrize(
        ("notice", "verified"),
        [("outside_applicability", False), ("outside_unverified_range", True)],
    )
    def test_a_range_is_unverified_if_and_only_if_its_notice_says_so(
        self, notice, verified
    ):
        with pytest.raises(ValueError):
            TypicalRange(
                "m", "x", 0.0, 1.0, "-", "S", "Ź", notice=notice, verified=verified
            )

    @pytest.mark.parametrize("value", [0.1, 0.5, 1.2])
    def test_a_value_inside_or_on_a_bound_gives_no_warning(self, value):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            LENGTH.check(value)

    @pytest.mark.parametrize("value", [0.05, 2.0])
    def test_a_value_outside_warns_with_the_range(self, value):
        with pytest.warns(OutsideApplicability) as caught:
            LENGTH.check(value)

        (warning,) = caught
        assert type(warning.message) is OutsideApplicability
        assert warning.message.details == {
            "method": "m",
            "parameter": "length_km",
            "field": "length_km",
            "value": value,
            "minimum": 0.1,
            "maximum": 1.2,
            "constraint": None,
            "condition": None,
            "source": None,
        }

    def test_the_warning_points_at_the_caller_of_the_formula(self):
        with pytest.warns(OutsideApplicability) as caught:
            line = _next_line()
            _formula(2.0)

        assert (caught[0].filename, caught[0].lineno) == (__file__, line)

    def test_a_range_to_be_verified_says_so(self):
        with pytest.warns(OutsideApplicability) as caught:
            UNVERIFIED.check(12.0)

        assert type(caught[0].message) is OutsideUnverifiedRange
        assert caught[0].message.details["maximum"] == 10.0

    def test_the_bounds_of_a_relative_range_are_shares_of_the_scale(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            SHARE.check(4.0, scale=10.0)
        with pytest.warns(OutsideApplicability) as caught:
            SHARE.check(6.0, scale=10.0)

        details = caught[0].message.details
        assert (details["minimum"], details["maximum"]) == (1.0, 5.0)

    @pytest.mark.parametrize(
        "entry",
        [
            TypicalRange("m", "x", 0.0, None, "-", "S", "Ź"),
            TypicalRange("m", "x", None, 1.0, "-", "S", "Ź"),
            TypicalRange("m", "x", 0.0, 1.0, "-", "S", "Ź", notice="values_removed"),
        ],
    )
    def test_only_a_two_sided_range_of_a_range_notice_is_checked(self, entry):
        with pytest.raises(TypeError):
            entry.check(5.0)


class TestRangeTable:
    """A tool's table, read by ``(method, parameter)``."""

    def test_a_range_is_read_by_method_and_parameter(self):
        assert TABLE["m", "n"] is UNVERIFIED
        with pytest.raises(KeyError):
            TABLE["m", "x"]

    def test_the_table_keeps_its_order(self):
        assert list(TABLE) == [("m", "length_km"), ("m", "n"), ("m", "share")]
        assert len(TABLE) == 3
        assert TABLE.of("m") == (LENGTH, UNVERIFIED, SHARE)
        assert TABLE.of("other") == ()
        assert len(RangeTable()) == 0

    def test_a_range_given_twice_is_refused(self):
        with pytest.raises(ValueError):
            RangeTable([LENGTH, UNVERIFIED, dataclasses.replace(LENGTH, maximum=9.0)])

    def test_a_value_is_checked_against_the_range_of_its_key(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            TABLE.warn_if_outside("m", "share", 4.0, scale=10.0)
        with pytest.warns(OutsideApplicability) as caught:
            TABLE.warn_if_outside("m", "length_km", 5.0)
            TABLE.warn_if_outside("m", "n", 0.5)

        assert [type(w.message) for w in caught] == [
            OutsideApplicability,
            OutsideUnverifiedRange,
        ]

    def test_the_warning_points_at_the_caller_of_the_model(self):
        with pytest.warns(OutsideApplicability) as caught:
            line = _next_line()
            _model(2.0)

        assert (caught[0].filename, caught[0].lineno) == (__file__, line)

    def test_a_key_without_a_range_is_a_key_error(self):
        with pytest.raises(KeyError):
            TABLE.warn_if_outside("m", "x", 5.0)


class TestTheToolsTable:
    """``Tool.ranges``: the table that the commands' range checks name."""

    def test_the_tool_reads_its_table(self):
        assert TOOL.typical_range("toy_ratio", "denominator") is RANGES[0]
        assert TOOL.range_table == RangeTable(RANGES)
        with pytest.raises(KeyError):
            TOOL.typical_range("toy_ratio", "numerator")

    def test_a_command_checking_a_range_the_table_lacks_is_refused(self):
        """``calc scale`` checks ``scale.factor``, which this table does not have."""
        tool = dataclasses.replace(TOOL, ranges=RANGES[:1])

        with pytest.raises(ValueError):
            tool.commands()
