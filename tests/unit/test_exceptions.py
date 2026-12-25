"""Tests for the error registry, the exception classes and the error document."""

import json
import pickle
from pathlib import PurePosixPath

import numpy as np
import pytest

from szkarpawa.exceptions import (
    COMMAND_ERRORS,
    ERROR_CODES,
    CalculationError,
    ConflictError,
    ErrorSpec,
    ForbiddenPathError,
    InputDataError,
    InvalidParameterError,
    MissingDependencyError,
    NotFoundError,
    OutputError,
    SzkarpawaError,
    error_document,
    error_schema,
)

SPEC_TABLE = {
    "internal_error": 1,
    "validation_error": 2,
    "not_found": 3,
    "conflict": 4,
    "source_unavailable": 5,
    "missing_dependency": 6,
    "data_error": 7,
    "store_unavailable": 8,
    "io_error": 9,
    "forbidden": 12,
    "calculation_error": 13,
    "no_data": 14,
    "unsupported": 15,
    "cancelled": 130,
    "terminated": 143,
}
"""Code -> exit code of every code a CLI or MCP call can end with (ERR §2)."""

ERROR_CLASSES = (
    InvalidParameterError,
    ConflictError,
    CalculationError,
    InputDataError,
    MissingDependencyError,
    ForbiddenPathError,
    NotFoundError,
    OutputError,
)


class TestErrorCodes:
    """Tests for the closed registry ``ERROR_CODES``."""

    def test_registry_has_exactly_the_codes_and_exit_codes_of_the_spec(self):
        """The registry matches the table of the standard (code -> exit code)."""
        assert {
            code: spec.exit_code for code, spec in ERROR_CODES.items()
        } == SPEC_TABLE

    def test_every_entry_is_keyed_by_its_own_code(self):
        """Keys and ``ErrorSpec.code`` agree."""
        for code, spec in ERROR_CODES.items():
            assert isinstance(spec, ErrorSpec)
            assert spec.code == code

    def test_exit_codes_are_distinct(self):
        """Each error code has its own exit code."""
        exit_codes = [spec.exit_code for spec in ERROR_CODES.values()]
        assert len(set(exit_codes)) == len(exit_codes)

    def test_titles_exist_in_both_languages_and_differ(self):
        """Polish and English titles are non-empty and not copies of each other."""
        for spec in ERROR_CODES.values():
            assert spec.title.strip()
            assert spec.title_en.strip()
            assert spec.title != spec.title_en

    def test_registry_is_read_only(self):
        """The registry cannot be modified at runtime."""
        with pytest.raises(TypeError):
            ERROR_CODES["new"] = ErrorSpec(  # type: ignore[index]
                "internal_error", "a", "b", 1
            )

    def test_error_spec_is_frozen(self):
        """``ErrorSpec`` entries are immutable."""
        with pytest.raises(AttributeError):
            ERROR_CODES["not_found"].exit_code = 99  # type: ignore[misc]

    def test_a_command_declares_every_code_but_those_of_any_run(self):
        """``internal_error`` (any command), ``cancelled`` and ``terminated`` (ends of
        a run) are not a command's to declare; the rest are, in registry order."""
        assert (
            tuple(
                code
                for code in ERROR_CODES
                if code not in ("internal_error", "cancelled", "terminated")
            )
            == COMMAND_ERRORS
        )


class TestExceptionClasses:
    """Tests for default codes and constructor behaviour."""

    @pytest.mark.parametrize(
        ("cls", "code"),
        [
            (SzkarpawaError, "internal_error"),
            (InvalidParameterError, "validation_error"),
            (ConflictError, "conflict"),
            (CalculationError, "calculation_error"),
            (InputDataError, "data_error"),
            (MissingDependencyError, "missing_dependency"),
            (ForbiddenPathError, "forbidden"),
            (NotFoundError, "not_found"),
            (OutputError, "io_error"),
        ],
    )
    def test_default_code_of_each_class(self, cls, code):
        """Each class carries the code of the spec table."""
        exc = cls("message")
        assert exc.code == code == cls.default_code
        assert exc.exit_code == SPEC_TABLE[code]

    def test_all_classes_derive_from_the_base_error(self):
        """Every error class can be caught as ``SzkarpawaError``."""
        for cls in ERROR_CLASSES:
            assert issubclass(cls, SzkarpawaError)

    def test_positional_message_call(self):
        """``raise InvalidParameterError("...")`` keeps its meaning and ``str``."""
        exc = InvalidParameterError("denominator must be >= 0, got -1")
        assert str(exc) == "denominator must be >= 0, got -1"
        assert exc.details == {}
        assert exc.hint is None
        assert exc.code == "validation_error"

    def test_exceptions_are_catchable_with_pytest_raises_match(self):
        """The message is what ``pytest.raises(match=...)`` sees."""
        with pytest.raises(CalculationError, match="did not converge"):
            raise CalculationError("fit did not converge")

    def test_message_may_be_omitted(self):
        """A bare ``SzkarpawaError()`` is valid."""
        assert str(SzkarpawaError()) == ""

    def test_code_override_and_exit_code(self):
        """``code=`` replaces the class default; ``exit_code`` follows the registry."""
        exc = CalculationError("disk", code="io_error")
        assert exc.code == "io_error"
        assert exc.exit_code == 9

    @pytest.mark.parametrize("code", ["nope", "unauthorized", "rate_limited"])
    def test_a_code_outside_the_codes_of_a_call_is_rejected(self, code):
        """An unknown code, or a code of the REST server alone, is a programming
        error."""
        with pytest.raises(ValueError):
            SzkarpawaError("x", code=code)  # type: ignore[arg-type]

    def test_details_are_copied(self):
        """Mutating the caller's mapping afterwards does not change the exception."""
        source = {"option": "mode", "allowed": ["a"]}
        exc = InvalidParameterError("x", details=source)
        source["allowed"].append("b")
        source["option"] = "other"
        assert exc.details == {"option": "mode", "allowed": ["a"]}

    def test_hint_and_details_survive_pickling(self):
        """Errors cross process boundaries intact (multiprocessing, MCP workers)."""
        exc = NotFoundError("gone", details={"path": "/x"}, hint="Look elsewhere.")
        clone = pickle.loads(pickle.dumps(exc))
        assert type(clone) is NotFoundError
        assert (str(clone), clone.code, clone.details, clone.hint) == (
            "gone",
            "not_found",
            {"path": "/x"},
            "Look elsewhere.",
        )


class TestValueErrorCompatibility:
    """``InvalidParameterError`` is a ``ValueError`` (and only it is)."""

    def test_invalid_parameter_error_is_a_value_error(self):
        """Code written for a plain ``ValueError`` keeps working."""
        with pytest.raises(ValueError, match="denominator must be"):
            raise InvalidParameterError("denominator must be >= 0, got -1")

    def test_other_errors_are_not_value_errors(self):
        """``except ValueError`` must not swallow calculation or file-system errors."""
        for cls in ERROR_CLASSES:
            if cls is not InvalidParameterError:
                assert not issubclass(cls, ValueError), cls.__name__
        assert not issubclass(SzkarpawaError, ValueError)

    def test_a_value_error_of_the_framework_is_not_reported_as_a_bug(self):
        """The document checks ``SzkarpawaError`` before the foreign-exception
        branch, so the ``ValueError`` base does not turn it into ``internal_error``."""
        exc = InvalidParameterError(
            "bad", details={"option": "mode"}, hint="Use arithmetic."
        )
        doc = error_document(exc, command="calc mean", tool="toy")
        assert doc["code"] == "validation_error"
        assert doc["exit_code"] == 2
        assert doc["details"] == {"option": "mode"}
        assert doc["hint"] == "Use arithmetic."

    def test_pickling_keeps_class_and_value_error_nature(self):
        exc = InvalidParameterError("bad", details={"option": "mode"}, hint="h")
        clone = pickle.loads(pickle.dumps(exc))
        assert type(clone) is InvalidParameterError
        assert isinstance(clone, ValueError)
        assert (str(clone), clone.code, clone.details, clone.hint) == (
            "bad",
            "validation_error",
            {"option": "mode"},
            "h",
        )


class TestErrorDocument:
    """Tests for ``error_document`` (``<tool>-error/1``)."""

    def test_the_schema_carries_the_name_of_the_tool(self):
        assert error_schema("toy") == "toy-error/1"
        assert error_document(NotFoundError("x"), tool="other")["schema"] == (
            "other-error/1"
        )

    def test_the_document_has_all_keys(self):
        """The document carries the keys of the spec, filled from the exception."""
        exc = InvalidParameterError(
            "Option 'denominator': must be >= 0, got -1",
            details={
                "option": "denominator",
                "reason": "out_of_range",
                "minimum": 0,
                "value": -1,
            },
            hint="Use 0 or more.",
        )
        doc = error_document(exc, command="calc divide", lang="en", tool="toy")
        assert list(doc) == [
            "schema",
            "code",
            "title",
            "message",
            "hint",
            "details",
            "exit_code",
            "command",
        ]
        assert doc == {
            "schema": "toy-error/1",
            "code": "validation_error",
            "title": ERROR_CODES["validation_error"].title_en,
            "message": "Option 'denominator': must be >= 0, got -1",
            "hint": "Use 0 or more.",
            "details": {
                "option": "denominator",
                "reason": "out_of_range",
                "minimum": 0,
                "value": -1,
            },
            "exit_code": 2,
            "command": "calc divide",
        }

    def test_title_follows_language(self):
        """``lang`` selects the Polish or the English registry title."""
        exc = NotFoundError("no such command")
        spec = ERROR_CODES["not_found"]
        assert error_document(exc, tool="toy")["title"] == spec.title_en
        assert error_document(exc, lang="en", tool="toy")["title"] == spec.title_en
        assert error_document(exc, lang="pl", tool="toy")["title"] == spec.title

    def test_command_and_hint_are_left_out_when_there_are_none(self):
        """A missing command and a missing hint are left out of the document."""
        doc = error_document(CalculationError("no convergence"), tool="toy")
        assert "command" not in doc
        assert "hint" not in doc
        assert doc["details"] == {}
        assert doc["exit_code"] == 13

    @pytest.mark.parametrize(
        "exc", [ValueError("boom"), TypeError("bad"), KeyError("k")]
    )
    def test_foreign_exception_is_an_internal_error(self, exc):
        """Exceptions of no tool are bugs: ``internal_error`` with the class name."""
        doc = error_document(exc, command="calc divide", tool="toy")
        assert doc["code"] == "internal_error"
        assert doc["exit_code"] == 1
        assert doc["details"] == {"exception": type(exc).__name__}
        assert doc["hint"]
        assert doc["command"] == "calc divide"

    def test_os_error_is_reported_as_io_error_with_path(self):
        """A leaked file-system error is ``io_error``, not a bug report."""
        exc = PermissionError(13, "Permission denied", "/data/out.json")
        doc = error_document(exc, tool="toy")
        assert doc["code"] == "io_error"
        assert doc["exit_code"] == 9
        assert "/data/out.json" in doc["message"]
        assert doc["details"] == {"errno": "EACCES", "path": "/data/out.json"}
        assert doc["hint"]

    def test_os_error_without_errno_or_path(self):
        """A bare ``OSError`` keeps its own text and gets no invented details."""
        doc = error_document(OSError("disk on fire"), tool="toy")
        assert doc["code"] == "io_error"
        assert doc["message"] == "disk on fire"
        assert doc["details"] == {}

    def test_details_are_made_json_compatible(self):
        """NumPy scalars and paths in ``details`` serialize without loss of meaning."""
        exc = InvalidParameterError(
            "x",
            details={
                "value": np.float64(2.5),
                "count": np.int64(3),
                "path": PurePosixPath("/a/b"),
                "bad": float("nan"),
                "allowed": ("a", "b"),
            },
        )
        doc = error_document(exc, tool="toy")
        assert doc["details"] == {
            "value": 2.5,
            "count": 3,
            "path": "/a/b",
            "bad": None,
            "allowed": ["a", "b"],
        }
        json.dumps(doc, allow_nan=False)

    def test_unserializable_details_fall_back_to_text(self):
        """Reporting an error never fails because of an odd ``details`` value."""
        exc = SzkarpawaError("x", details={"obj": object, "n": 1})
        doc = error_document(exc, tool="toy")
        assert doc["details"]["n"] == 1
        assert isinstance(doc["details"]["obj"], str)
        json.dumps(doc)

    def test_unknown_language_is_rejected(self):
        """Only ``pl`` and ``en`` exist."""
        with pytest.raises(ValueError):
            error_document(NotFoundError("x"), lang="de", tool="toy")  # type: ignore[arg-type]
