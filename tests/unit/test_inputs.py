"""Reading the JSON inputs of a command: text, a JSON document, JSON Lines.

A missing file is ``not_found`` with its path; a file that cannot be used is
``data_error`` with ``details.path`` and ``details.reason`` (``encoding``,
``not_a_file``, ``unreadable``, ``invalid_json``, ``empty``); a blank path is a wrong
option value. UTF-8 with or without a BOM is read on every platform.

Ported from the generic parts of Hydrolog's ``tests/unit/test_catalog_inputs.py``
(the files and JSON of ``read_table``); its readers of series, tables, watersheds,
stations, hydrographs and rating curves are Hydrolog's domain.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from szkarpawa._inputs import read_json, read_json_lines, read_text
from szkarpawa.exceptions import InputDataError, InvalidParameterError, NotFoundError

READERS = [read_text, read_json, read_json_lines]
"""Every reader: they share the errors of a file."""


def write(directory: Path, name: str, content: str | bytes, encoding: str = "utf-8"):
    """Write a test file and return its path."""
    path = directory / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_bytes(content.encode(encoding))
    return path


def failure(call: Callable[[], object], exc_type: type[Exception] = InputDataError):
    """Run ``call`` and return the expected error."""
    with pytest.raises(exc_type) as caught:
        call()
    return caught.value


@pytest.mark.parametrize("read", READERS, ids=lambda read: read.__name__)
class TestFiles:
    """The errors of a file, whatever is read from it."""

    def test_not_utf8_is_an_encoding_error_with_a_hint(self, read, tmp_path):
        path = write(tmp_path, "a.json", '["Łódź"]\n', encoding="cp1250")

        error = failure(lambda: read(path))

        assert error.code == "data_error"
        assert error.details["path"] == str(path)
        assert error.details["reason"] == "encoding"
        assert isinstance(error.details["position"], int)
        assert error.hint

    def test_missing_file_is_not_found(self, read, tmp_path):
        path = tmp_path / "nope.json"

        error = failure(lambda: read(path), NotFoundError)

        assert error.code == "not_found"
        assert error.details == {"path": str(path), "reason": "path_missing"}

    def test_directory_is_not_a_file(self, read, tmp_path):
        error = failure(lambda: read(tmp_path))

        assert error.details == {"path": str(tmp_path), "reason": "not_a_file"}

    @pytest.mark.parametrize("path", ["", "  "])
    def test_blank_path_is_a_validation_error(self, read, path):
        error = failure(lambda: read(path), InvalidParameterError)

        assert error.code == "validation_error"
        assert error.details["reason"] == "empty"

    def test_unreadable_file_is_a_data_error(self, read, tmp_path, monkeypatch):
        """A permission problem is ``data_error`` (unreadable), not a crash."""
        path = write(tmp_path, "a.json", "[1]\n")

        def deny(self, *args, **kwargs):
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr(Path, "open", deny)
        error = failure(lambda: read(path))

        assert error.code == "data_error"
        assert error.details == {"path": str(path), "reason": "unreadable"}

    def test_a_directory_refused_as_windows_does_is_not_a_file(
        self, read, tmp_path, monkeypatch
    ):
        """Windows refuses to open a directory with ``PermissionError``."""

        def deny(self, *args, **kwargs):
            raise PermissionError(13, "Permission denied", str(self))

        monkeypatch.setattr(Path, "open", deny)
        error = failure(lambda: read(tmp_path))

        assert error.details == {"path": str(tmp_path), "reason": "not_a_file"}

    def test_a_home_relative_path_is_expanded(self, read, home):
        write(home, "a.json", "[1]\n")

        assert read("~/a.json") == read(home / "a.json")


class TestReadText:
    def test_utf8_bom_is_dropped(self, tmp_path):
        assert read_text(write(tmp_path, "a.txt", b"\xef\xbb\xbfab\n")) == "ab\n"

    def test_line_ends_are_kept(self, tmp_path):
        assert read_text(write(tmp_path, "a.txt", "a\r\nb\n")) == "a\r\nb\n"

    def test_polish_text_is_read_as_utf8(self, tmp_path):
        text = "zażółć gęślą jaźń\n"

        assert read_text(write(tmp_path, "a.txt", text)) == text


class TestReadJson:
    def test_a_document_keeps_its_types(self, tmp_path):
        data = {"name": "Łódź", "values": [1, 2.5, None], "ok": True}

        assert read_json(write(tmp_path, "a.json", json.dumps(data))) == data

    def test_json_bom_is_ignored(self, tmp_path):
        """Windows editors add a BOM to JSON files."""
        assert read_json(write(tmp_path, "a.json", b"\xef\xbb\xbf[1, 2]")) == [1, 2]

    def test_invalid_json_reports_the_position(self, tmp_path):
        """Syntax errors carry line and column (as the ``json`` module counts them)."""
        path = write(tmp_path, "a.json", '{"a": [1,\n 2,]}')

        error = failure(lambda: read_json(path))

        assert error.code == "data_error"
        assert error.details["path"] == str(path)
        assert error.details["reason"] == "invalid_json"
        assert error.details["line"] == 2
        # Python 3.13 points at the trailing comma (3), Python 3.12 at the bracket (4).
        assert error.details["column"] in (3, 4)

    @pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
    def test_a_non_finite_literal_is_rejected(self, tmp_path, constant):
        """``NaN`` is not JSON; a missing value is ``null``."""
        path = write(tmp_path, "a.json", f"[1, {constant}]")

        error = failure(lambda: read_json(path))

        assert error.details == {"path": str(path), "reason": "invalid_json"}

    def test_a_name_given_twice_is_refused(self, tmp_path):
        """Python would keep the last value without a word."""
        path = write(tmp_path, "a.json", '{"zone": {"cn": 70, "cn": 80}}')

        error = failure(lambda: read_json(path))

        assert error.details == {"path": str(path), "reason": "invalid_json"}
        assert "'cn' is given 2 times" in str(error)

    def test_an_empty_file_is_invalid_json(self, tmp_path):
        error = failure(lambda: read_json(write(tmp_path, "a.json", "")))

        assert error.details["reason"] == "invalid_json"


class TestReadJsonLines:
    def test_one_value_per_line(self, tmp_path):
        path = write(tmp_path, "a.jsonl", '{"a": 1}\n[2]\n"three"\nnull\n')

        assert read_json_lines(path) == [{"a": 1}, [2], "three", None]

    def test_crlf_line_ends_and_a_bom_are_read(self, tmp_path):
        path = write(tmp_path, "a.jsonl", b'\xef\xbb\xbf{"a": 1}\r\n[2]\r\n')

        assert read_json_lines(path) == [{"a": 1}, [2]]

    def test_the_last_line_needs_no_line_end(self, tmp_path):
        assert read_json_lines(write(tmp_path, "a.jsonl", "1\n2")) == [1, 2]

    def test_a_line_that_is_not_json_is_its_error_and_the_others_are_read(
        self, tmp_path
    ):
        path = write(tmp_path, "a.jsonl", '1\n{"a": \n\nNaN\n4\n')

        items = read_json_lines(path)

        assert len(items) == 5
        assert items[0] == 1 and items[4] == 4
        assert isinstance(items[1], json.JSONDecodeError)
        assert isinstance(items[2], json.JSONDecodeError)  # a blank line
        assert isinstance(items[3], ValueError)

    @pytest.mark.parametrize("content", ["", b"\xef\xbb\xbf"])
    def test_a_file_without_a_line_is_empty(self, tmp_path, content):
        path = write(tmp_path, "a.jsonl", content)

        error = failure(lambda: read_json_lines(path))

        assert error.code == "data_error"
        assert error.details == {"path": str(path), "reason": "empty"}
        assert error.hint

    def test_a_lone_line_end_is_one_blank_line(self, tmp_path):
        (item,) = read_json_lines(write(tmp_path, "a.jsonl", "\n"))

        assert isinstance(item, json.JSONDecodeError)
