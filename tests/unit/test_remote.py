"""The error documents of a client who is not at the computer (``_remote``)."""

import json
import os

import pytest

from szkarpawa._remote import UNEXPECTED, for_client
from szkarpawa.exceptions import (
    InputDataError,
    InvalidParameterError,
    SzkarpawaError,
    check_work,
    error_document,
)


def native(text):
    """Return ``text`` with its POSIX paths as this system writes them."""
    if os.sep == "/":
        return text
    return text.replace("/opt", "C:/opt").replace("/srv", "C:/srv").replace("/", os.sep)


@pytest.mark.parametrize(
    "exc",
    [
        KeyError("/srv/a"),
        PermissionError(13, "Permission denied", "/srv/a"),
        SzkarpawaError("Operation 'x' cannot be imported (/srv/a)"),
        ValueError("/srv/a\udcff"),  # a file name that is no UTF-8
    ],
)
def test_every_unexpected_failure_is_one_sentence_and_an_id(exc):
    with for_client() as failures:
        document = error_document(exc, "calc add", tool="toy")

    (failure,) = failures
    assert document["code"] == "internal_error"
    assert document["message"] == UNEXPECTED
    assert document["details"]["error_id"] == failure.error_id
    assert "/srv/a" not in json.dumps(document)
    assert "/srv/a" in failure.report
    failure.report.encode("utf-8")


def test_the_person_at_the_computer_still_reads_the_text():
    with for_client():
        pass

    document = error_document(RuntimeError("no /srv/a"), tool="toy")

    assert document["message"] == "RuntimeError: no /srv/a"


@pytest.mark.skipif(os.sep != "/", reason="the texts hold POSIX paths")
@pytest.mark.parametrize(
    ("message", "shown"),
    [
        ("/srv/data/a/b.csv: row 3", "a/b.csv: row 3"),
        ("cannot read '/srv/data/b.csv'", "cannot read 'b.csv'"),
        ("file:///srv/data/b.csv", "file://b.csv"),
        ("nothing in /srv/data.", "nothing in .."),
        ("nothing in /srv/data", "nothing in ."),
        ("/srv/database/b.csv", "/srv/database/b.csv"),
        ("/srv/data.old/b.csv", "/srv/data.old/b.csv"),
        ("/mnt/srv/data/b.csv", "/mnt/srv/data/b.csv"),
        ("GET /api/v1/calc/add, 3 mm/h", "GET /api/v1/calc/add, 3 mm/h"),
    ],
)
def test_the_directories_of_the_server_leave_the_text(message, shown):
    with for_client(lambda: ["/srv/data", "/", ""]):
        document = error_document(InputDataError(message), tool="toy")

    assert document["message"] == shown


def test_a_file_of_a_directory_of_the_server_is_named_from_it():
    exc = InputDataError("bad", details={"path": native("/srv/data/a/b.csv")})

    with for_client(lambda: [native("/srv/data")]):
        document = error_document(exc, tool="toy")

    assert document["details"] == {"path": "a/b.csv"}


def test_a_path_outside_the_known_directories_keeps_its_name():
    path = native("/opt/keys/a.key")
    exc = InputDataError(f"{path} is empty", details={"path": path})

    with for_client(lambda: [native("/srv/data")]):
        document = error_document(exc, tool="toy")

    assert document["message"] == "a.key is empty"
    assert document["details"] == {"path": "a.key"}


def test_only_a_client_of_a_server_has_a_limit_of_work():
    check_work("steps", 10**12, 100, "steps")

    with for_client():
        check_work("steps", 100, 100, "steps")
        with pytest.raises(InvalidParameterError) as caught:
            check_work("steps", 101, 100, "steps")

    assert caught.value.details == {
        "option": "steps",
        "reason": "too_much_work",
        "count": 101,
        "maximum": 100,
    }
