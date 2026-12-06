"""uvicorn for :func:`nogat_core.server.serve` (imported with the ``server`` extra).

The server keeps Nogat's logs (DEV-12.4 to DEV-12.9) through
:class:`~nogat_core.nogat_logging.ServerLog`: the access log of the app's
:class:`~nogat_core.nogat_logging.AccessLog`, the application log and the lifecycle
records in ``<state_dir>/<tool>/logs/<kind>-YYYY-MM-DD.jsonl``, deleted after 14 days
by the server itself; standard error gets only the lifecycle records and the errors
reduced to their type. uvicorn runs with ``log_config=None`` and ``access_log=False``
(its access line names the client), and while the server runs the command line's own
handlers of the tool's loggers (its package's and ``nogat_core``) are set aside, so the
log reaches standard error only as those records. What is logged before the log starts
(the caller's warnings and those of building the app) is held and written as app
records once it has started (DEV-12.7). Behind a proxy the app itself takes the
client's address from ``X-Forwarded-For`` only when the connection comes from a
trusted proxy (``FORWARDED_ALLOW_IPS``, ``127.0.0.1`` by default: a proxy on the same
machine, such as ``cloudflared``; :mod:`nogat_core.server._app`), so uvicorn's own
proxy headers are off; no log holds the address.
"""

from __future__ import annotations

import contextlib
import logging
import signal
import socket
import sys
import threading
import webbrowser
from collections.abc import Callable, Iterator, Sequence

import uvicorn
from starlette.applications import Starlette

from nogat_core.nogat_logging import ServerLog

__all__ = ["run"]

_GRACE_S = 5
"""How long open requests may take to end at a stop [s]."""
_LOG = logging.getLogger(__name__)


class _Server(uvicorn.Server):
    """uvicorn's server that opens the browser and stops quietly on a signal.

    uvicorn re-raises a captured ``SIGINT`` or ``SIGTERM`` after its graceful stop;
    this server does not, so :func:`run` returns and the command exits with 0.
    """

    def __init__(self, config: uvicorn.Config, *, url: str, open_browser: bool) -> None:
        super().__init__(config)
        self._url = url
        self._open_browser = open_browser

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        """Stop gracefully on ``SIGINT``/``SIGTERM`` (twice ``SIGINT``: at once)."""
        if threading.current_thread() is not threading.main_thread():
            yield
            return
        handled = [signal.SIGINT, signal.SIGTERM]
        if sys.platform == "win32":
            handled.append(signal.SIGBREAK)
        previous = {
            number: signal.signal(number, self.handle_exit) for number in handled
        }
        try:
            yield
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        """Start, then open the browser."""
        await super().startup(sockets=sockets)
        if self.should_exit:
            return
        if self._open_browser:
            threading.Thread(
                target=webbrowser.open, args=(self._url,), daemon=True
            ).start()


@contextlib.contextmanager
def _without_handlers(names: Sequence[str]) -> Iterator[None]:
    """Set aside the handlers of the loggers ``names`` (the CLI's) while serving.

    Their records still reach the server's application log through the root logger;
    a handler of their own would print them on standard error beside the records of
    Nogat DEV-12.7.
    """
    removed: list[tuple[logging.Logger, logging.Handler]] = []
    for name in dict.fromkeys(names):
        logger = logging.getLogger(name)
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            removed.append((logger, handler))
    try:
        yield
    finally:
        for logger, handler in removed:
            logger.addHandler(handler)


class _Holder(logging.Handler):
    """Keeps the records of ``warning`` and above until the server's log starts."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        """Keep the record."""
        self.records.append(record)


@contextlib.contextmanager
def _held(holder: _Holder) -> Iterator[None]:
    """Hold what reaches the root logger, Python's warnings too, in ``holder``."""
    root = logging.getLogger()
    root.addHandler(holder)
    logging.captureWarnings(True)
    try:
        yield
    finally:
        logging.captureWarnings(False)
        root.removeHandler(holder)


def run(
    make_app: Callable[[], Starlette],
    listener: socket.socket,
    *,
    url: str,
    open_browser: bool,
    log: ServerLog,
    loggers: Sequence[str] = (),
    warnings: Sequence[tuple[str, str]] = (),
) -> None:
    """Serve the app of ``make_app`` on the bound ``listener`` until a signal stops it.

    ``log`` starts before uvicorn, with the settings ``url`` and ``public`` in its
    record ``start``, and stops after it; the listener already listens, so a client
    that reads the record may connect at once. ``warnings`` (``(event, message)``
    pairs) and what is logged while ``make_app`` builds the app are written as app
    records once ``log`` has started, never printed on standard error (Nogat
    DEV-12.7); when the app cannot be built, no log starts and the CLI's handlers
    get them with the error.

    Parameters
    ----------
    make_app : callable
        Builds the app.
    listener : socket.socket
        The bound, listening socket.
    url : str
        The address the server answers at.
    open_browser : bool
        Open ``url`` in the default browser once the server listens.
    log : ServerLog
        Nogat's logs of the server.
    loggers : sequence of str, optional
        The loggers whose own handlers (the command line's on standard error) are set
        aside while the app is built and served.
    warnings : sequence of (str, str), optional
        The caller's warnings, ``(event, message)``.
    """
    holder = _Holder()
    try:
        with _without_handlers(loggers), _held(holder):
            for event, message in warnings:
                _LOG.warning("%s", message, extra={"event": event})
            app = make_app()
    except BaseException:
        for record in holder.records:
            logging.getLogger(record.name).handle(record)
        raise
    config = uvicorn.Config(
        app,
        log_config=None,
        access_log=False,
        proxy_headers=False,
        lifespan="on",
        timeout_graceful_shutdown=_GRACE_S,
    )
    public = bool(getattr(app.state, "public", False))
    with _without_handlers(loggers):
        log.start({"url": url, "public": public})
        try:
            root = logging.getLogger()
            for record in holder.records:
                root.handle(record)
            server = _Server(config, url=url, open_browser=open_browser)
            server.run(sockets=[listener])
        finally:
            log.stop()
