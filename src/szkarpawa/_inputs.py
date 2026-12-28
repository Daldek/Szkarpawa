"""Reading the JSON inputs of the framework's own commands.

``commands batch`` reads its calls from a JSON Lines file (:func:`read_json_lines`);
a tool's operations may read a JSON document of a file the same way
(:func:`read_json`). A missing file is :class:`~szkarpawa.NotFoundError`
(``details.reason`` ``path_missing``, which every tool shares, AGI-3.3); an
unreadable or malformed file is :class:`~szkarpawa.InputDataError` with
``details.path`` and ``details.reason`` (``encoding``, ``not_a_file``,
``unreadable``, ``invalid_json``, ``empty``). A tool's readers of its domain inputs
(series, tables) are its own.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, NoReturn

from szkarpawa.exceptions import InputDataError, InvalidParameterError, NotFoundError

__all__ = ["parse_json", "read_json", "read_json_lines", "read_text"]


def _file_path(path: str | os.PathLike[str], option: str | None = None) -> Path:
    text = os.fspath(path)
    if not text.strip():
        raise InvalidParameterError(
            "The input file path must not be empty",
            details={"option": option or "input_file", "reason": "empty"},
        )
    return Path(text).expanduser()


def read_text(path: str | os.PathLike[str]) -> str:
    """Return the text of a file: UTF-8, a leading BOM dropped.

    Parameters
    ----------
    path : str or os.PathLike
        File to read.

    Returns
    -------
    str
        Its text, line ends as they are.

    Raises
    ------
    NotFoundError
        If the file does not exist.
    InputDataError
        If it is not a file, cannot be read or is not UTF-8.
    """
    resolved = _file_path(path)
    try:
        with resolved.open("r", encoding="utf-8-sig", newline="") as stream:
            return stream.read()
    except FileNotFoundError as exc:
        raise NotFoundError(
            f"Input file not found: {resolved}",
            details={"path": str(resolved), "reason": "path_missing"},
            hint="Check the path; a relative path is resolved against the working "
            "directory.",
        ) from exc
    except UnicodeDecodeError as exc:
        raise InputDataError(
            f"{resolved}: not valid UTF-8 text (byte {exc.start})",
            details={
                "path": str(resolved),
                "reason": "encoding",
                "position": exc.start,
            },
            hint="Save the file as UTF-8 (with or without BOM).",
        ) from exc
    except OSError as exc:
        # Windows refuses to open a directory with PermissionError
        not_a_file = isinstance(exc, IsADirectoryError | NotADirectoryError)
        if not_a_file or os.path.isdir(resolved):
            raise InputDataError(
                f"{resolved} is not a file",
                details={"path": str(resolved), "reason": "not_a_file"},
            ) from exc
        raise InputDataError(
            f"{resolved} cannot be read: {exc.strerror or exc}",
            details={"path": str(resolved), "reason": "unreadable"},
        ) from exc


def _reject_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not valid JSON; use null for a missing value")


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build an object; a name given twice is refused, or one value would be lost."""
    found = dict(pairs)
    if len(found) < len(pairs):
        counts = Counter(name for name, _ in pairs)
        name = next(name for name, count in counts.items() if count > 1)
        raise ValueError(f"the name {name!r} is given {counts[name]} times")
    return found


def parse_json(text: str | bytes) -> Any:
    """Parse a JSON text of a person or a program.

    Parameters
    ----------
    text : str or bytes
        The JSON text.

    Returns
    -------
    object
        The parsed value.

    Raises
    ------
    ValueError
        If the text is not JSON (:class:`json.JSONDecodeError`), holds ``NaN`` or
        ``Infinity``, or an object gives a name twice, of which Python keeps the last
        value without a word.
    """
    return json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_object)


def json_elements(text: bytes) -> int:
    """Return how many values a JSON text can hold at most, without parsing it.

    Every value but the first follows a ``[``, a ``{`` or a ``,``. Those inside its
    strings count too, so a text of prose counts more than it holds.

    Parameters
    ----------
    text : bytes
        The JSON text, UTF-8.

    Returns
    -------
    int
        The number of those characters.
    """
    return sum(map(text.count, (b"[", b"{", b",")))


def read_json(path: str | os.PathLike[str]) -> Any:
    """Read the JSON document of a file.

    Parameters
    ----------
    path : str or os.PathLike
        File to read: UTF-8, with or without a BOM.

    Returns
    -------
    object
        The parsed document (:func:`parse_json`).

    Raises
    ------
    NotFoundError
        If the file does not exist.
    InputDataError
        If the file cannot be read, is not UTF-8 or is not JSON
        (``details.reason`` ``invalid_json``, with ``line`` and ``column``).
    """
    resolved = _file_path(path)
    text = read_text(resolved)
    try:
        return parse_json(text)
    except json.JSONDecodeError as exc:
        raise InputDataError(
            f"{resolved}: invalid JSON at line {exc.lineno}, column {exc.colno}: "
            f"{exc.msg}",
            details={
                "path": str(resolved),
                "reason": "invalid_json",
                "line": exc.lineno,
                "column": exc.colno,
            },
        ) from exc
    except ValueError as exc:
        raise InputDataError(
            f"{resolved}: {exc}",
            details={"path": str(resolved), "reason": "invalid_json"},
        ) from exc


def read_json_lines(path: str | os.PathLike[str]) -> list[Any]:
    r"""Read a JSON Lines file: one JSON value per line.

    Lines end with ``\n`` (``\r\n`` too); a final line end does not start another
    line. A line that is not JSON is not an error here: its item is the
    :class:`json.JSONDecodeError` (or the ``ValueError`` of :func:`parse_json`),
    so that a caller can answer each line on its own (``commands batch``).

    Parameters
    ----------
    path : str or os.PathLike
        File to read: UTF-8, with or without a BOM.

    Returns
    -------
    list
        One item per line: the parsed value, or the exception of a line that is not
        JSON.

    Raises
    ------
    NotFoundError
        If the file does not exist.
    InputDataError
        If the file cannot be read, is not UTF-8 or has no line (``details.reason``
        ``empty``).
    """
    resolved = _file_path(path)
    text = read_text(resolved)
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if not lines:
        raise InputDataError(
            f"{resolved}: the file has no line",
            details={"path": str(resolved), "reason": "empty"},
            hint="Write one JSON value per line.",
        )
    items: list[Any] = []
    for line in lines:
        try:
            items.append(parse_json(line.removesuffix("\r")))
        except ValueError as exc:  # json.JSONDecodeError is a ValueError
            items.append(exc)
    return items
