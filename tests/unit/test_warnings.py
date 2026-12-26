"""Tests of the warnings with a code: the framework's and a tool's own.

A warning (``szkarpawa._warnings``) is made from its details and gives the code,
message and details of its class; the registry of notices words a notice of its code
as the class does, so a caught warning and a notice built from the same details say
the same.
"""

from __future__ import annotations

import copy
import pickle
import string
import warnings

import pytest

from szkarpawa._warnings import (
    FRAMEWORK_WARNINGS,
    AssumedUtc,
    Deprecated,
    OutsideApplicability,
    OutsideUnverifiedRange,
    SettingsFileIgnored,
    SzkarpawaWarning,
    UnknownField,
    UnreferencedFormula,
    render,
    typical_range_fields,
    warn_outside_applicability,
    warning_code,
)
from szkarpawa.catalog.envelope import capture_warnings
from szkarpawa.catalog.notices import FRAMEWORK_NOTICES
from tests.toy import TOOL
from tests.toy.registry import ShortList

RANGE = {"constraint": None, "condition": None, "source": None}
"""The details of ``outside_applicability`` that only a violated condition fills."""

SAMPLES: dict[type[SzkarpawaWarning], dict[str, object]] = {
    OutsideApplicability: {
        "method": "toy_ratio",
        "parameter": "denominator",
        "field": "denominator",
        "value": 0.2,
        "minimum": 0.5,
        "maximum": 100.0,
        **RANGE,
    },
    OutsideUnverifiedRange: {
        "method": "scale",
        "parameter": "factor",
        "field": "factor",
        "value": 12.0,
        "minimum": 0.0,
        "maximum": 10.0,
        **RANGE,
    },
    UnreferencedFormula: {
        "formula": "toy_ratio",
        "title": "Ratio of two numbers (toy)",
        "formula_version": 3,
    },
    Deprecated: {"name": "calc plus", "replacement": "calc add", "removed_in": "2.0.0"},
    AssumedUtc: {"column": "time", "count": 24},
    UnknownField: {"fields": ["perido", "stpe"]},
    SettingsFileIgnored: {"problem": "it is not UTF-8"},
    ShortList: {"count": 2, "minimum": 3},
}
"""Details of each warning class of the framework, and of one of the toy tool."""
KINDS = tuple(SAMPLES)
CLONES = [copy.copy, copy.deepcopy, lambda w: pickle.loads(pickle.dumps(w))]


def _fields(template: str) -> set[str]:
    """The names of the fields of a ``str.format`` template."""
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def _subclasses(kind: type) -> set[type]:
    found: set[type] = set()
    pending: list[type] = [kind]
    subclass: type
    while pending:
        for subclass in pending.pop().__subclasses__():
            found.add(subclass)
            pending.append(subclass)
    return found


class TestRender:
    def test_a_list_or_a_tuple_is_written_as_its_items(self):
        listed = render("Gauges: {stations}.", {"stations": ["A", "B"]})
        assert listed == "Gauges: A, B."
        assert render("Years {years}", {"years": (1991, 2021)}) == "Years 1991, 2021"

    def test_more_than_ten_items_are_cut_and_counted(self):
        ten = render("{x}", {"x": list(range(1, 11))})
        twelve = render("{x}", {"x": list(range(1, 13))})
        assert ten == "1, 2, 3, 4, 5, 6, 7, 8, 9, 10"
        assert twelve == "1, 2, 3, 4, 5, 6, 7, 8, 9, 10, and 2 more"
        polish = render("{years}", {"years": list(range(1, 13))}, "pl")
        assert polish == "1, 2, 3, 4, 5, 6, 7, 8, 9, 10 i jeszcze 2"

    def test_format_specs_and_conversions_apply_to_the_values(self):
        details = {"tc_min": 90.0, "size": 123456, "mode": "geometric"}
        assert render("{tc_min:g} min", details) == "90 min"
        assert render("{size:,} characters", details) == "123,456 characters"
        assert render("{mode!r}", details) == "'geometric'"

    def test_a_field_without_a_value_is_an_error(self):
        with pytest.raises(KeyError):
            render("{missing} of {total}", {"missing": 1})


class TestWarningCode:
    @pytest.mark.parametrize(
        ("category", "code"),
        [
            (UserWarning, "user_warning"),
            (RuntimeWarning, "runtime_warning"),
            (OutsideApplicability, "outside_applicability"),
            (ShortList, "short_list"),
        ],
    )
    def test_the_code_is_the_class_name_in_snake_case(self, category, code):
        assert warning_code(category) == code

    def test_a_class_gives_its_own_code(self):
        assert [kind.code() for kind in KINDS] == [
            "outside_applicability",
            "outside_unverified_range",
            "unreferenced_formula",
            "deprecated",
            "assumed_utc",
            "unknown_field",
            "settings_file_ignored",
            "short_list",
        ]


class TestFrameworkWarnings:
    def test_the_framework_lists_every_warning_class_of_its_own(self):
        own = {
            kind
            for kind in _subclasses(SzkarpawaWarning)
            if kind.__module__ == SzkarpawaWarning.__module__
        }
        assert own == set(FRAMEWORK_WARNINGS)

    def test_an_unverified_range_is_caught_as_a_typical_range(self):
        warning = OutsideUnverifiedRange(**SAMPLES[OutsideUnverifiedRange])
        with pytest.warns(OutsideApplicability) as caught:
            warnings.warn(warning, stacklevel=2)
        assert caught[0].message is warning
        assert OutsideUnverifiedRange.keys == OutsideApplicability.keys

    def test_a_deprecated_name_is_a_deprecation_warning(self):
        """Python's filters treat it as one: an error under ``-W error``."""
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            with pytest.raises(Deprecated):
                warnings.warn(Deprecated(**SAMPLES[Deprecated]), stacklevel=1)

    def test_a_deprecated_name_without_a_removal_names_no_version(self):
        details = {**SAMPLES[Deprecated], "removed_in": None}

        planned = str(Deprecated(**SAMPLES[Deprecated]))
        unplanned = str(Deprecated(**details))

        assert "2.0.0" in planned
        assert "None" not in unplanned
        assert FRAMEWORK_NOTICES.deprecated("calc plus", "calc add").message == (
            unplanned
        )


class TestWarningClasses:
    """Every class, the framework's and a tool's, behaves the same way."""

    @pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.__name__)
    def test_the_registry_has_the_level_template_and_keys_of_the_class(self, kind):
        spec = TOOL.notices[kind.code()]
        assert (spec.level, spec.template, spec.details) == (
            kind.level,
            kind.template,
            kind.keys,
        )
        assert not spec.own_text
        assert spec.warning is kind

    @pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.__name__)
    def test_the_registry_words_a_notice_as_its_class(self, kind):
        """The message of a notice is its code's registry entry applied to its
        details, the same text a caught warning carries."""
        warning = kind(**SAMPLES[kind])
        assert TOOL.notices[kind.code()].message(SAMPLES[kind]) == str(warning)
        assert TOOL.notice(kind.code(), **SAMPLES[kind]).message == str(warning)

    @pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.__name__)
    def test_a_warning_is_a_user_warning_with_its_details_and_message(self, kind):
        warning = kind(**SAMPLES[kind])
        assert isinstance(warning, UserWarning)
        assert warning.details == SAMPLES[kind]
        assert list(warning.details) == list(kind.keys)
        assert str(warning) == kind.message_of(SAMPLES[kind])
        assert _fields(kind.template) <= set(kind.keys)

    @pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.__name__)
    @pytest.mark.parametrize("clone", CLONES)
    def test_a_warning_pickles_and_copies(self, kind, clone):
        warning = kind(**SAMPLES[kind])
        again = clone(warning)
        assert type(again) is kind
        assert again.details == warning.details
        assert str(again) == str(warning)

    @pytest.mark.parametrize(
        ("args", "details"),
        [
            ((), {"count": 2}),
            ((), {"count": 2, "minimum": 3, "extra": 1}),
            (("only 2 values",), {"count": 2, "minimum": 3}),
            (("only 2 values", "and more"), {}),
        ],
    )
    def test_the_details_must_be_exactly_the_keys_or_a_message_alone(
        self, args, details
    ):
        with pytest.raises(TypeError):
            ShortList(*args, **details)

    @pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.__name__)
    def test_a_warning_issued_again_by_its_text_and_class_is_made_again(self, kind):
        """Code that records warnings and issues them again by their text and class
        (numba's WarningsFixer: ``warn_explicit(str(message), category, ...)``)."""
        first = kind(**SAMPLES[kind])
        with warnings.catch_warnings(record=True) as recorded:
            warnings.simplefilter("always")
            warnings.warn(first, stacklevel=1)
        with capture_warnings((Warning,)) as notices:
            for item in recorded:
                warnings.warn_explicit(
                    str(item.message), item.category, item.filename, item.lineno
                )
        assert [(n.code, n.message, n.details) for n in notices] == [
            (kind.code(), str(first), None)
        ]

    @pytest.mark.parametrize("clone", CLONES)
    def test_a_warning_made_from_its_message_pickles_copies_and_raises(self, clone):
        text = str(ShortList(**SAMPLES[ShortList]))
        again = clone(ShortList(text))
        assert (type(again), str(again), again.details) == (ShortList, text, {})
        with warnings.catch_warnings():
            warnings.simplefilter("error", ShortList)
            with pytest.raises(ShortList):
                warnings.warn(text, ShortList, stacklevel=1)

    def test_the_base_class_has_no_code_to_warn_with(self):
        with pytest.raises(TypeError):
            SzkarpawaWarning()


class TestOutsideApplicability:
    """``warn_outside_applicability`` and the fields its warnings name."""

    def test_a_range_with_one_end_words_that_end(self):
        with pytest.warns(OutsideApplicability) as caught:
            warn_outside_applicability("m", "n", 6, 12, None, stacklevel=1)
            warn_outside_applicability("m", "n", 9.5, None, 8.0, stacklevel=1)

        below, above = (str(w.message) for w in caught)
        assert "12" in below and "None" not in below
        assert "8.0" in above and "None" not in above
        assert below != above
        spec = FRAMEWORK_NOTICES["outside_applicability"]
        assert [spec.message(w.message.details) for w in caught] == [below, above]

    def test_a_value_on_a_bound_gives_no_warning(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            warn_outside_applicability("m", "n", 12, 12, None, stacklevel=1)
            warn_outside_applicability("m", "n", 8.0, None, 8.0, stacklevel=1)
            warn_outside_applicability("m", "n", 5, 1, 5, stacklevel=1)

    def test_an_unverified_range_gives_its_own_class(self):
        with pytest.warns(OutsideUnverifiedRange) as caught:
            warn_outside_applicability(
                "scale", "factor", 12.0, 0.0, 10.0, verified=False, stacklevel=1
            )
        assert caught[0].message.details == SAMPLES[OutsideUnverifiedRange]

    def test_inside_a_block_a_parameter_names_the_input_it_came_from(self):
        with pytest.warns(OutsideApplicability) as caught:
            with typical_range_fields({"n": "record.count"}):
                warn_outside_applicability("m", "n", 0, 1, 5, stacklevel=1)
                warn_outside_applicability("m", "k", 0, 1, 5, stacklevel=1)
            warn_outside_applicability("m", "n", 0, 1, 5, stacklevel=1)

        assert [w.message.details["field"] for w in caught] == [
            "record.count",
            "k",
            "n",
        ]

    def test_blocks_nest_the_inner_one_first(self):
        with (
            pytest.warns(OutsideApplicability) as caught,
            typical_range_fields({"n": "outer_n", "k": "outer_k"}),
        ):
            with typical_range_fields({"n": "inner_n"}):
                warn_outside_applicability("m", "n", 0, 1, 5, stacklevel=1)
                warn_outside_applicability("m", "k", 0, 1, 5, stacklevel=1)
            warn_outside_applicability("m", "n", 0, 1, 5, stacklevel=1)

        assert [w.message.details["field"] for w in caught] == [
            "inner_n",
            "outer_k",
            "outer_n",
        ]
