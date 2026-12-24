"""The error module is generated from the copy of Nogat's error registry (ERR-3)."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from szkarpawa import _errors
from szkarpawa.exceptions import (
    ERROR_CODES,
    CalculationError,
    ConflictError,
    ForbiddenPathError,
    InputDataError,
    InvalidParameterError,
    MissingDependencyError,
    NotFoundError,
    OutputError,
    SzkarpawaError,
    error_document,
)
from szkarpawa.schemas import error_registry, load, validator

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "generate_errors.py"


def _generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_errors", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_error_module_equals_the_generator_output():
    generator = _generator()
    registry = json.loads(generator.REGISTRY.read_text(encoding="utf-8"))

    generated = generator.render(registry)

    assert generator.MODULE.read_text(encoding="utf-8") == generated


def test_the_generator_gives_ruff_utf8_whatever_the_locale():
    """The module has non-ASCII text (§); ruff gets it as UTF-8 under any locale.

    Windows' locale encoding (cp1252) gave ruff bytes that are not UTF-8 and it failed.
    Python's UTF-8 mode off, with the ASCII locale ``C`` outside Windows, gives a locale
    encoding other than UTF-8 on every platform.
    """
    environ = {
        **os.environ,
        "LC_ALL": "C",
        "PYTHONCOERCECLOCALE": "0",
        "PYTHONUTF8": "0",
    }

    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env=environ,
        check=False,
    )

    assert done.returncode == 0, done.stdout + done.stderr


def test_error_module_carries_every_code_and_outcome_of_the_registry():
    registry = error_registry()

    assert [
        (c.code, c.exit_code, c.http_status, c.title, c.title_pl, c.meaning)
        for c in _errors.CODES
    ] == [
        (
            e["code"],
            e["exit_code"],
            e["http_status"],
            e["title_en"],
            e["title_pl"],
            e["meaning"],
        )
        for e in registry["errors"]
    ]
    assert {
        o["status"]: o["exit_code"] for o in registry["outcomes"]
    } == _errors.OUTCOMES
    assert registry["standard_version"] == _errors.STANDARD_VERSION


def test_the_codes_of_a_call_are_the_registry_codes_with_an_exit_code():
    assert list(ERROR_CODES) == [
        c.code for c in _errors.CODES if c.exit_code is not None
    ]
    for code, spec in ERROR_CODES.items():
        entry = _errors.BY_CODE[code]

        assert spec.exit_code == entry.exit_code
        assert spec.title_en == entry.title
        assert spec.title == entry.title_pl


def test_the_error_schema_lists_the_registry_codes():
    schema = load("error-1")

    assert schema["$defs"]["code"]["enum"] == [
        e["code"] for e in error_registry()["errors"]
    ]


@pytest.mark.parametrize(
    "exc",
    [
        InvalidParameterError(
            "bad", details={"option": "denominator", "reason": "out_of_range"}
        ),
        InvalidParameterError("bad", hint="Use 0 or more."),
        NotFoundError("missing", details={"path": "x.json"}),
        ConflictError("exists", details={"reason": "output_exists", "paths": ["a"]}),
        MissingDependencyError("extra", hint="uv add 'szkarpawa[server]'"),
        InputDataError("malformed"),
        OutputError("not writable", details={"reason": "output_unwritable"}),
        ForbiddenPathError("outside"),
        CalculationError("no convergence"),
        RuntimeError("bug"),
        FileNotFoundError(2, "No such file", "x"),
    ],
)
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_error_documents_validate_against_the_error_schema(exc, lang):
    document = error_document(exc, command="calc divide", lang=lang, tool="toy")

    validator("error-1").validate(document)
    assert document["exit_code"] == _errors.BY_CODE[document["code"]].exit_code


@pytest.mark.parametrize("code", list(ERROR_CODES))
def test_every_code_of_a_call_gives_a_valid_error_document(code):
    document = error_document(SzkarpawaError("failed", code=code), tool="toy")

    validator("error-1").validate(document)
    assert (document["code"], document["exit_code"]) == (
        code,
        _errors.BY_CODE[code].exit_code,
    )
