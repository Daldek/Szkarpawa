"""The reference corpus of a tool (Nogat CMP-2.9, C2) on the toy tool."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nogat_core.testing import corpus
from tests.toy import TOOL
from tests.unit._corpus_toys import RAISED

ADD = "calc add"
DIVIDE = "calc divide"


def _record(directory: Path, *commands: str) -> None:
    corpus.record(TOOL, directory, commands=commands or None)


def _edit(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_record_then_check_holds_for_every_computing_command(tmp_path):
    written = corpus.record(TOOL, tmp_path)
    names = {corpus.load(path).command for path in written}
    assert "calc divide" in names and "files write" in names
    assert not names & set(corpus.DEFAULT_EXCLUDED)
    assert "net fetch" not in names  # the network is left out by default
    report = corpus.check(TOOL, tmp_path)
    assert report.ok, report.text()
    assert report.cases >= len(names)


def test_record_stores_version_canonical_and_digest(tmp_path):
    _record(tmp_path, DIVIDE)
    stored = corpus.load(corpus.corpus_path(tmp_path, DIVIDE))
    assert stored.computation_version == 2
    case = stored.cases[0]
    assert case.name == "example-1"
    assert case.options == {"numerator": 3, "denominator": 1.5}
    assert case.canonical["result"] == {"schema": "toy-calc-divide/1", "ratio": 2.0}
    assert case.sha256 == corpus.digest(case.canonical)


def test_canonical_leaves_out_texts_lines_inputs_and_version():
    envelope = TOOL.run_command(
        "files read", {"input_file": "tests/toy/data/record.json"}
    )
    form = corpus.canonical(envelope.to_dict())
    assert set(form) == {"status", "result", "notices"}
    noticed = corpus.canonical(
        TOOL.run_command("calc mean", {"values": [1, -2]}).to_dict()
    )
    assert all("message" not in notice for notice in noticed["notices"])
    assert [notice["code"] for notice in noticed["notices"]] == [
        "values_removed",
        "short_list",
    ]


def test_canonical_of_an_error_keeps_code_and_details():
    from nogat_core import error_document

    with pytest.raises(Exception) as caught:
        TOOL.run_command(DIVIDE, {"numerator": 3, "denominator": 0})
    form = corpus.canonical(error_document(caught.value, DIVIDE, tool="toy"))
    assert form == {
        "error": {"code": "calculation_error", "details": caught.value.details}
    }


def test_canonical_reduces_the_envelopes_inside_a_batch():
    calls = [{"command": ADD, "options": {"a": 1, "b": 2}}]
    form = corpus.canonical(
        TOOL.run_command("commands batch", {"calls": calls}).to_dict()
    )
    inner = form["result"]["results"][0]
    assert set(inner) == {"status", "result", "notices"}


def test_written_files_are_relative_to_the_case(tmp_path):
    options = {"text": "hello", "output": "out.txt"}
    form = corpus.run_case(TOOL, "files write", options)
    assert form["result"]["files"][0]["path"] == f"{corpus.CASE_DIRECTORY}/out.txt"
    assert not (Path.cwd() / "out.txt").exists()


def test_a_case_reads_the_files_beside_its_corpus(tmp_path):
    files = corpus.corpus_path(tmp_path, "files read").with_suffix("")
    files.mkdir(parents=True)
    (files / "doc.json").write_text('{"b": 1, "a": 2}', encoding="utf-8")
    form = corpus.run_case(TOOL, "files read", {"input_file": "doc.json"}, files=files)
    assert form["result"]["keys"] == ["a", "b"]


def test_changed_result_under_the_same_version_fails_naming_the_command(
    tmp_path, monkeypatch
):
    _record(tmp_path, ADD)
    from tests.toy import operations

    original = operations.calc_add
    monkeypatch.setattr(
        operations,
        "calc_add",
        lambda *, a, b: operations.AddResult(sum=original(a=a, b=b).sum + 1),
    )
    report = corpus.check(TOOL, tmp_path, commands=[ADD])
    assert [finding.kind for finding in report.findings] == ["changed"]
    assert report.findings[0].command == ADD
    with pytest.raises(AssertionError, match="calc add"):
        corpus.assert_corpus(TOOL, tmp_path, commands=[ADD])


def test_floats_within_the_bound_report_the_largest_difference(tmp_path):
    _record(tmp_path, DIVIDE)
    path = corpus.corpus_path(tmp_path, DIVIDE)

    def shift(data):
        case = data["cases"][0]
        case["canonical"]["result"]["ratio"] = 2.0 * (1 + 3e-13)
        case["sha256"] = corpus.digest(case["canonical"])

    _edit(path, shift)
    report = corpus.check(TOOL, tmp_path, commands=[DIVIDE])
    [finding] = report.findings
    assert finding.kind == "within_bound"
    assert finding.largest_relative == pytest.approx(3e-13, rel=1e-3)
    assert "3e-13" in finding.message


def test_floats_beyond_the_bound_are_a_change(tmp_path):
    _record(tmp_path, DIVIDE)
    path = corpus.corpus_path(tmp_path, DIVIDE)

    def shift(data):
        case = data["cases"][0]
        case["canonical"]["result"]["ratio"] = 2.0 * (1 + 1e-9)
        case["sha256"] = corpus.digest(case["canonical"])

    _edit(path, shift)
    [finding] = corpus.check(TOOL, tmp_path, commands=[DIVIDE]).findings
    assert finding.kind == "changed"
    assert finding.largest_relative == pytest.approx(1e-9, rel=1e-3)


def test_a_raised_version_asks_to_record_again(tmp_path):
    _record(tmp_path, ADD)
    [finding] = corpus.check(RAISED, tmp_path, commands=[ADD]).findings
    assert finding.kind == "version_changed"
    corpus.record(RAISED, tmp_path, commands=[ADD])
    assert corpus.load(corpus.corpus_path(tmp_path, ADD)).computation_version == 2
    assert corpus.check(RAISED, tmp_path, commands=[ADD]).ok


def test_record_again_keeps_the_cases_of_the_file(tmp_path):
    _record(tmp_path, ADD)
    path = corpus.corpus_path(tmp_path, ADD)

    def add_case(data):
        data["cases"].append(
            {
                "name": "negative",
                "options": {"a": -1, "b": 1},
                "canonical": {},
                "sha256": "",
            }
        )

    _edit(path, add_case)
    corpus.record(TOOL, tmp_path, commands=[ADD])
    names = [case.name for case in corpus.load(path).cases]
    assert names == ["example-1", "negative"]
    assert corpus.check(TOOL, tmp_path, commands=[ADD]).ok


def test_missing_unknown_and_corrupt_corpora_are_findings(tmp_path):
    corpus.record(TOOL, tmp_path)
    corpus.corpus_path(tmp_path, ADD).unlink()
    stray = tmp_path / "gone" / "away.json"
    stray.parent.mkdir()
    stray.write_text(
        json.dumps({"command": "gone away", "computation_version": 1, "cases": []}),
        encoding="utf-8",
    )
    _edit(
        corpus.corpus_path(tmp_path, DIVIDE),
        lambda data: data["cases"][0].update(sha256="0" * 64),
    )
    kinds = {
        (finding.kind, finding.command)
        for finding in corpus.check(TOOL, tmp_path).findings
    }
    assert kinds == {
        ("missing", ADD),
        ("unknown", "gone away"),
        ("corrupt", DIVIDE),
    }


def test_errors_are_recorded_by_code_and_details(tmp_path):
    _record(tmp_path, DIVIDE)
    path = corpus.corpus_path(tmp_path, DIVIDE)

    def zero(data):
        data["cases"].append(
            {
                "name": "zero",
                "options": {"numerator": 3, "denominator": 0},
                "canonical": {},
                "sha256": "",
            }
        )

    _edit(path, zero)
    corpus.record(TOOL, tmp_path, commands=[DIVIDE])
    case = corpus.load(path).cases[1]
    assert case.canonical["error"]["code"] == "calculation_error"
    assert corpus.check(TOOL, tmp_path, commands=[DIVIDE]).ok


def test_compare_names_the_path_of_each_difference():
    found = corpus.compare(
        {"result": {"a": [1, 2], "b": "x"}}, {"result": {"a": [1, 3], "c": "x"}}
    )
    assert [item.path for item in found.differences] == [
        "result.a[1]",
        "result.b",
        "result.c",
    ]
    assert not found.within_bound


def test_command_line_records_and_checks(tmp_path, capsys):
    directory = str(tmp_path)
    assert (
        corpus.main(
            [
                "record",
                "--tool",
                "tests.toy:TOOL",
                "--directory",
                directory,
                "--command",
                ADD,
            ]
        )
        == 0
    )
    assert (
        corpus.main(
            [
                "check",
                "--tool",
                "tests.toy:TOOL",
                "--directory",
                directory,
                "--command",
                ADD,
            ]
        )
        == 0
    )
    _edit(
        corpus.corpus_path(tmp_path, ADD),
        lambda data: data.update(computation_version=5),
    )
    assert (
        corpus.main(
            [
                "check",
                "--tool",
                "tests.toy:TOOL",
                "--directory",
                directory,
                "--command",
                ADD,
            ]
        )
        == 1
    )
    assert "calc add" in capsys.readouterr().out
