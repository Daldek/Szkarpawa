"""Contract tests of the ``toy-result/1`` envelope and the ``toy-error/1`` documents.

Every envelope validates against Nogat's ``result-1`` and every error document against
``error-1`` (the copies that Szkarpawa ships). The fields come in a fixed order:
``computation_version`` right after ``result``, then ``formula_versions`` when a formula
with a spec ran, ``items`` for a batch, ``attribution`` and ``terms_notice`` when a
provider's data was used, ``provenance`` when a file was read, ``notices`` and
``inputs``, and ``page`` for a collection.

Ported from Hydrolog's ``tests/contract/test_envelope.py``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from szkarpawa import (
    CalculationError,
    ConflictError,
    ForbiddenPathError,
    InvalidParameterError,
    NotFoundError,
    error_document,
)
from szkarpawa.schemas import validator
from tests import toy
from tests.toy import TOOL

ROOT = Path(__file__).resolve().parents[2]
RECORD = ROOT / "tests" / "toy" / "data" / "record.json"


def _envelope(name: str, /, **options: Any) -> dict[str, Any]:
    return TOOL.run_command(name, options).to_dict()


def _violations(name: str, document: dict[str, Any]) -> list[str]:
    return [error.message for error in validator(name).iter_errors(document)]


class TestFields:
    """The keys, their order and their types in every envelope."""

    def test_keys_and_types(self):
        envelope = _envelope("calc divide", numerator=3, denominator=1.5)
        assert list(envelope) == [
            "schema",
            "tool",
            "version",
            "command",
            "check",
            "status",
            "result",
            "computation_version",
            "formula_versions",
            "notices",
            "inputs",
        ]
        assert envelope["schema"] == "toy-result/1"
        assert envelope["tool"] == "toy"
        assert envelope["version"] == toy.__version__
        assert envelope["command"] == "calc divide"
        assert envelope["check"] is False
        assert envelope["status"] == "ok"
        assert isinstance(envelope["result"], dict)
        assert envelope["computation_version"] == 2
        assert envelope["formula_versions"] == {"toy_ratio": 3}
        assert isinstance(envelope["notices"], list)
        assert isinstance(envelope["inputs"], dict)
        assert _violations("result-1", envelope) == []

    def test_a_command_without_a_formula_has_no_formula_versions(self):
        envelope = _envelope("calc add", a=1, b=2)
        assert "formula_versions" not in envelope
        assert envelope["computation_version"] == 1
        assert list(envelope).index("computation_version") == (
            list(envelope).index("result") + 1
        )

    def test_the_result_is_a_document_with_its_schema_first(self):
        envelope = _envelope("calc divide", numerator=3, denominator=1.5)
        assert list(envelope["result"])[0] == "schema"
        assert envelope["result"]["schema"] == "toy-calc-divide/1"

    def test_files_are_never_a_key_of_the_envelope(self, tmp_path):
        envelope = _envelope("files write", text="x", output=str(tmp_path / "a.txt"))
        assert "files" not in envelope
        assert "files" in envelope["result"]

    def test_inputs_hold_the_normalized_options_with_defaults(self):
        envelope = _envelope("calc mean", values=[1, 2, 3])
        assert envelope["inputs"] == {"values": [1.0, 2.0, 3.0], "mode": "arithmetic"}
        pages = _envelope("commands list")
        assert pages["inputs"] == {"limit": 100}

    def test_notices_have_level_code_message_and_details(self):
        envelope = _envelope("calc mean", values=[1, -2])
        assert [notice["code"] for notice in envelope["notices"]] == [
            "values_removed",
            "short_list",
        ]
        for notice in envelope["notices"]:
            assert sorted(notice) == ["code", "details", "level", "message"]
            assert notice["level"] in ("info", "warning")
        assert envelope["notices"][0]["details"] == {"removed": 1, "total": 2}
        assert _violations("result-1", envelope) == []

    @pytest.mark.parametrize(
        ("name", "options"),
        [
            ("net fetch", {"key": "abc"}),
            ("files read", {"input_file": str(RECORD)}),
        ],
        ids=["provider", "input file"],
    )
    def test_a_providers_lines_come_between_the_versions_and_the_notices(
        self, name, options
    ):
        envelope = _envelope(name, **options)
        assert list(envelope)[6:] == [
            "result",
            "computation_version",
            "attribution",
            "terms_notice",
            *(["provenance"] if "input_file" in options else []),
            "notices",
            "inputs",
        ]
        assert envelope["attribution"] == list(TOOL.served_lines.lines)
        assert envelope["terms_notice"] == list(TOOL.served_lines.terms_notice)
        assert _violations("result-1", envelope) == []

    def test_a_run_without_a_providers_data_has_no_attribution(self):
        envelope = _envelope("calc add", a=1, b=2)
        assert not {"attribution", "terms_notice"} & set(envelope)

    def test_a_batch_has_its_items_after_the_versions_and_a_status_of_them(self):
        calls = [
            {"command": "calc add", "options": {"a": 1, "b": 2}},
            {"command": "calc nothing", "options": {}},
        ]
        envelope = _envelope("commands batch", calls=calls)
        assert list(envelope)[6:] == [
            "result",
            "computation_version",
            "items",
            "notices",
            "inputs",
        ]
        assert envelope["status"] == "partial"
        assert [item["status"] for item in envelope["items"]] == ["ok", "failed"]
        assert _violations("result-1", envelope) == []

    def test_the_json_text_is_the_dictionary(self):
        result = TOOL.run_command("calc divide", {"numerator": 3, "denominator": 1.5})
        assert json.loads(result.to_json()) == result.to_dict()


class TestFiles:
    """Written files are listed inside ``result`` (DEV-19.19)."""

    @staticmethod
    def _guide(tmp_path: Path, **options: Any) -> dict[str, Any]:
        return _envelope(
            "commands guide",
            format="llms",
            output=str(tmp_path / "llms.txt"),
            **options,
        )

    def test_a_new_file_is_written(self, tmp_path):
        envelope = self._guide(tmp_path)
        target = tmp_path / "llms.txt"
        content = target.read_bytes()
        assert envelope["result"]["files"] == [
            {
                "path": str(target),
                "size_bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "status": "written",
            }
        ]
        assert "files" not in envelope
        assert _violations("result-1", envelope) == []

    def test_a_forced_overwrite_is_replaced(self, tmp_path):
        target = tmp_path / "llms.txt"
        target.write_text("old", encoding="utf-8")
        envelope = self._guide(tmp_path, force=True)
        record = envelope["result"]["files"][0]
        assert record["status"] == "replaced"
        assert record["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
        assert _violations("result-1", envelope) == []

    def test_a_command_that_writes_nothing_has_no_files_key(self):
        assert "files" not in _envelope("commands guide", format="llms")["result"]

    def test_check_has_a_plan_and_no_files(self, tmp_path):
        envelope = self._guide(tmp_path, check=True)
        assert envelope["check"] is True
        assert envelope["result"]["schema"] == "toy-plan/1"
        assert envelope["result"]["targets"][0]["action"] == "write"
        assert "files" not in envelope["result"]
        assert not (tmp_path / "llms.txt").exists()
        assert _violations("result-1", envelope) == []


class TestPage:
    """``page`` appears for paginated commands only."""

    def test_commands_list_is_paginated(self):
        envelope = _envelope("commands list", limit=3)
        page = envelope["page"]
        assert page["total"] > 3
        assert page["truncated"] is True
        assert isinstance(page["next_cursor"], str)
        assert len(envelope["result"]["commands"]) == 3
        assert list(envelope)[-1] == "page"
        assert _violations("result-1", envelope) == []

    def test_the_whole_catalog_of_commands_schema_is_paginated(self):
        envelope = _envelope("commands schema", limit=2)
        assert len(envelope["result"]["commands"]) == 2
        assert envelope["page"]["truncated"] is True
        assert _violations("result-1", envelope) == []

    def test_the_pages_of_commands_schema_keep_the_budget_and_the_whole_catalog(self):
        """DOC-1.7: a page ends before 20,000 characters whatever its limit."""
        names, sizes, cursor = [], [], None
        while True:
            options = {"limit": 50} if cursor is None else {"cursor": cursor}
            envelope = _envelope("commands schema", **options)
            names += [entry["name"] for entry in envelope["result"]["commands"]]
            sizes.append(len(json.dumps(envelope, ensure_ascii=False)))
            cursor = envelope["page"]["next_cursor"]
            if cursor is None:
                break

        assert names == [command.name for command in TOOL.listed_commands()]
        assert len(sizes) > 1
        assert max(sizes) <= 20_000

    def test_a_page_holds_one_command_however_long(self, monkeypatch):
        monkeypatch.setattr("szkarpawa.catalog.meta.PAGE_MAX_CHARS", 0)

        envelope = _envelope("commands schema")

        assert len(envelope["result"]["commands"]) == 1
        assert envelope["page"]["truncated"] is True

    def test_other_commands_have_no_page(self):
        assert "page" not in _envelope("calc add", a=1, b=2)


FAILURES = [
    pytest.param(
        lambda: TOOL.run_command("calc mean", {"values": [1], "mode": "median"}),
        InvalidParameterError,
        id="validation",
    ),
    pytest.param(
        lambda: TOOL.run_command("no such command", {}),
        InvalidParameterError,
        id="unknown command",
    ),
    pytest.param(
        lambda: TOOL.run_command(
            "commands guide", {"format": "llms", "output": __file__}
        ),
        ConflictError,
        id="conflict",
    ),
    pytest.param(
        lambda: TOOL.run_command("commands guide", {"output": "x.md"}, allowed_dirs=()),
        ForbiddenPathError,
        id="forbidden",
    ),
    pytest.param(
        lambda: TOOL.run_command("files read", {"input_file": "no/such/file.json"}),
        NotFoundError,
        id="missing file",
    ),
    pytest.param(
        lambda: TOOL.run_command("calc divide", {"numerator": 1, "denominator": 0}),
        CalculationError,
        id="calculation",
    ),
]


class TestErrorDocuments:
    """Every failure of a command is a ``toy-error/1`` document."""

    @pytest.mark.parametrize(("call", "kind"), FAILURES)
    def test_the_error_document_validates_against_error_1(self, call, kind):
        with pytest.raises(kind) as caught:
            call()
        document = error_document(caught.value, "some command", tool="toy")
        assert _violations("error-1", document) == []
        assert document["schema"] == "toy-error/1"
        assert document["code"] == caught.value.code
        assert document["exit_code"] == caught.value.exit_code
        assert document["command"] == "some command"

    def test_the_conflict_names_its_paths(self):
        with pytest.raises(ConflictError) as caught:
            TOOL.run_command("commands guide", {"format": "llms", "output": __file__})
        document = error_document(caught.value, tool="toy")
        assert document["code"] == "conflict"
        assert document["details"] == {
            "reason": "output_exists",
            "paths": [str(Path(__file__).resolve())],
        }
        assert "command" not in document

    def test_an_unexpected_exception_is_an_internal_error_document(self):
        document = error_document(RuntimeError("boom"), "calc add", tool="toy")
        assert document["code"] == "internal_error"
        assert _violations("error-1", document) == []

    def test_validation_details_name_the_option(self):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.run_command("calc mean", {"values": [1], "mode": "median"})
        error = caught.value
        assert error.details["option"] == "mode"
        assert error.details["reason"] == "not_allowed"
