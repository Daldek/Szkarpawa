"""``<tool> server``: the REST interface of a tool's command catalog (extra ``server``).

Nogat AGI §6, ECO-095. Every command of the tool with a route is served at
``/api/v1/<group>/<verb>`` and answers the ``<tool>-result/1`` envelope; errors are
``application/problem+json`` with the fields of ``<tool>-error/1``; ``GET
/api/v1/server`` is ``nogat-server/1``, ``GET /api/v1/openapi.json`` the OpenAPI 3.1
document, which ``GET /api/v1/docs/``, the kit's API page (AGI-6.12), draws for a
person, and the ``long`` commands also run as jobs, ``nogat-job/1``, at ``POST
/api/v1/jobs``. The server takes no file path (an option with a ``path_role`` is
``forbidden``: the inline forms carry the data) and writes no file; the commands whose
``rest.key`` is true need its run key in ``X-API-Key`` (:func:`~szkarpawa.api_key`).
``GET /health``, at the app's root, is the uptime check (AGI-6.11), without a key. A
tool's GUI is the same server with its page (:class:`Page`).

What every server of the ecosystem shares is Tuga's: the keys of the clients (a front
or another tool, AGI-6.13), the limits of each, the trusted proxy, the refusal of other
hosts and sites, ``/health``, ``nogat-server/1`` and the cache of providers' answers.
The server reads its keys and settings once, when it starts.

* :func:`serve` -- bind ``127.0.0.1`` and the setting ``port``, serve until Ctrl+C or
  ``SIGTERM``, with Nogat's logs in ``<state_dir>/<tool>/logs``;
* :func:`create_app` -- the ASGI app;
* :func:`url_of` and :func:`loopback` -- the address of a server, and whether a host
  is reachable from this computer only;
* the hooks of a tool's GUI (Nogat AGI-7.1): :class:`Page`, which ``create_app`` serves
  beside the API; :class:`ServerState`, the ``app.state.server`` of an app, whose
  ``runner.start()`` and ``close()`` a host that mounts the app calls; and the problem
  documents of the page's own routes: :func:`error_response` of an exception,
  :func:`problem` and :func:`rest_problem` (their bodies), :func:`problem_response`
  and :func:`language_of`.

The modules: ``_routes`` (the routes of the catalog), ``_problems`` (the problem
documents), ``_jobs`` (the jobs), ``_openapi`` (the OpenAPI document and what
``nogat-server/1`` says of the tool), ``_api_docs`` (the API page, Nogat's files
in ``nogat/``), ``_runner`` and ``_worker`` (warm worker processes, which import the
tool by its ``ref``), ``_app`` (the Starlette app) and
``_serving`` (uvicorn with Nogat's logs, :mod:`szkarpawa.nogat_logging`). Importing
this package imports neither Starlette nor uvicorn: the hooks are imported when they
are first used.
"""

from __future__ import annotations

import errno
import importlib
import ipaddress
import socket
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from szkarpawa._install import install_command
from szkarpawa.exceptions import (
    ConflictError,
    InvalidParameterError,
    MissingDependencyError,
)

if TYPE_CHECKING:
    from starlette.applications import Starlette

    from szkarpawa.nogat_logging import ServerLog
    from szkarpawa.server._app import Page, ServerState
    from szkarpawa.server._app import _error_response as error_response
    from szkarpawa.server._app import _problem_response as problem_response
    from szkarpawa.server._problems import language_of, problem, rest_problem
    from szkarpawa.tool import Tool

__all__ = [
    "DEFAULT_HOST",
    "INSTALL_HINT",
    "Page",
    "REQUIREMENTS",
    "ServerState",
    "create_app",
    "error_response",
    "language_of",
    "loopback",
    "problem",
    "problem_response",
    "require_server_extra",
    "rest_problem",
    "serve",
    "url_of",
]

DEFAULT_HOST: Final = "127.0.0.1"
"""The address the server listens on by default: this computer only (AGI-6.9)."""
REQUIREMENTS: Final = ("starlette>=1.10,<2", "uvicorn>=0.54,<1")
"""Requirements of the extra ``server``; ``pyproject.toml`` says the same."""
INSTALL_HINT: Final = install_command("server")
"""Command that installs the extra, as shown in the ``missing_dependency`` error."""
_HOOKS: Final[dict[str, tuple[str, str]]] = {
    "Page": ("szkarpawa.server._app", "Page"),
    "ServerState": ("szkarpawa.server._app", "ServerState"),
    "error_response": ("szkarpawa.server._app", "_error_response"),
    "problem_response": ("szkarpawa.server._app", "_problem_response"),
    "language_of": ("szkarpawa.server._problems", "language_of"),
    "problem": ("szkarpawa.server._problems", "problem"),
    "rest_problem": ("szkarpawa.server._problems", "rest_problem"),
}
"""The hooks of a GUI, each with its module and its name there."""
_MODULES: Final = ("starlette", "uvicorn")
_FRAMEWORK_LOGGER: Final = "szkarpawa"
"""The framework's logger, beside the tool's package's, that the CLI prints."""
_IN_USE = frozenset(
    code
    for code in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", None))
    if code is not None
)


def __getattr__(name: str) -> Any:
    """Import a hook when it is first used (the module docstring)."""
    try:
        module, attribute = _HOOKS[name]
    except KeyError:
        raise AttributeError(
            f"module 'szkarpawa.server' has no attribute {name!r}"
        ) from None
    require_server_extra()
    value = getattr(importlib.import_module(module), attribute)
    globals()[name] = value
    return value


def require_server_extra(extra: str = "server", hint: str | None = None) -> None:
    """Raise :class:`MissingDependencyError` unless Starlette and uvicorn import.

    Parameters
    ----------
    extra : str, optional
        The extra named in the error (a tool's own, such as ``gui``).
    hint : str, optional
        The command that installs it; :data:`INSTALL_HINT` by default.

    Raises
    ------
    MissingDependencyError
        If a package of the extra is missing; ``hint`` says how to install it.
    """
    for module in _MODULES:
        try:
            importlib.import_module(module)
        except ImportError as exc:
            raise MissingDependencyError(
                f"The server needs the '{extra}' extra ({', '.join(REQUIREMENTS)}): "
                f"cannot import {module!r} ({exc})",
                hint=INSTALL_HINT if hint is None else hint,
                details={"extra": extra, "module": module},
            ) from exc


def create_app(
    tool: Tool,
    *,
    workers: int = 2,
    run_timeout_s: float = 30.0,
    job_workers: int = 1,
    job_timeout_s: float = 600.0,
    job_keep_s: float = 3600.0,
    job_limit: int | None = None,
    request_limit: int | None = None,
    request_window: int | None = None,
    hosts: Sequence[str] = (),
    state_dir: Path | None = None,
    trusted_proxies: str | Sequence[str] | None = None,
    page: Page | None = None,
    log: ServerLog | None = None,
) -> Starlette:
    """Create the ASGI app of a tool's server.

    It reads the server's keys here, once: with a file of its clients' keys
    (``<TOOL>_FRONT_KEY``) every request but ``/health`` needs one of them.

    The worker processes start with the app's lifespan, or with the first run; they
    end with the lifespan, or when the interpreter exits. Each imports the tool by
    its ``ref``.

    Parameters
    ----------
    tool : Tool
        The tool whose catalog the server serves.
    workers : int, optional
        Worker processes of the requests' runs (at least 1).
    run_timeout_s : float, optional
        Longest run of a request [s]; a longer one ends ``cancelled`` (``timeout``).
    job_workers : int, optional
        Worker processes of the jobs (at least 1), apart from the requests'.
    job_timeout_s : float, optional
        Longest run of a job [s].
    job_keep_s : float, optional
        How long an ended job is kept [s] (then ``not_found``, ``job_expired``).
    job_limit : int, optional
        Most active jobs of one client, a key or without a key file an address;
        ``None`` (default) takes the setting ``job_limit``, as the next two.
    request_limit, request_window : int, optional
        Most requests of one client in a window of so many seconds; not of a server
        with a ``page``, which limits its visitors itself.
    hosts : sequence of str, optional
        Names or addresses the server answers for beside ``localhost``, the loopback
        addresses and the setting ``hosts``. A request without a client's key for
        another ``Host`` is refused (``403 forbidden``, ``invalid_host``). A server
        with a ``page`` also answers for the addresses of ``[nogat] gui``.
    state_dir : Path, optional
        The shared state directory: the ids and times of the active jobs go to
        ``<state_dir>/<tool>/jobs.json``, so that the next start keeps them
        ``interrupted``; ``None`` (default) keeps nothing on disk.
    trusted_proxies : str or sequence of str, optional
        The addresses and networks whose ``X-Forwarded-For`` and
        ``X-Forwarded-Proto`` are believed where the server has no file of clients'
        keys (AGI-6.9); ``None`` (default) reads ``FORWARDED_ALLOW_IPS``, else
        ``127.0.0.1``.
    page : Page, optional
        A GUI served beside the API: its routes, its middleware and its address and
        regulamin in ``nogat-server/1``.
    log : ServerLog, optional
        Nogat's logs: with it the app's outermost middleware is the access log
        (DEV-12.4 to DEV-12.9).

    Returns
    -------
    starlette.applications.Starlette
        The app; ``app.state.server`` is its :class:`ServerState`.

    Raises
    ------
    MissingDependencyError
        If the ``server`` extra (Starlette, uvicorn) is not installed.
    InvalidParameterError
        If a count is below 1 or a time is not positive.
    SzkarpawaError
        If a key cannot be read (:func:`~szkarpawa.credential`), or a host is no name
        or a trusted proxy no address (``validation_error``).
    """
    from szkarpawa._settings import (
        api_key,
        gui_addresses,
        resolve_setting,
        tuga_errors,
    )

    def setting(key: str) -> str:
        return resolve_setting(key, tool=tool.name).value

    if job_limit is None:
        job_limit = int(setting("job_limit"))
    if request_limit is None:
        request_limit = int(setting("request_limit"))
    if request_window is None:
        request_window = int(setting("request_window"))
    for name, count in (
        ("workers", workers),
        ("job_workers", job_workers),
        ("job_limit", job_limit),
        ("request_limit", request_limit),
        ("request_window", request_window),
    ):
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise InvalidParameterError(
                f"{name} must be an integer >= 1, got {count!r}",
                details={"option": name, "reason": "minimum", "minimum": 1},
            )
    for name, seconds in (
        ("run_timeout_s", run_timeout_s),
        ("job_timeout_s", job_timeout_s),
        ("job_keep_s", job_keep_s),
    ):
        if not seconds > 0:
            raise InvalidParameterError(
                f"{name} must be > 0, got {seconds!r}",
                details={
                    "option": name,
                    "reason": "exclusive_minimum",
                    "exclusive_minimum": 0,
                },
            )
    require_server_extra()
    from tuga import client_keys

    from szkarpawa.server._app import build_app

    with tuga_errors():
        clients = client_keys(tool.name)
    answered = [*filter(None, setting("hosts").split(",")), *hosts]
    if page is not None:  # an entry may be a path of the same origin
        addresses = (gui_addresses() or {}).values()
        answered.extend(address for address in addresses if "://" in address)
    return build_app(
        tool,
        workers=workers,
        run_timeout_s=run_timeout_s,
        job_workers=job_workers,
        job_timeout_s=job_timeout_s,
        job_keep_s=job_keep_s,
        clients=clients,
        run_key=api_key(tool.name),
        hosts=answered,
        request_limit=request_limit,
        request_window=request_window,
        job_limit=job_limit,
        jobs_file=None
        if state_dir is None
        else Path(state_dir) / tool.name / "jobs.json",
        trusted_proxies=trusted_proxies,
        page=page,
        log=log,
    )


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def url_of(host: str, port: int) -> str:
    """Return the address of the server, ``http://<host>:<port>/``.

    Parameters
    ----------
    host : str
        Host name or address; an IPv6 address is put in brackets.
    port : int
        TCP port.

    Returns
    -------
    str
        The URL.
    """
    shown = f"[{host}]" if ":" in host else host
    return f"http://{shown}:{port}/"


def loopback(host: str) -> bool:
    """Tell whether ``host`` is reachable from this computer only.

    A server on any other address has no sign-in to protect it: its command line
    warns with the notice ``exposed_without_auth``.

    Parameters
    ----------
    host : str
        Host name or address.

    Returns
    -------
    bool
        True for ``localhost`` and the loopback addresses (``127.0.0.0/8``,
        ``::1``).
    """
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _every_address(host: str) -> bool:
    """Tell whether ``host`` stands for all addresses, so for no name of the server."""
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return not host


def bind(host: str, port: int) -> socket.socket:
    """Return a listening socket bound to ``host:port`` (port 0: a free one).

    Parameters
    ----------
    host : str
        Host name or address.
    port : int
        TCP port.

    Returns
    -------
    socket.socket
        The socket, listening.

    Raises
    ------
    InvalidParameterError
        If ``host`` cannot be resolved (``details.reason`` ``invalid_host``).
    ConflictError
        If the port is in use (``details.reason`` ``port_in_use``).
    """
    try:
        family, kind, proto, _, address = socket.getaddrinfo(
            host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE
        )[0]
    except socket.gaierror as exc:
        raise InvalidParameterError(
            f"Option 'host': cannot resolve {host!r} ({exc})",
            details={"option": "host", "reason": "invalid_host", "value": host},
        ) from exc
    listener = socket.socket(family, kind, proto)
    try:
        if sys.platform != "win32":  # on Windows the option would share the port
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(address)
        listener.listen()
    except OSError as exc:
        listener.close()
        if exc.errno in _IN_USE:
            raise ConflictError(
                f"Port {port} of {host} is in use",
                details={"reason": "port_in_use", "host": host, "port": port},
                hint="Stop the program that uses it or choose another with --port.",
            ) from exc
        raise
    return listener


def serve(
    tool: Tool,
    *,
    host: str = DEFAULT_HOST,
    port: int | None = None,
    open_browser: bool = False,
    make_app: Callable[[ServerLog, Path], Starlette] | None = None,
    warnings: Sequence[tuple[str, str]] = (),
    extra: str = "server",
    hint: str | None = None,
) -> dict[str, Any]:
    """Serve a tool's catalog until Ctrl+C or ``SIGTERM``.

    It keeps Nogat's logs (DEV-12.4 to DEV-12.9) in ``<state_dir>/<tool>/logs``
    (``state_dir`` of the tool's settings); its record ``start`` on standard error
    names the address once it listens. While it serves, the handlers of the tool's
    package logger and of ``szkarpawa`` (the command line's on standard error) are
    set aside: their records go to the application log (DEV-12.7).

    Parameters
    ----------
    tool : Tool
        The tool whose catalog the server serves.
    host : str, optional
        Address to listen on (``127.0.0.1``: this computer only), which the server
        answers for. Of all addresses (``0.0.0.0``) it answers for those the setting
        ``hosts`` names.
    port : int, optional
        TCP port (``0`` takes a free one; the record ``start`` names it); ``None``
        (default) takes the setting ``port``, whose default the tool declares.
    open_browser : bool, optional
        Open the address in the default browser once the server listens.
    make_app : callable, optional
        ``(log, state_dir) -> app``; :func:`create_app` of the tool with the log, the
        state directory and the address by default (a tool's GUI gives its own).
    warnings : sequence of (str, str), optional
        ``(event, message)`` warnings of the caller, written as app records of the
        log once it has started, never on standard error (Nogat DEV-12.7).
    extra, hint : str, optional
        The extra and its install command named when Starlette or uvicorn is
        missing.

    Returns
    -------
    dict
        ``url``, ``started_at`` and ``stopped_at`` (UTC, ISO 8601).

    Raises
    ------
    MissingDependencyError
        If the extra (Starlette, uvicorn) is not installed.
    ConflictError
        If the port is in use (``details.reason`` ``port_in_use``).
    InvalidParameterError
        If ``host`` cannot be resolved (``details.reason`` ``invalid_host``), or
        ``port`` is ``None`` and neither a setting nor the tool gives one
        (``no_default_port``).
    SzkarpawaError
        As :func:`create_app` raises it.
    """
    from szkarpawa._settings import resolve_setting, server_port

    require_server_extra(extra, hint)
    from szkarpawa.nogat_logging import ServerLog
    from szkarpawa.server._serving import run

    state_dir = Path(resolve_setting("state_dir", tool=tool.name).value)
    log = ServerLog(tool.name, tool.version, state_dir / tool.name / "logs")

    if port is None:
        port = server_port(tool)
    listener = bind(host, port)
    url = url_of(host, listener.getsockname()[1])

    def default(log: ServerLog, state: Path) -> Starlette:
        hosts = () if _every_address(host) else (url,)
        return create_app(tool, log=log, state_dir=state, hosts=hosts)

    build = make_app or default
    try:
        started_at = _now()
        run(
            lambda: build(log, state_dir),
            listener,
            url=url,
            open_browser=open_browser,
            log=log,
            loggers=(tool.package, _FRAMEWORK_LOGGER),
            warnings=warnings,
        )
    finally:
        listener.close()
    return {"url": url, "started_at": started_at, "stopped_at": _now()}
