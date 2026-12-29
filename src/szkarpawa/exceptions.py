"""Exceptions and the error-code registry of the tools built on Szkarpawa.

Every :class:`SzkarpawaError` carries a machine-readable ``code`` from
:data:`ERROR_CODES`, JSON-compatible ``details`` and an optional one-line ``hint``.
Each exception class has a default code (:attr:`SzkarpawaError.default_code`); a raise
site may pass another registered code with ``code=``. The registry maps every code to
a Polish and an English title and to the CLI exit code, so the CLI, the MCP server, the
REST server and Python callers of every tool report the same error the same way (see
:func:`error_document`, the ``<tool>-error/1`` document). The registry is the Nogat
error registry (ERR-3): :mod:`szkarpawa._errors` is generated from the copy in
``src/szkarpawa/schemas/nogat/error_registry.json``.

A tool raises these classes, or exposes them under names of its own (its base error
``<Tool>Error`` is :class:`SzkarpawaError`, DEV-11.1), so the framework, which catches
:class:`SzkarpawaError`, reports every error of the tool's operations with its code.

Notes
-----
Messages are English; only the registry titles are localized (``lang="pl"`` or
``"en"``). :class:`InvalidParameterError` is also a :class:`ValueError`, so ``except
ValueError`` handlers keep catching invalid arguments; :func:`error_document` checks
:class:`SzkarpawaError` first, so it never reports such an error as a bug.
"""

from __future__ import annotations

import copy
import errno
import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, ClassVar, Final, Literal, cast

from szkarpawa._errors import CODES, ErrorCodeName
from szkarpawa._remote import current_client

__all__ = [
    "COMMAND_ERRORS",
    "ERROR_CODES",
    "CalculationError",
    "ConflictError",
    "ErrorCode",
    "ErrorSpec",
    "ForbiddenPathError",
    "InputDataError",
    "InvalidParameterError",
    "MissingDependencyError",
    "SzkarpawaError",
    "NotFoundError",
    "OutputError",
    "check_work",
    "error_document",
    "error_schema",
]

ErrorCode = ErrorCodeName
"""Name of a registry code that a CLI or MCP call can end with."""


def error_schema(tool: str) -> str:
    """Return the ``schema`` of the error documents of ``tool``: ``<tool>-error/1``.

    Parameters
    ----------
    tool : str
        Name of the tool (``"hydrolog"``).

    Returns
    -------
    str
        The schema id (AGI-4.3).

    Examples
    --------
    >>> error_schema("hydrolog")
    'hydrolog-error/1'
    """
    return f"{tool}-error/1"


@dataclass(frozen=True)
class ErrorSpec:
    """Registry entry describing one error code.

    Attributes
    ----------
    code : ErrorCode
        Machine-readable error code.
    title : str
        Short Polish title.
    title_en : str
        Short English title.
    exit_code : int
        Exit code of the CLI for this error.
    """

    code: ErrorCode
    title: str
    title_en: str
    exit_code: int


ERROR_CODES: Mapping[str, ErrorSpec] = MappingProxyType(
    {
        entry.code: ErrorSpec(
            code=cast(ErrorCode, entry.code),
            title=entry.title_pl,
            title_en=entry.title,
            exit_code=entry.exit_code,
        )
        for entry in CODES
        if entry.exit_code is not None
    }
)
"""Every registry code a call can end with, keyed by code (from ``_errors``, ERR-3).

The codes of the REST server alone (``unauthorized``, ``method_not_allowed``,
``rate_limited``) have no exit code and are not here; the server words them itself.
"""

COMMAND_ERRORS: Final[tuple[str, ...]] = tuple(
    code
    for code in ERROR_CODES
    if code not in ("internal_error", "cancelled", "terminated")
)
"""Registry codes a command can declare in ``Command.errors`` (AGI-2.2).

Every code with an exit code except ``internal_error`` (any command can end with it),
``cancelled`` and ``terminated`` (outcomes of a run, not of a command).
"""

_INTERNAL_HINT: Final = (
    "This is a bug: report it with the command, the inputs and the tool's version."
)
_IO_HINT: Final = "Check that the path exists and that you have permission to use it."


class SzkarpawaError(Exception):
    """Base exception of every tool built on Szkarpawa.

    Parameters
    ----------
    message : str, optional
        Human-readable description (English); becomes ``str(exc)``.
    code : ErrorCode or None, optional
        Error code from :data:`ERROR_CODES`; ``None`` selects the class default
        (:attr:`default_code`).
    details : Mapping[str, object] or None, optional
        JSON-compatible context (e.g. ``option``, ``value``, ``allowed``,
        ``path``); stored as an independent deep copy.
    hint : str or None, optional
        One-line remediation suggestion shown next to the message.

    Attributes
    ----------
    default_code : ErrorCode
        Code used when the raise site does not pass ``code``.
    code : ErrorCode
        Registered error code of this instance.
    details : dict
        Copy of the given context; empty when none was given.
    hint : str or None
        Remediation suggestion, if any.

    Raises
    ------
    ValueError
        If ``code`` is not a key of :data:`ERROR_CODES`.

    Examples
    --------
    >>> exc = InvalidParameterError("CN must be 0-100, got 120")
    >>> exc.code
    'validation_error'
    >>> exc = InvalidParameterError("bad", details={"option": "cn"}, hint="Use 0-100.")
    >>> exc.details
    {'option': 'cn'}
    """

    default_code: ClassVar[ErrorCode] = "internal_error"

    code: ErrorCode
    details: dict[str, Any]
    hint: str | None

    def __init__(
        self,
        message: str = "",
        *,
        code: ErrorCode | None = None,
        details: Mapping[str, object] | None = None,
        hint: str | None = None,
    ) -> None:
        resolved = self.default_code if code is None else code
        if resolved not in ERROR_CODES:
            raise ValueError(
                f"Unknown error code {resolved!r}; allowed: {', '.join(ERROR_CODES)}"
            )
        super().__init__(message)
        self.code = resolved
        self.details = copy.deepcopy(dict(details or {}))
        self.hint = hint

    @property
    def exit_code(self) -> int:
        """int: CLI exit code of this error's code (see :data:`ERROR_CODES`)."""
        return ERROR_CODES[self.code].exit_code


class InvalidParameterError(SzkarpawaError, ValueError):
    """Invalid parameter value.

    Default code: ``validation_error``. Also a :class:`ValueError`, so ``except
    ValueError`` keeps catching invalid arguments. Where an ``except`` chain must tell
    the two apart, list :class:`SzkarpawaError` (or this class) before
    :class:`ValueError`.
    """

    default_code: ClassVar[ErrorCode] = "validation_error"


def check_work(option: str, count: int, maximum: int, what: str) -> None:
    """Refuse a call of a server's client that asks for too much work.

    A few numbers of a call can ask for hours of computation or gigabytes of memory. On
    a server they are somebody else's, so an operation counts the work first. On the
    command line, in Python and over MCP on stdio the computer is the caller's own, and
    this function lets everything through.

    Parameters
    ----------
    option : str
        Name of the option that asks for it (``details["option"]``).
    count : int
        How many there are.
    maximum : int
        The most a client of a server may ask for: at least five times the largest use.
    what : str
        What is counted, in the plural.

    Raises
    ------
    InvalidParameterError
        In a run for a client of a server, with the reason ``too_much_work``, the
        ``count`` and the ``maximum``.
    """
    if count > maximum and current_client() is not None:
        raise InvalidParameterError(
            f"Option {option!r}: {count} {what} (at most {maximum} on a server)",
            details={
                "option": option,
                "reason": "too_much_work",
                "count": count,
                "maximum": maximum,
            },
            hint="Ask for less, or run the command on your own computer, where it has "
            "no such limit.",
        )


class ConflictError(SzkarpawaError):
    """The operation conflicts with the current state (an output file exists).

    Default code: ``conflict``.
    """

    default_code: ClassVar[ErrorCode] = "conflict"


class CalculationError(SzkarpawaError):
    """Error during calculation (valid-looking input, no result possible).

    Default code: ``calculation_error``.
    """

    default_code: ClassVar[ErrorCode] = "calculation_error"


class InputDataError(SzkarpawaError):
    """Input data is unreadable or malformed (bad CSV/JSON, wrong columns, bad raster).

    Default code: ``data_error``.
    """

    default_code: ClassVar[ErrorCode] = "data_error"


class MissingDependencyError(SzkarpawaError):
    """An optional extra (``[server]``, ``[mcp]``, ...) is not installed.

    Default code: ``missing_dependency``.
    """

    default_code: ClassVar[ErrorCode] = "missing_dependency"


class ForbiddenPathError(SzkarpawaError):
    """A path lies outside the allowed directories.

    Default code: ``forbidden``.
    """

    default_code: ClassVar[ErrorCode] = "forbidden"


class NotFoundError(SzkarpawaError):
    """An input file or a command does not exist.

    Default code: ``not_found``.
    """

    default_code: ClassVar[ErrorCode] = "not_found"


class OutputError(SzkarpawaError):
    """An output file cannot be written.

    Default code: ``io_error``.
    """

    default_code: ClassVar[ErrorCode] = "io_error"


def _jsonable_details(details: Mapping[str, object]) -> dict[str, Any]:
    """JSON-compatible copy of ``details``; unknown objects become their ``str``."""
    from szkarpawa._serialization import to_jsonable

    try:
        converted: dict[str, Any] = to_jsonable(dict(details))
    except (TypeError, ValueError):
        return {str(key): _fallback_value(value) for key, value in details.items()}
    return converted


def _fallback_value(value: object) -> Any:
    if value is None or isinstance(value, str | bool | int):
        return value
    return str(value)


def _os_error_parts(exc: OSError) -> tuple[str, dict[str, Any]]:
    """Message and details of a file-system error (``errno`` name and ``path``)."""
    filename = exc.filename
    path = (
        os.fsdecode(filename)
        if isinstance(filename, str | bytes | os.PathLike)
        else None
    )
    reason = exc.strerror or str(exc)
    details: dict[str, Any] = {}
    if exc.errno is not None:
        details["errno"] = errno.errorcode.get(exc.errno, str(exc.errno))
    if path is not None:
        details["path"] = path
    return (f"{reason}: {path}" if path else reason), details


def error_document(
    exc: BaseException,
    command: str | None = None,
    lang: Literal["pl", "en"] = "en",
    *,
    tool: str,
) -> dict[str, Any]:
    """Describe an exception as a ``<tool>-error/1`` document (AGI-4.3).

    The document is the CLI stderr line (``--json``), the content of an MCP
    ``isError`` result and the body of a REST problem. A :class:`SzkarpawaError` keeps
    its ``code``, ``hint`` and ``details``. An :class:`OSError` that no operation
    wrapped is reported as ``io_error`` (``details``: ``errno`` name and ``path``).
    Every other exception is a bug of the tool and becomes ``internal_error`` with the
    exception class in ``details["exception"]``.

    In a tool's REST server the document is for a client who is not at the computer:
    each of those other exceptions, an :class:`OSError` included, has the fixed message
    of :data:`szkarpawa._remote.UNEXPECTED` and an ``error_id`` in ``details``, under
    which the server's log has the cause, and no other error names a directory of the
    server.

    Parameters
    ----------
    exc : BaseException
        The exception to describe.
    command : str or None, optional
        Catalog name of the failed command (``"tc kirpich"``), if known.
    lang : {"pl", "en"}, optional
        Language of ``title`` (machine output is English, AGI-9.2); ``message`` and
        ``hint`` are always English.
    tool : str
        Name of the tool whose document it is (``"hydrolog"``).

    Returns
    -------
    dict
        ``{"schema": "<tool>-error/1", "code", "title", "message", "hint",
        "details", "exit_code", "command"}``; JSON-compatible. ``hint`` and
        ``command`` are left out when there is none.

    Raises
    ------
    ValueError
        If ``lang`` is not ``"pl"`` or ``"en"``.

    Examples
    --------
    >>> doc = error_document(NotFoundError("No such command"), "x y", tool="toy")
    >>> doc["schema"], doc["code"], doc["title"], doc["exit_code"]
    ('toy-error/1', 'not_found', 'Not found', 3)
    """
    if lang not in ("pl", "en"):
        raise ValueError(f"Unknown language {lang!r}; allowed: pl, en")
    details: Mapping[str, object]
    client = current_client()
    code: ErrorCode
    hint: str | None
    if client is not None and (
        not isinstance(exc, SzkarpawaError) or exc.code == "internal_error"
    ):
        code = "internal_error"
        message, hint, details = client.unexpected(exc)
    elif isinstance(exc, SzkarpawaError):
        code = exc.code
        message = str(exc)
        hint = exc.hint
        details = exc.details
    elif isinstance(exc, OSError):
        code = "io_error"
        message, details = _os_error_parts(exc)
        hint = _IO_HINT
    else:
        code = "internal_error"
        message = f"{type(exc).__name__}: {exc}"
        hint = _INTERNAL_HINT
        details = {"exception": type(exc).__name__}
    spec = ERROR_CODES[code]
    document: dict[str, Any] = {
        "schema": error_schema(tool),
        "code": code,
        "title": spec.title_en if lang == "en" else spec.title,
        "message": message,
    }
    if hint:
        document["hint"] = hint
    document["details"] = _jsonable_details(details)
    document["exit_code"] = spec.exit_code
    if command is not None:
        document["command"] = command
    return document if client is None else client.without_directories(document)
