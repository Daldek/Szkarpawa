"""Progress of a long call, for whoever runs it (the server's worker).

A long operation tells how far it is with :func:`report` (``commands batch`` after
each of its calls); a runner that wants to know installs a callback for the duration
of the call with :func:`reporting`. The callback lives in a
:class:`contextvars.ContextVar`, so calls running at the same time in other threads or
tasks see their own. Without a callback :func:`report` does nothing, and a callback
that fails never stops the operation.
"""

from __future__ import annotations

import contextvars
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager

__all__ = ["ProgressCallback", "report", "reporting"]

_LOG = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int | None], None]
"""Receives the units done and their total (``None`` when unknown)."""

_CALLBACK: contextvars.ContextVar[ProgressCallback | None] = contextvars.ContextVar(
    "nogat_core_progress", default=None
)


def report(done: int, total: int | None = None) -> None:
    """Tell the callback of the running call how far it is; nothing without one.

    Parameters
    ----------
    done : int
        Units of work done so far (e.g. calls of a batch).
    total : int or None, optional
        Units of the whole call, ``None`` when unknown.

    Notes
    -----
    An exception of the callback is logged and swallowed: progress is a courtesy to
    the runner, never a reason for the computation to fail.
    """
    callback = _CALLBACK.get()
    if callback is None:
        return
    try:
        callback(done, total)
    except Exception:
        _LOG.warning("The progress callback failed", exc_info=True)


@contextmanager
def reporting(callback: ProgressCallback | None) -> Iterator[None]:
    """Send the progress of the calls run inside the block to ``callback``.

    Parameters
    ----------
    callback : callable or None
        Called as ``callback(done, total)`` by :func:`report`; ``None`` silences the
        progress inside the block.

    Yields
    ------
    None
        The previous callback is restored when the block ends.
    """
    token = _CALLBACK.set(callback)
    try:
        yield
    finally:
        _CALLBACK.reset(token)
