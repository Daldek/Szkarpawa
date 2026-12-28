"""What a client of a server learns of a failure: an id and no path of the server.

The command line and the MCP server over stdio run for the person at the computer, so
their error documents keep the text of an unexpected exception and whole paths. A
server's client is somebody else. Within :func:`for_client`,
:func:`szkarpawa.error_document` gives a defect (``internal_error``, and any exception
that is no :class:`~szkarpawa.SzkarpawaError`) one fixed sentence and an ``error_id``,
and keeps its traceback as a :class:`Failure` for the server's log
(:func:`log_failures`); every other error keeps its text and hint, without the
directories of the server. The id is of the failure, never the ``request_id`` of the
logs, which no client learns (Nogat DEV-12.4).
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import traceback
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Final

__all__ = [
    "UNEXPECTED",
    "Client",
    "Failure",
    "current_client",
    "for_client",
    "log_failures",
]

UNEXPECTED: Final = "The server failed unexpectedly"
"""The message of every defect a client is told of."""


@dataclass(frozen=True)
class Failure:
    """An unexpected failure as the server's log gets it.

    Attributes
    ----------
    error_id : str
        What the client was given: 16 hexadecimal digits.
    report : str
        The traceback with the text of the exception and of its causes.
    """

    error_id: str
    report: str


@dataclass(frozen=True)
class Client:
    """Whom the error documents of a context are for (see :func:`for_client`)."""

    directories: Callable[[], Iterable[str]] = tuple
    failures: list[Failure] = field(default_factory=list)

    def unexpected(self, exc: BaseException) -> tuple[str, str, dict[str, Any]]:
        """Keep the failure; return the message, hint and details its client gets."""
        error_id = os.urandom(8).hex()
        report = "".join(traceback.format_exception(exc)).rstrip()
        # a path may hold bytes that are no UTF-8, which no log could write
        printable = report.encode("utf-8", "backslashreplace").decode("utf-8")
        self.failures.append(Failure(error_id, printable))
        hint = (
            f"Report it to the operator of the server with the error_id {error_id}, "
            "under which its log has the cause."
        )
        return UNEXPECTED, hint, {"reason": "unexpected_error", "error_id": error_id}

    def without_directories(self, document: dict[str, Any]) -> dict[str, Any]:
        """Return an error document with the paths of the server relative.

        A path inside one of the directories loses it, the directory itself becomes
        ``.``; an absolute ``details.path`` outside them all keeps its file name.
        """
        # a file system's root and an empty name are no directory to hide
        named = set(filter(None, (d.rstrip(os.sep) for d in self.directories())))
        path = document["details"].get("path")
        if (
            isinstance(path, str)
            and os.path.isabs(path)
            and not any(path == d or path.startswith(d + os.sep) for d in named)
            and (parent := os.path.dirname(path).rstrip(os.sep))
        ):
            named.add(parent)
        if not named:
            return document
        longest = sorted(named, key=lambda item: (-len(item), item))
        separator = re.escape(os.sep)
        hidden = re.compile(
            rf"(?<![\w.-])(?:{'|'.join(map(re.escape, longest))})"
            rf"(?:(?P<inside>{separator}(?=[^\s'\"]))|(?![\w-]|\.\w))"
        )

        def rewrite(value: Any) -> Any:
            if isinstance(value, str):
                shown = hidden.sub(lambda m: "" if m["inside"] else ".", value)
                begins = hidden.match(value)
                is_path = begins is not None and begins["inside"]
                return shown.replace(os.sep, "/") if is_path else shown
            if isinstance(value, Mapping):
                return {key: rewrite(item) for key, item in value.items()}
            if isinstance(value, list):
                return [rewrite(item) for item in value]
            return value

        return {key: rewrite(value) for key, value in document.items()}


_CLIENT: ContextVar[Client | None] = ContextVar("szkarpawa_client", default=None)


def current_client() -> Client | None:
    """Return whom the error documents are for; ``None``: the person at the computer."""
    return _CLIENT.get()


@contextlib.contextmanager
def for_client(
    directories: Callable[[], Iterable[str]] = tuple,
) -> Iterator[list[Failure]]:
    """Describe the errors of the context for a client of a server.

    Parameters
    ----------
    directories : callable, optional
        Returns the absolute directories of the server that no error may name; called
        when there is an error.

    Yields
    ------
    list of Failure
        The unexpected failures described in the context, for :func:`log_failures`.
    """
    client = Client(directories)
    token = _CLIENT.set(client)
    try:
        yield client.failures
    finally:
        _CLIENT.reset(token)


def log_failures(
    logger: logging.Logger, where: str, failures: Iterable[Failure]
) -> None:
    """Write unexpected failures to the server's log, each under its ``error_id``.

    Parameters
    ----------
    logger : logging.Logger
        The logger of the caller.
    where : str
        What failed: the command or the path of the request.
    failures : iterable of Failure
        The failures.
    """
    for failure in failures:
        logger.error(
            "The server failed on %s (error_id %s)\n%s",
            where,
            failure.error_id,
            failure.report,
        )
