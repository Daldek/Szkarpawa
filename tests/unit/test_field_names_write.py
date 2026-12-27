"""Where a result and a written CSV come from (Nogat DAT-7.1)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from szkarpawa import Command, ConflictError, Option, describe_input
from szkarpawa._provenance import PROVENANCE_FILE
from szkarpawa.schemas import validator
from tests.toy import TOOL


def _write(path: Path, **options: object) -> dict[str, object]:
    call = {"text": "a,b\r\n1,2\r\n", "output": str(path), **options}
    return TOOL.run_command("files write", call).to_dict()


def _reads_twice(*, input_file: str) -> dict[str, int]:
    """An operation whose two readers each know something of the file."""
    describe_input(input_file, provider="IMGW", station_code="0201")
    describe_input(Path(input_file), variable="Q", unit="m3/s", dataset=None)
    return {"values": 0}


READ = Command(
    name="files series",
    operation_id="toy_files_series",
    summary="Read.",
    summary_pl="Czytaj.",
    description="Read.",
    description_pl="Czytaj.",
    options=(Option("input_file", "path", "A file.", "Plik.", path_role="input"),),
    function=f"{__name__}._reads_twice",
    result_schema="toy-files-series/1",
    examples=({"input_file": "x"},),
    example_results=({},),
)


class TestInputs:
    def test_a_file_is_named_by_its_option_and_its_hash(self, tmp_path):
        path = tmp_path / "record.json"
        path.write_text('{"label": "x"}', encoding="utf-8")

        envelope = TOOL.run_command("files read", {"input_file": str(path)}).to_dict()

        validator("result-1").validate(envelope)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert envelope["provenance"] == {
            "inputs": [{"option": "input_file", "sha256": digest}]
        }

    def test_the_readers_of_a_file_say_what_they_know(self, tmp_path):
        path = tmp_path / "q.csv"
        path.write_text("Q\n1\n", encoding="utf-8")

        envelope = TOOL.run_command(READ, {"input_file": str(path)}).to_dict()

        (entry,) = envelope["provenance"]["inputs"]
        assert entry.pop("sha256")
        assert entry == {
            "option": "input_file",
            "provider": "IMGW",
            "station_code": "0201",
            "variable": "Q",
            "unit": "m3/s",
        }

    def test_a_run_without_a_file_has_no_provenance(self):
        envelope = TOOL.run_command("calc add", {"a": 1, "b": 2}).to_dict()
        assert "provenance" not in envelope

    def test_outside_a_run_nothing_is_kept(self):
        describe_input("x.csv", provider="IMGW")
        envelope = TOOL.run_command("calc add", {"a": 1, "b": 2}).to_dict()
        assert "provenance" not in envelope


class TestBesideACsv:
    def test_each_file_of_a_directory_has_its_entry(self, tmp_path):
        first = _write(tmp_path / "b.csv")
        _write(tmp_path / "a.csv")

        path = tmp_path / PROVENANCE_FILE
        assert first["provenance"] == {"files": [str(path)]}
        document = json.loads(path.read_text(encoding="utf-8"))
        assert document["schema"] == "nogat-provenance/1"
        assert list(document["files"]) == ["a.csv", "b.csv"]
        assert document["files"]["b.csv"] == {
            "producer": {"tool": "toy", "version": TOOL.version},
            "computation": {
                "command": "files write",
                "computation_version": first["computation_version"],
                "formula_versions": {},
            },
            "inputs": [],
        }

    def test_another_kind_of_file_has_none(self, tmp_path):
        assert "provenance" not in _write(tmp_path / "a.txt")
        assert not (tmp_path / PROVENANCE_FILE).exists()

    def test_the_plan_lists_it_and_writes_nothing(self, tmp_path):
        def actions():
            plan = _write(tmp_path / "a.csv", check=True)["result"]["targets"]
            return {Path(item["path"]).name: item["action"] for item in plan}

        assert actions() == {"a.csv": "write", PROVENANCE_FILE: "write"}
        assert list(tmp_path.iterdir()) == []
        _write(tmp_path / "b.csv")
        assert actions() == {"a.csv": "write", PROVENANCE_FILE: "replace"}

    @pytest.mark.parametrize("text", ["my notes", "[]", '{"schema": "x/1"}'])
    def test_a_file_of_another_kind_in_the_way_is_a_conflict(self, tmp_path, text):
        path = tmp_path / PROVENANCE_FILE
        path.write_text(text, encoding="utf-8")

        with pytest.raises(ConflictError) as caught:
            _write(tmp_path / "a.csv")

        assert caught.value.details["paths"] == [str(path)]
        assert path.read_text(encoding="utf-8") == text
        assert not (tmp_path / "a.csv").exists()
        _write(tmp_path / "a.csv", force=True)
        assert "a.csv" in json.loads(path.read_text(encoding="utf-8"))["files"]
