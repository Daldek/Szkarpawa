"""The problem documents of a tool's server (AGI-6.3, AGI-6.4).

Every error is ``application/problem+json`` (RFC 9457) that is also a
``<tool>-error/1`` document: ``type`` (the entry of its code on the page of Nogat's
error registry), ``title`` (the registry's title in the language of
``Accept-Language``: Polish for ``pl``, else English), ``status`` (the registry's HTTP
status), ``detail`` (the message, English like every message of a tool), ``instance``
(the path of the request), and the fields of ``<tool>-error/1``: ``schema``,
``code``, ``message``, ``hint``, ``details``, ``exit_code`` and ``command``. A
``validation_error`` that names its option adds ``errors``, one ``{pointer, type,
message}`` whose ``pointer`` is the option in the query or the body (``/query/<name>``,
``/body/<name>``). Nothing here imports Starlette.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Final, Literal

from szkarpawa._errors import BY_CODE
from szkarpawa._remote import for_client, log_failures
from szkarpawa.exceptions import error_document, error_schema

__all__ = [
    "PROBLEM_MEDIA_TYPE",
    "REGISTRY_PAGE",
    "Location",
    "from_document",
    "http_status",
    "language_of",
    "problem",
    "rest_problem",
]

PROBLEM_MEDIA_TYPE: Final = "application/problem+json"
REGISTRY_PAGE: Final = (
    "https://github.com/Daldek/Nogat/blob/main/standards/ERROR_REGISTRY.md"
)
"""The page of Nogat's error registry; ``#<code>`` is the entry of a code (ERR-4)."""

_LOG = logging.getLogger(__name__)

Lang = Literal["pl", "en"]
Location = Literal["query", "body"]


def language_of(header: str | None) -> Lang:
    """Return ``pl`` when ``Accept-Language`` prefers Polish, else ``en`` (AGI-6.4).

    The tag of the highest quality wins, the first of equals; any other language, no
    header and a malformed one are English (AGI-9.2).

    Parameters
    ----------
    header : str or None
        The value of ``Accept-Language``.

    Returns
    -------
    {"pl", "en"}
        The language of the titles.
    """
    best: tuple[float, str] | None = None
    for item in (header or "").split(","):
        tag, _, rest = item.strip().partition(";")
        weight = 1.0
        key, _, number = rest.strip().partition("=")
        if key.strip() == "q":
            try:
                weight = float(number)
            except ValueError:
                weight = 0.0
        if tag and weight > 0 and (best is None or weight > best[0]):
            best = (weight, tag.strip().lower())
    return "pl" if best is not None and best[1].split("-")[0] == "pl" else "en"


def http_status(code: str) -> int:
    """Return the HTTP status the registry gives ``code`` (503 when it gives none).

    ``cancelled`` and ``terminated`` have no status in the registry: a run the server
    stopped is unavailable, not a defect.

    Parameters
    ----------
    code : str
        A code of the registry.

    Returns
    -------
    int
        The status.
    """
    status = BY_CODE[code].http_status
    return 503 if status is None else status


def _pointer(location: Location, name: str) -> str:
    """Return the JSON Pointer (RFC 6901) of an option in the query or the body."""
    escaped = name.replace("~", "~0").replace("/", "~1")
    return f"/{location}/{escaped}"


def from_document(
    document: Mapping[str, Any],
    *,
    tool: str,
    instance: str,
    lang: Lang,
    location: Location = "body",
) -> dict[str, Any]:
    """Return the problem document of a ``<tool>-error/1`` document.

    Parameters
    ----------
    document : Mapping
        The error document (of :func:`~szkarpawa.error_document` or a worker).
    tool : str
        Name of the tool whose server answers (``schema`` of the problem).
    instance : str
        The path of the request.
    lang : {"pl", "en"}
        The language of ``title``.
    location : {"query", "body"}
        Where the options are, for the pointers of ``errors``.

    Returns
    -------
    dict
        ``type``, ``title``, ``status``, ``detail``, ``instance``, then the fields of
        ``<tool>-error/1``, and ``errors`` for a ``validation_error`` of one option.
    """
    code = str(document["code"])
    entry = BY_CODE[code]
    message = str(document.get("message") or entry.title)
    details = document.get("details")
    body: dict[str, Any] = {
        "type": f"{REGISTRY_PAGE}#{code}",
        "title": entry.title_pl if lang == "pl" else entry.title,
        "status": http_status(code),
        "detail": message,
        "instance": instance,
        "schema": error_schema(tool),
        "code": code,
        "message": message,
    }
    if document.get("hint"):
        body["hint"] = document["hint"]
    body["details"] = dict(details) if isinstance(details, Mapping) else {}
    body["exit_code"] = entry.exit_code
    if document.get("command"):
        body["command"] = document["command"]
    option = body["details"].get("option")
    if code == "validation_error" and isinstance(option, str) and option:
        body["errors"] = [
            {
                "pointer": _pointer(location, option),
                "type": str(body["details"].get("reason") or "invalid"),
                "message": message,
            }
        ]
    return body


def problem(
    error: BaseException,
    *,
    tool: str,
    instance: str,
    lang: Lang,
    command: str | None = None,
    location: Location = "body",
) -> dict[str, Any]:
    """Return the problem document of an exception.

    A :class:`~szkarpawa.SzkarpawaError` keeps its code, message, hint and details;
    any other exception is ``internal_error`` with a fixed message and an ``error_id``
    in ``details``, under which the log has the exception (:mod:`szkarpawa._remote`).

    Parameters
    ----------
    error : BaseException
        The exception.
    tool : str
        Name of the tool whose server answers.
    instance : str
        The path of the request.
    lang : {"pl", "en"}
        The language of ``title``.
    command : str, optional
        The catalog name of the command of the request.
    location : {"query", "body"}
        Where the options are, for the pointers of ``errors``.

    Returns
    -------
    dict
        The problem document (see :func:`from_document`).
    """
    with for_client() as failures:
        document = error_document(error, command, lang, tool=tool)
    log_failures(_LOG, instance, failures)
    return from_document(
        document, tool=tool, instance=instance, lang=lang, location=location
    )


def rest_problem(
    code: str,
    message: str,
    details: Mapping[str, Any],
    *,
    tool: str,
    instance: str,
    lang: Lang,
    hint: str | None = None,
    command: str | None = None,
) -> dict[str, Any]:
    """Return the problem document of a code raised by the server itself.

    For the codes no :class:`~szkarpawa.SzkarpawaError` carries (``unauthorized``,
    ``rate_limited``, ``method_not_allowed``) and the server's own refusals.

    Parameters
    ----------
    code : str
        A code of the registry.
    message : str
        The message (English).
    details : Mapping
        The details, with ``reason``.
    tool : str
        Name of the tool whose server answers.
    instance : str
        The path of the request.
    lang : {"pl", "en"}
        The language of ``title``.
    hint : str, optional
        What to do.
    command : str, optional
        The catalog name of the command of the request.

    Returns
    -------
    dict
        The problem document (see :func:`from_document`).
    """
    document: dict[str, Any] = {"code": code, "message": message, "details": details}
    if hint:
        document["hint"] = hint
    if command:
        document["command"] = command
    return from_document(document, tool=tool, instance=instance, lang=lang)
