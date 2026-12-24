"""Tests of ``commands batch``: catalog calls run in one process.

Each call of a batch, a line of a JSON Lines file or an item of ``calls``, gets the
document that the command line prints with ``--json`` for the call alone: its
``toy-result/1`` envelope, or its ``toy-error/1`` document. A failed call does not
stop the batch, which is then ``partial`` (exit 10), or ``failed`` (exit 11) when no
call succeeded. A batch runs offline and writes only its own output: a call that goes
online, writes a file or is refused by the tool (``Tool.batch_refused``) fails with
``not_in_batch``.

Ported from the generic ``TestBatch`` of Hydrolog's ``tests/unit/test_station_batch.py``
to the toy tool.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from szkarpawa import (
    ConflictError,
    InputDataError,
    InvalidParameterError,
)
from szkarpawa._progress import reporting
from szkarpawa.catalog.lines import option_arguments
from szkarpawa.cli import main
from tests.toy import TOOL

RECORD = Path(__file__).resolve().parents[1] / "toy" / "data" / "record.json"


@pytest.fixture
def station(tmp_path: Path) -> Path:
    """A directory with an input file of the toy, ``record.json``."""
    shutil.copy(RECORD, tmp_path / "record.json")
    return tmp_path


def write_calls(directory: Path, *lines: object) -> Path:
    """A JSON Lines file of calls; a ``str`` line is written as it is."""
    path = directory / "calls.jsonl"
    text = [line if isinstance(line, str) else json.dumps(line) for line in lines]
    path.write_text("\n".join(text) + "\n", encoding="utf-8")
    return path


def call(command: str, **options: object) -> dict[str, Any]:
    return {"command": command, "options": options}


def batch(calls: Path, **options: object) -> tuple[dict[str, Any], list[dict]]:
    """Run a batch; its envelope and the documents of its output lines."""
    output = calls.parent / "results.jsonl"
    envelope = TOOL.run_command(
        "commands batch",
        {"input_file": str(calls), "output": str(output), **options},
    ).to_dict()
    lines = output.read_text(encoding="utf-8").splitlines()
    return envelope, [json.loads(line) for line in lines]


class TestBatch:
    def test_each_line_is_what_the_command_line_prints_for_the_call_alone(
        self, station, monkeypatch, capsys
    ):
        calls = [
            call("calc divide", numerator=3, denominator=1.5),
            call("toy_calc_mean", values=[1, -2, 3], mode="geometric"),
            call("files read", input_file="record.json"),
            call("calc divide", numerator=3, denominator=0),  # calculation_error
            call("files read", input_file="missing.json"),
        ]
        path = write_calls(station, *calls)
        monkeypatch.chdir(station)
        _, documents = batch(path)
        output = (station / "results.jsonl").read_text(encoding="utf-8").splitlines()

        for line, (text, item) in enumerate(zip(output, calls, strict=True), start=1):
            command = TOOL.get_command(str(item["command"]))
            argv = [
                *command.name.split(),
                *option_arguments(command, item["options"]),
                "--json",
            ]
            code = main(TOOL, argv)
            out, err = capsys.readouterr()
            alone = out if code == 0 else err.splitlines()[-1] + "\n"
            assert text + "\n" == alone, f"line {line}"
        assert [d["schema"] for d in documents] == [
            "toy-result/1",
            "toy-result/1",
            "toy-result/1",
            "toy-error/1",
            "toy-error/1",
        ]
        assert [d["code"] for d in documents[3:]] == [
            "calculation_error",
            "not_found",
        ]

    def test_a_failed_call_does_not_stop_the_batch_and_makes_it_partial(self, station):
        path = write_calls(
            station,
            call("calc add", a=1, b=2),
            "not json",
            ["a", "list"],
            {"command": "calc add"},
            call("calc nothing"),
            call("view serve"),
            call("commands batch", input_file="calls.jsonl", output="x.jsonl"),
            call("calc divide", numerator=-1, denominator=2),
            call("toy_calc_add", a=1.5, b=2),
        )
        envelope, documents = batch(path)

        assert envelope["status"] == "partial"
        result = envelope["result"]
        assert (result["n_calls"], result["n_ok"], result["n_failed"]) == (9, 2, 7)
        assert result["failed"] == [
            {"line": 2, "command": None, "code": "validation_error"},
            {"line": 3, "command": None, "code": "validation_error"},
            {"line": 4, "command": "calc add", "code": "validation_error"},
            {"line": 5, "command": "calc nothing", "code": "validation_error"},
            {"line": 6, "command": "view serve", "code": "validation_error"},
            {"line": 7, "command": "commands batch", "code": "validation_error"},
            {"line": 8, "command": "calc divide", "code": "validation_error"},
        ]
        reasons = [d["details"].get("reason") for d in documents[1:7]]
        assert reasons == [
            "invalid_call",
            "invalid_call",
            "invalid_call",
            "unknown_command",
            "not_in_batch",
            "not_in_batch",
        ]
        assert documents[1]["details"]["line"] == 2
        assert documents[7]["details"]["option"] == "numerator"
        assert documents[8]["result"]["sum"] == 3.5
        assert [item["status"] for item in envelope["items"]] == [
            "ok",
            *["failed"] * 7,
            "ok",
        ]
        assert envelope["items"][4] == {
            "id": 5,
            "status": "failed",
            "code": "validation_error",
            "reason": "unknown_command",
            "message": documents[4]["message"],
        }

    def test_a_call_that_goes_online_or_writes_a_file_is_refused(self, station):
        path = write_calls(
            station,
            call("net fetch", key="abc"),
            call("files write", text="x", output="written.txt"),
            call("files write", text="x", output="written.txt", check=True),
            call("calc add", a=1, b=2),
        )
        envelope, documents = batch(path)

        assert [item["status"] for item in envelope["items"]] == [
            "failed",
            "failed",
            "failed",
            "ok",
        ]
        assert [d["details"]["reason"] for d in documents[:3]] == [
            "not_in_batch",
            "not_in_batch",
            "not_in_batch",
        ]
        assert [item["reason"] for item in envelope["items"][:3]] == [
            "not_in_batch",
            "not_in_batch",
            "not_in_batch",
        ]
        assert not (station / "written.txt").exists()
        assert documents[3]["result"]["sum"] == 3

    def test_a_former_name_runs_the_command_with_its_notice(self, station):
        path = write_calls(station, call("calc plus", a=1, b=2))
        envelope, documents = batch(path)

        assert envelope["status"] == "ok"
        assert documents[0]["command"] == "calc add"
        assert [notice["code"] for notice in documents[0]["notices"]] == ["deprecated"]

    def test_the_command_line_prints_the_envelope_and_exits_with_the_outcome(
        self, station, capsys
    ):
        partial = write_calls(station, call("calc add", a=1, b=2), "{}")
        output = station / "results.jsonl"
        argv = ["commands", "batch", "--input-file", str(partial), "--json", "-q"]

        assert main(TOOL, [*argv, "--output", str(output)]) == 10
        out, err = capsys.readouterr()
        assert (json.loads(out)["status"], err) == ("partial", "")

        write_calls(station, "{}", "[]")  # the same file, now without a good call
        assert main(TOOL, [*argv, "--output", str(output), "--force"]) == 11
        out, err = capsys.readouterr()
        assert (json.loads(out)["status"], err) == ("failed", "")

        write_calls(station, call("calc add", a=1, b=2))
        assert main(TOOL, [*argv, "--output", str(output), "--force"]) == 0
        out, err = capsys.readouterr()
        assert (json.loads(out)["status"], err) == ("ok", "")

    def test_relative_paths_are_taken_from_the_directory_of_the_calls(
        self, station, tmp_path_factory, monkeypatch
    ):
        path = write_calls(station, call("files read", input_file="record.json"))
        monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))
        envelope, documents = batch(path)

        assert envelope["status"] == "ok"
        assert documents[0]["inputs"]["input_file"] == str(station / "record.json")

    def test_the_path_policy_of_the_batch_covers_every_call(
        self, station, tmp_path_factory
    ):
        outside = tmp_path_factory.mktemp("outside") / "record.json"
        shutil.copy(station / "record.json", outside)
        path = write_calls(
            station,
            call("files read", input_file="record.json"),
            call("files read", input_file=str(outside)),
        )
        envelope = TOOL.run_command(
            "commands batch",
            {"input_file": str(path), "output": str(station / "results.jsonl")},
            allowed_dirs=[station],
        ).to_dict()
        assert envelope["result"]["failed"] == [
            {"line": 2, "command": "files read", "code": "forbidden"}
        ]

    def test_check_plans_the_output_and_runs_nothing(self, station):
        path = write_calls(station, call("calc add", a=1, b=2))
        progress: list[tuple[int, int | None]] = []
        with reporting(lambda done, total, _: progress.append((done, total))):
            envelope = TOOL.run_command(
                "commands batch",
                {
                    "input_file": str(path),
                    "output": str(station / "r.jsonl"),
                    "check": True,
                },
            ).to_dict()
        assert envelope["result"]["targets"][0]["action"] == "write"
        assert "items" not in envelope
        assert not (station / "r.jsonl").exists()
        assert progress == []

    def test_the_file_errors_of_the_batch_itself(self, station):
        empty = station / "empty.jsonl"
        empty.write_text("", encoding="utf-8")
        with pytest.raises(InputDataError) as caught:
            batch(empty)
        assert caught.value.details["reason"] == "empty"

        path = write_calls(station, call("calc add", a=1, b=2))
        with pytest.raises(InvalidParameterError) as same:
            TOOL.run_command(
                "commands batch", {"input_file": str(path), "output": str(path)}
            )
        assert same.value.details["reason"] == "conflict"

        batch(path)
        with pytest.raises(ConflictError):
            batch(path)
        assert batch(path, force=True)[0]["result"]["files"][0]["status"] == "replaced"

    def test_inline_calls_return_the_lines_that_a_file_run_writes(self, station):
        calls = [
            call("calc add", a=1.0, b=2.0),
            call("files read", input_file=str(station / "record.json")),
            call("slow count", steps=3),
            call("calc nothing"),
            call("calc divide", numerator=-1, denominator=2),
        ]
        written, lines = batch(write_calls(station, *calls))
        progress: list[tuple[int, int | None]] = []
        with reporting(lambda done, total, _: progress.append((done, total))):
            inline = TOOL.run_command("commands batch", {"calls": calls}).to_dict()

        assert inline["result"]["results"] == lines
        assert written["result"]["results"] is None
        assert inline["result"].get("files", []) == []
        assert sorted(path.name for path in station.iterdir()) == sorted(
            ["record.json", "calls.jsonl", "results.jsonl"]
        )
        for key in ("n_calls", "n_ok", "n_failed", "failed"):
            assert inline["result"][key] == written["result"][key]
        assert inline["status"] == "partial" and inline["items"] == written["items"]
        # the progress is the calls done, not the steps of a long call
        assert progress == [(0, 5), (1, 5), (2, 5), (3, 5), (4, 5), (5, 5)]

    def test_an_inline_call_is_refused_as_a_line_and_names_calls(self):
        envelope = TOOL.run_command(
            "commands batch",
            {
                "calls": [
                    call("files write", text="x", output="written.txt"),
                    {"command": "calc add"},
                ]
            },
        ).to_dict()

        assert envelope["status"] == "failed"
        assert [d["details"] for d in envelope["result"]["results"]] == [
            {"option": "calls", "reason": "not_in_batch", "line": 1},
            {"option": "calls", "reason": "invalid_call", "line": 2},
        ]

    def test_inline_relative_paths_are_taken_from_the_working_directory(
        self, station, monkeypatch
    ):
        monkeypatch.chdir(station)
        envelope = TOOL.run_command(
            "commands batch",
            {"calls": [call("files read", input_file="record.json")]},
        ).to_dict()

        assert envelope["status"] == "ok"
        result = envelope["result"]["results"][0]
        assert result["inputs"]["input_file"] == str(station / "record.json")

    def test_check_without_output_plans_nothing_and_runs_nothing(self):
        progress: list[tuple[int, int | None]] = []
        with reporting(lambda done, total, _: progress.append((done, total))):
            envelope = TOOL.run_command(
                "commands batch",
                {"calls": [call("calc add", a=1, b=2)], "check": True},
            ).to_dict()

        assert envelope["result"] == {"schema": "toy-plan/1", "targets": []}
        assert progress == []

    def test_inline_calls_and_a_file_exclude_each_other(self, station):
        path = write_calls(station, call("calc add", a=1, b=2))
        with pytest.raises(InvalidParameterError) as both:
            TOOL.run_command(
                "commands batch",
                {"input_file": str(path), "calls": [call("calc add")]},
            )
        assert both.value.details["reason"] == "one_of"
        with pytest.raises(InvalidParameterError) as neither:
            TOOL.run_command("commands batch", {"output": str(station / "r.jsonl")})
        assert neither.value.details["reason"] == "missing_option"

    @pytest.mark.parametrize("calls", [[], "calc add", {"command": "calc add"}])
    def test_inline_calls_are_a_non_empty_list(self, calls):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.run_command("commands batch", {"calls": calls})
        assert caught.value.details["option"] == "calls"
