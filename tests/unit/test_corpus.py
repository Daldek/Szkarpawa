"""The reference corpus of a tool (Nogat CMP-2.9, C2) on the toy tool."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from szkarpawa._serialization import to_jsonable
from szkarpawa.testing import corpus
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


def test_a_replaced_command_keeps_its_corpus_and_the_notice_counts(tmp_path):
    """It still runs, so the corpus guards it; its notice ``deprecated`` is part of
    the canonical form (ECO-108): a command that starts to carry it is a raise."""
    _record(tmp_path, "calc sum")
    (case,) = corpus.load(corpus.corpus_path(tmp_path, "calc sum")).cases
    assert case.canonical["notices"] == [
        {
            "level": "warning",
            "code": "deprecated",
            "details": {
                "name": "calc sum",
                "replacement": "abacus calc add",
                "removed_in": TOOL.removed_in,
            },
        }
    ]
    assert "calc sum" in {
        corpus.load(path).command for path in corpus.record(TOOL, tmp_path / "all")
    }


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
    from szkarpawa import error_document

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


@pytest.mark.parametrize(
    "case", [PurePosixPath("/tmp/case"), PureWindowsPath(r"C:\tmp\case")]
)
def test_a_path_in_the_case_is_the_same_on_every_platform(case):
    """A text has the platform's separator, a ``Path`` of a result always ``/``
    (``to_jsonable``); both are ``$CASE/...`` in the corpus."""
    written = case / "out" / "a.txt"
    form = {
        "files": [{"path": str(written)}],
        "report": to_jsonable(written),
        "message": f"No {case / 'b.csv'}",
        "pattern": r"\d+",
    }

    assert corpus._replaced(form, case) == {
        "files": [{"path": "$CASE/out/a.txt"}],
        "report": "$CASE/out/a.txt",
        "message": "No $CASE/b.csv",
        "pattern": r"\d+",
    }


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


def _shift_ratio(path: Path, factor: float, iterative: object = None) -> None:
    """Move the recorded ratio of the first case; flag it when ``iterative`` is set."""

    def shift(data):
        case = data["cases"][0]
        case["canonical"]["result"]["ratio"] = 2.0 * factor
        case["sha256"] = corpus.digest(case["canonical"])
        if iterative is not None:
            case["iterative"] = iterative

    _edit(path, shift)


def test_floats_within_the_bound_hold_although_the_digest_differs(tmp_path):
    _record(tmp_path, DIVIDE)
    path = corpus.corpus_path(tmp_path, DIVIDE)
    _shift_ratio(path, 1 + 3e-13)

    report = corpus.check(TOOL, tmp_path, commands=[DIVIDE])

    assert report.ok
    assert report.cases == 1


def test_an_unflagged_case_at_2e_8_is_a_change(tmp_path):
    _record(tmp_path, DIVIDE)
    _shift_ratio(corpus.corpus_path(tmp_path, DIVIDE), 1 + 2e-8)

    [finding] = corpus.check(TOOL, tmp_path, commands=[DIVIDE]).findings

    assert finding.kind == "changed"
    assert finding.largest_relative == pytest.approx(2e-8, rel=1e-3)
    assert "bound 1e-12" in finding.message


def test_a_flagged_case_at_2e_8_holds(tmp_path):
    _record(tmp_path, DIVIDE)
    reason = "scipy.optimize.minimize via stats.genextreme.fit"
    _shift_ratio(corpus.corpus_path(tmp_path, DIVIDE), 1 + 2e-8, reason)

    assert corpus.check(TOOL, tmp_path, commands=[DIVIDE]).ok


def test_a_flagged_case_beyond_1e_6_is_a_change(tmp_path):
    _record(tmp_path, DIVIDE)
    _shift_ratio(corpus.corpus_path(tmp_path, DIVIDE), 1 + 1e-5, "an optimizer")

    [finding] = corpus.check(TOOL, tmp_path, commands=[DIVIDE]).findings

    assert finding.kind == "changed"
    assert "iterative, bound 1e-06" in finding.message


def test_a_flagged_case_still_needs_identical_non_floats(tmp_path):
    _record(tmp_path, DIVIDE)
    path = corpus.corpus_path(tmp_path, DIVIDE)

    def flag_and_add(data):
        case = data["cases"][0]
        case["iterative"] = "an optimizer"
        case["canonical"]["result"]["iterations"] = 3
        case["sha256"] = corpus.digest(case["canonical"])

    _edit(path, flag_and_add)

    [finding] = corpus.check(TOOL, tmp_path, commands=[DIVIDE]).findings

    assert finding.kind == "changed"
    assert "result.iterations" in finding.message


@pytest.mark.parametrize(
    ("recorded", "current", "holds"),
    [
        (0.0, 1e-13, True),  # near zero: the floor of 1, not a relative 1
        (1e-20, 5e-13, True),
        (1e-20, 2e-12, False),  # the floor is the bound, not a free pass
        (1e6, 1e6 * (1 + 5e-13), True),  # relative above 1
        (1e6, 1e6 + 1e-5, False),
        (3, 3.0 + 1e-13, True),  # an integer and a float are compared as floats
        (3, 4, False),  # two integers are identical or differ
        ("1.0", "1.0000000000001", False),
        (None, 0.0, False),
    ],
)
def test_floats_compare_within_the_bound_of_max_one_and_their_size(
    recorded, current, holds
):
    found = corpus.compare({"x": recorded}, {"x": current})

    assert found.holds(corpus.RELATIVE_BOUND) is holds


def test_the_iterative_bound_is_relative_with_the_same_floor():
    found = corpus.compare({"shape": 0.0}, {"shape": 5e-7})

    assert found.holds(corpus.ITERATIVE_BOUND)
    assert not found.holds(corpus.RELATIVE_BOUND)
    assert not corpus.compare({"shape": 0.0}, {"shape": 2e-6}).holds(
        corpus.ITERATIVE_BOUND
    )


@pytest.mark.parametrize("reason", ["", "   ", None, 1, True])
def test_a_flag_without_a_reason_is_refused(tmp_path, reason):
    _record(tmp_path, DIVIDE)
    path = corpus.corpus_path(tmp_path, DIVIDE)
    _edit(path, lambda data: data["cases"][0].update(iterative=reason))

    with pytest.raises(ValueError, match="iterative"):
        corpus.load(path)


def test_a_flag_on_the_command_is_refused(tmp_path):
    _record(tmp_path, DIVIDE)
    path = corpus.corpus_path(tmp_path, DIVIDE)
    _edit(path, lambda data: data.update(iterative="an optimizer"))

    with pytest.raises(ValueError, match="not a command"):
        corpus.load(path)


def test_record_keeps_the_flag_and_flags_nothing_itself(tmp_path):
    _record(tmp_path, DIVIDE, ADD)
    divide = corpus.corpus_path(tmp_path, DIVIDE)
    _edit(divide, lambda data: data["cases"][0].update(iterative="an optimizer"))

    _record(tmp_path, DIVIDE, ADD)

    [flagged] = json.loads(divide.read_text(encoding="utf-8"))["cases"]
    [plain] = json.loads(corpus.corpus_path(tmp_path, ADD).read_text(encoding="utf-8"))[
        "cases"
    ]
    assert flagged["iterative"] == "an optimizer"
    assert "iterative" not in plain
    assert corpus.load(divide).cases[0].bound == corpus.ITERATIVE_BOUND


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
    assert not found.holds()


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
