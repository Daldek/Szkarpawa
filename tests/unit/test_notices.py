"""Tests of the registries of notice codes, the notices they build and their capture.

Every notice has a stable code of its tool's registry: the framework's codes
(``FRAMEWORK_NOTICES``) and the tool's own, which a tool adds with ``extended``. An
operation builds its notices with the registry's ``notice``, a warning of the tool
gives the code, message and details of its class, and a warning of another library
gets the code of the category it was captured as, never its own class name.

Ported from the generic parts of Hydrolog's ``tests/unit/test_notices.py`` to the toy
tool. The warning classes and ``render`` are tested in ``test_warnings.py``, the
notices of the formula specs in ``test_formulas.py``.
"""

from __future__ import annotations

import string
import warnings

import numpy as np
import pytest

from szkarpawa import (
    FRAMEWORK_NOTICES,
    Notice,
    NoticeRegistry,
    NoticeSpec,
    UnreferencedFormula,
    capture_warnings,
    warning_spec,
)
from szkarpawa.catalog.envelope import NOTICE_LEVELS
from tests.toy import TOOL
from tests.toy.registry import NOTICES, ShortList

FRAMEWORK_CODES = (
    "outside_applicability",
    "outside_unverified_range",
    "unreferenced_formula",
    "deprecated",
    "assumed_utc",
    "unknown_field",
    "settings_file_ignored",
    "exposed_without_auth",
    "superseded",
    "timeout",
    "job_cancelled",
    "user_warning",
    "runtime_warning",
)
"""The framework's codes, in the order of its registry."""
TOY_CODES = ("values_removed", "short_list", "model_note")
"""The toy's own codes."""


def _fields(template: str) -> set[str]:
    """The names of the fields of a ``str.format`` template."""
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


class TestRegistry:
    def test_the_codes_of_the_framework(self):
        assert tuple(FRAMEWORK_NOTICES) == FRAMEWORK_CODES

    def test_a_tool_extends_the_codes_of_the_framework_with_its_own(self):
        assert TOOL.notices is NOTICES
        assert tuple(NOTICES) == (*FRAMEWORK_CODES, *TOY_CODES)
        for code in FRAMEWORK_CODES:
            assert NOTICES[code] is FRAMEWORK_NOTICES[code]

    def test_extending_leaves_the_registry_as_it_was(self):
        extended = FRAMEWORK_NOTICES.extended([NoticeSpec("seen", "info", "Seen.")])
        assert tuple(extended) == (*FRAMEWORK_CODES, "seen")
        assert "seen" not in FRAMEWORK_NOTICES
        assert len(FRAMEWORK_NOTICES) == len(FRAMEWORK_CODES)

    def test_a_code_is_declared_once(self):
        with pytest.raises(ValueError):
            NOTICES.extended([NoticeSpec("values_removed", "info", "Again.")])
        with pytest.raises(ValueError):
            FRAMEWORK_NOTICES.extended([NoticeSpec("deprecated", "info", "Again.")])
        with pytest.raises(ValueError):
            NoticeRegistry(
                [NoticeSpec("a", "info", "A."), NoticeSpec("a", "info", "B.")]
            )

    def test_it_is_read_only(self):
        with pytest.raises(TypeError):
            NOTICES["new_code"] = NOTICES["values_removed"]  # type: ignore[index]

    @pytest.mark.parametrize("code", list(NOTICES))
    def test_a_spec_is_a_valid_notice_and_names_only_its_details(self, code):
        spec = NOTICES[code]
        assert spec.code == code
        assert spec.level in NOTICE_LEVELS
        Notice(spec.level, spec.code, spec.template)  # snake_case, a message
        assert _fields(spec.template) <= set(spec.details)
        assert len(set(spec.details)) == len(spec.details)
        if spec.own_text:
            assert spec.details == ()
            assert _fields(spec.template) == set()

    def test_the_codes_that_carry_the_text_of_their_emitter(self):
        own = {code for code, spec in NOTICES.items() if spec.own_text}
        assert own == {"user_warning", "runtime_warning", "model_note"}
        framework = {code for code, spec in FRAMEWORK_NOTICES.items() if spec.own_text}
        assert framework == {"user_warning", "runtime_warning"}

    def test_the_spec_of_a_warning_is_that_of_its_class(self):
        spec = warning_spec(ShortList)
        assert (spec.code, spec.level, spec.template, spec.details) == (
            "short_list",
            ShortList.level,
            ShortList.template,
            ShortList.keys,
        )
        assert spec.warning is ShortList
        assert NOTICES["short_list"] == spec

    def test_the_registry_words_a_notice_of_a_warning_as_its_class(self):
        details = {"count": 2, "minimum": 3}
        assert NOTICES["short_list"].message(details) == str(ShortList(**details))


class TestNotice:
    def test_the_message_is_the_template_and_the_details_follow_the_registry(self):
        made = NOTICES.notice("values_removed", total=5, removed=2)
        assert (made.level, made.code) == ("warning", "values_removed")
        assert made.details == {"removed": 2, "total": 5}
        assert list(made.details) == ["removed", "total"]
        assert made.message == NOTICES["values_removed"].message(made.details)

    def test_a_notice_of_a_warning_code_is_worded_as_the_warning(self):
        made = NOTICES.notice("short_list", count=2, minimum=3)
        assert (made.level, made.code) == (ShortList.level, "short_list")
        assert made.message == str(ShortList(count=2, minimum=3))

    def test_a_code_without_details_has_none(self):
        made = NOTICES.notice("superseded")
        assert made.details is None
        assert "details" not in made.to_dict()

    def test_a_null_detail_is_kept(self):
        made = NOTICES.deprecated("calc plus", "calc add")
        assert made.details == {
            "name": "calc plus",
            "replacement": "calc add",
            "removed_in": None,
        }
        assert made.to_dict()["details"]["removed_in"] is None

    def test_the_notice_deprecated_names_the_former_and_the_current_name(self):
        made = NOTICES.deprecated("calc plus", "calc add", TOOL.removed_in)
        assert (made.level, made.code) == ("warning", "deprecated")
        assert made.details == {
            "name": "calc plus",
            "replacement": "calc add",
            "removed_in": "2.0.0",
        }
        assert made.message == NOTICES["deprecated"].message(made.details)

    def test_an_unknown_code_is_refused(self):
        with pytest.raises(ValueError):
            NOTICES.notice("short_series")
        with pytest.raises(ValueError):
            FRAMEWORK_NOTICES.notice("values_removed", removed=1, total=2)

    @pytest.mark.parametrize("code", ["user_warning", "runtime_warning", "model_note"])
    def test_a_code_with_the_text_of_its_emitter_is_refused(self, code):
        with pytest.raises(ValueError):
            NOTICES.notice(code)

    @pytest.mark.parametrize(
        "details",
        [{}, {"removed": 2}, {"removed": 2, "total": 14, "first_date": None}],
    )
    def test_the_details_must_be_exactly_the_keys_of_the_code(self, details):
        with pytest.raises(ValueError):
            NOTICES.notice("values_removed", **details)


class TestNoticeObject:
    def test_to_dict_adds_details_only_when_there_are_some(self):
        plain = Notice("info", "superseded", "replaced")
        assert plain.to_dict() == {
            "level": "info",
            "code": "superseded",
            "message": "replaced",
        }
        assert "details" not in Notice("info", "superseded", "replaced", {}).to_dict()

    def test_details_are_json_native(self):
        made = Notice(
            "warning",
            "short_list",
            "Only 2 value(s)",
            {"count": np.int64(2), "values": (np.float64(1.5), np.nan)},
        )
        assert made.to_dict()["details"] == {"count": 2, "values": [1.5, None]}

    def test_details_take_no_part_in_equality(self):
        first = Notice("info", "superseded", "replaced", {"run": 1})
        second = Notice("info", "superseded", "replaced", {"run": 2})
        assert first == second
        assert len({first, second}) == 1


class TestCaptureWarnings:
    def test_a_warning_of_the_tool_gives_its_code_level_message_and_details(self):
        with capture_warnings() as notices:
            warnings.warn(ShortList(count=2, minimum=3), stacklevel=2)
            warnings.warn(ShortList(count=2, minimum=3), stacklevel=2)
            warnings.warn(
                UnreferencedFormula(formula="f", title="F", formula_version=1),
                stacklevel=2,
            )
        assert [(n.level, n.code, n.details) for n in notices] == [
            (ShortList.level, "short_list", {"count": 2, "minimum": 3}),
            (
                UnreferencedFormula.level,
                "unreferenced_formula",
                {"formula": "f", "title": "F", "formula_version": 1},
            ),
        ]
        assert notices[0].message == str(ShortList(count=2, minimum=3))
        assert all(notice.code in NOTICES for notice in notices)

    def test_a_warning_of_another_library_gets_the_code_of_its_category(self):
        class OptimizeWarning(UserWarning):
            """Like the warning of SciPy's curve fitting."""

        class ComplexWarning(RuntimeWarning):
            """Like NumPy's warning about a discarded imaginary part."""

        with capture_warnings((UserWarning, RuntimeWarning)) as notices:
            warnings.warn("covariance not estimated", OptimizeWarning, stacklevel=2)
            warnings.warn("imaginary part discarded", ComplexWarning, stacklevel=2)
        assert [(n.code, n.message, n.details) for n in notices] == [
            ("user_warning", "covariance not estimated", None),
            ("runtime_warning", "imaginary part discarded", None),
        ]

    def test_a_warning_of_the_tool_outside_the_categories_is_issued_again(self):
        with (
            pytest.warns(ShortList) as outer,
            capture_warnings((RuntimeWarning,)) as notices,
        ):
            warnings.warn(ShortList(count=2, minimum=3), stacklevel=2)
        assert notices == []
        assert [w.message.details for w in outer] == [  # type: ignore[union-attr]
            {"count": 2, "minimum": 3}
        ]
