"""The Starlette application of a tool's server (AGI §6).

:func:`build_app` serves, at its root, ``GET`` and ``HEAD /health``, the uptime check
of Nogat AGI-6.11 (standard 1.11): ``{"status": "ok", "app": <tool>, "version": <its
version>}``, ``no-store``, without a key, from memory (it reads no data and calls no
provider); mounted under a prefix it is ``<prefix>/health``. Under ``/api/v1`` it
serves:

* ``GET /server``, ``nogat-server/1`` (AGI-6.7), and ``GET /openapi.json`` (AGI-6.2);
* ``GET /docs/``, the kit's API page that draws ``openapi.json`` (AGI-6.12,
  :mod:`szkarpawa.server._api_docs`), with its two files beside it, and ``308`` from
  ``/docs`` to it, without a key;
* the route of every command whose catalog entry has a ``rest``
  (:mod:`szkarpawa.server._routes`): a ``GET`` reads its options from the query, a
  ``POST`` from a JSON object of at most :data:`BODY_MAX_BYTES` (``?check=true`` plans
  a command that is its own ``check``). The answer is the ``<tool>-result/1``
  envelope, as ``<tool> <group> <verb> --json`` prints it, ``Content-Language: en``
  (AGI-9.2). A command whose ``rest.key`` is true needs the server's key in
  ``X-API-Key``, compared in constant time (``401 unauthorized`` without it, AGI-6.8);
  an option with a ``path_role`` is ``403 forbidden``; a command the server does not
  serve answers ``403 forbidden`` (``not_served``) at its path;
* the jobs (``nogat-job/1``, AGI-6.10, :mod:`szkarpawa.server._jobs`): ``POST /jobs``
  with ``{"command", "options"}`` of a ``long`` command answers ``202``, ``Location:
  jobs/<id>`` and the job; ``GET /jobs/<id>``, ``GET /jobs/<id>/result`` (``409
  conflict``, ``job_running``, before it ends) and ``POST /jobs/<id>/cancel``.

The runs go to warm worker processes (:mod:`szkarpawa.server._runner`): the requests'
runs to ``workers`` of them, each within ``run_timeout_s`` (a longer run ends
``cancelled`` with the notice ``timeout``), the jobs to ``job_workers`` of their own,
each within ``job_timeout_s``, so a long job never holds the requests' workers. A run
whose client goes away while it is queued is dropped. A command that uses the network
(``network`` in the catalog) answers from the server's cache of a day
(:mod:`szkarpawa.server._cache`).

Every error is ``application/problem+json`` with the fields of ``<tool>-error/1``
(:mod:`szkarpawa.server._problems`), its ``title`` in the language of
``Accept-Language``: ``404 not_found`` for a path under ``/api/v1`` that is no route,
``405 method_not_allowed`` with ``Allow`` for another method. A ``GET`` answer of a
read-only command that uses no network is ``public`` for :data:`MAX_AGE_S` with an
``ETag`` (``304`` to ``If-None-Match``); one from the provider's cache is ``public``
for the cache's remaining life; every other answer is ``no-store`` (AGI-6.8). The
client's address is the connection's, or the right-most address of
``X-Forwarded-For`` that is no trusted proxy (AGI-6.9: ``trusted_proxies``, by default
``FORWARDED_ALLOW_IPS``, else ``127.0.0.1``), which also gives the scheme from
``X-Forwarded-Proto``. Links and ``Location`` are relative.

A :class:`Page` (a tool's GUI) adds a GUI: its routes after the API's, its middleware,
its address and regulamin in ``nogat-server/1``, the quiet paths of the access log and
a callback of each computation answered with the command's name (its daily totals).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import json
import logging
import os
import secrets
import shutil
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from concurrent.futures import Future
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import anyio
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import BaseRoute, Match, Route
from starlette.types import Receive
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from szkarpawa._settings import api_key, api_key_names
from szkarpawa.catalog.spec import API_BASE, Command
from szkarpawa.exceptions import InvalidParameterError, NotFoundError, SzkarpawaError
from szkarpawa.nogat_logging import AccessLog, ServerLog
from szkarpawa.server._api_docs import api_docs_routes
from szkarpawa.server._cache import ProviderCache, cache_key
from szkarpawa.server._jobs import JobLimitError, JobStore, ServerJob
from szkarpawa.server._openapi import (
    API_KEY_HEADER,
    JOBS_PATH,
    OPENAPI_PATH,
    SERVER_PATH,
    openapi_document,
    server_document,
)
from szkarpawa.server._problems import (
    PROBLEM_MEDIA_TYPE,
    Location,
    from_document,
    language_of,
    problem,
    rest_problem,
)
from szkarpawa.server._routes import (
    Served,
    not_served,
    not_served_error,
    query_options,
    refuse_paths,
    served_commands,
)
from szkarpawa.server._runner import Job, Outcome, Runner

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "BODY_MAX_BYTES",
    "HEALTH_PATH",
    "JOB_KEEP_S",
    "JOB_TIMEOUT_S",
    "MAX_AGE_S",
    "Page",
    "ServerState",
    "build_app",
]

MIB: Final = 1 << 20
BODY_MAX_BYTES: Final = 20 * MIB
"""The largest body of a request [B]: a long series inline, a network, a batch."""
MAX_AGE_S: Final = 3600
"""``max-age`` of a ``GET`` answer of a read-only command without network [s]."""
JOB_TIMEOUT_S: Final = 600.0
"""The longest run of a job [s] by default."""
JOB_KEEP_S: Final = 3600.0
"""How long an ended job is kept [s] by default (AGI-6.10: at least an hour)."""
TRUSTED_PROXIES: Final = "FORWARDED_ALLOW_IPS"
"""The variable of the trusted proxies (uvicorn's), ``127.0.0.1`` without it."""
HEALTH_PATH: Final = "/health"
"""The uptime check at the app's root (Nogat AGI-6.11), outside the API."""

_JSON: Final = "application/json"
_ALL_METHODS: Final = ("GET", "POST", "PUT", "PATCH", "DELETE")
_TRUE: Final = frozenset({"true", "1"})
_FALSE: Final = frozenset({"false", "0"})
_JOB_FIELDS: Final = frozenset({"command", "options"})
_NO_STORE: Final = "no-store"
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Page:
    """A GUI the server serves beside the API (a tool's web page).

    Attributes
    ----------
    routes : sequence of BaseRoute
        Its routes, after those of the API (its files last) and after
        :data:`HEALTH_PATH`, which the server answers itself.
    middleware : sequence of Middleware
        Its middleware, inside the trusted proxies' and the access log.
    gui : str
        Its address relative to ``/api/v1/server`` (``../../``, the app's root),
        ``gui`` of ``nogat-server/1``.
    terms : Mapping of str to str, optional
        ``{url, version}`` of its regulamin, ``terms`` of ``nogat-server/1``, the
        address relative to ``/api/v1/server`` too.
    computed : callable, optional
        Called with the command's name once per computation answered ``ok`` (not a
        plan): a daily total.
    lifespan : callable, optional
        ``() -> async context manager`` entered with the server's lifespan once its
        workers have started; it ends after they have stopped.
    public : bool
        The GUI is public (``[nogat.operator]``); the start record says so.
    state : object, optional
        The GUI's own state, ``app.state.gui``.
    quiet : str, optional
        A regular expression of the paths whose answers below 400 the access log
        leaves out (Nogat DEV-12.5): its static content.
    """

    routes: Sequence[BaseRoute]
    middleware: Sequence[Middleware] = ()
    gui: str = "../../"
    terms: Mapping[str, str] | None = None
    computed: Callable[[str], None] | None = None
    lifespan: Callable[[], AbstractAsyncContextManager[None]] | None = None
    public: bool = False
    state: Any = None
    quiet: str | None = None


@dataclass
class ServerState:
    """The state of one server: its tool, workers, jobs, cache and settings."""

    tool: Tool
    runner: Runner
    job_runner: Runner
    jobs: JobStore
    cache: ProviderCache
    root: Path
    body_max_bytes: int
    job_timeout_s: float
    key: Callable[[], str | None]
    page: Page | None = None
    started: float = field(default_factory=time.monotonic)

    def close(self) -> None:
        """Stop the workers (queued and running jobs end ``interrupted``)."""
        self.runner.close()
        self.job_runner.close()
        shutil.rmtree(self.root, ignore_errors=True)


class _Unauthorized(Exception):
    """A keyed route without the right key (``401 unauthorized``)."""

    def __init__(self, reason: str, message: str, hint: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.hint = hint


def _encoded(document: Any) -> bytes:
    """Return a document as compact UTF-8 JSON, the form of every answer."""
    return json.dumps(
        document, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _client(request: Request) -> str:
    """Return the address of the client (the proxy headers already applied)."""
    return request.client.host if request.client is not None else "unknown"


def _problem_response(
    body: Mapping[str, Any],
    lang: str,
    headers: Mapping[str, str] | None = None,
) -> Response:
    """Return the ``application/problem+json`` answer of a problem document."""
    sent = {
        "Content-Language": lang,
        "Vary": "Accept-Language",
        "Cache-Control": _NO_STORE,
        **(headers or {}),
    }
    return Response(
        _encoded(body),
        status_code=int(body["status"]),
        media_type=PROBLEM_MEDIA_TYPE,
        headers=sent,
    )


def _error_response(
    error: BaseException,
    request: Request,
    *,
    tool: str,
    command: str | None = None,
    location: Location = "body",
) -> Response:
    """Return the ``application/problem+json`` answer of an exception.

    ``tool`` is the name of the tool whose server answers (``<tool>-error/1``).
    """
    lang = language_of(request.headers.get("accept-language"))
    path = request.url.path
    if isinstance(error, _Unauthorized):
        body = rest_problem(
            "unauthorized",
            error.message,
            {"reason": error.reason},
            tool=tool,
            instance=path,
            lang=lang,
            hint=error.hint,
            command=command,
        )
        return _problem_response(body, lang, {"WWW-Authenticate": API_KEY_HEADER})
    if isinstance(error, JobLimitError):
        body = rest_problem(
            "rate_limited",
            str(error),
            {"reason": "job_limit", "limit": error.limit},
            tool=tool,
            instance=path,
            lang=lang,
            hint=f"Wait until a job ends, or cancel one; try again in "
            f"{error.retry_after_s} s.",
            command=command,
        )
        return _problem_response(body, lang, {"Retry-After": str(error.retry_after_s)})
    if not isinstance(error, SzkarpawaError | OSError):
        _LOG.error("The server failed on %s", path, exc_info=error)
    body = problem(
        error, tool=tool, instance=path, lang=lang, command=command, location=location
    )
    return _problem_response(body, lang)


def _outcome_response(
    outcome: Outcome,
    request: Request,
    *,
    tool: str,
    location: Location,
    cache_control: str = _NO_STORE,
    extra: Mapping[str, str] | None = None,
) -> Response:
    """Return the answer of an outcome: the envelope, or the problem of its error."""
    if outcome.error:
        lang = language_of(request.headers.get("accept-language"))
        body = from_document(
            outcome.document,
            tool=tool,
            instance=request.url.path,
            lang=lang,
            location=location,
        )
        return _problem_response(body, lang)
    payload = _encoded(outcome.document)
    headers = {
        "Content-Language": "en",
        "Cache-Control": cache_control,
        **(extra or {}),
    }
    if cache_control.startswith("public"):
        tag = '"' + hashlib.sha256(payload).hexdigest()[:32] + '"'
        headers["ETag"] = tag
        wanted = request.headers.get("if-none-match", "")
        if tag in [item.strip() for item in wanted.split(",")] or wanted == "*":
            return Response(status_code=304, headers=headers)
    return Response(payload, media_type=_JSON, headers=headers)


async def _disconnected(receive: Receive) -> None:
    """Return when the client has gone away."""
    while (await receive())["type"] != "http.disconnect":
        pass


async def _waited(request: Request, future: Future[Outcome]) -> Outcome | None:
    """Wait for a run; drop it (``None``) if the client goes away while it waits."""
    result = asyncio.wrap_future(future)
    gone = asyncio.ensure_future(_disconnected(request.receive))
    try:
        await asyncio.wait((result, gone), return_when=asyncio.FIRST_COMPLETED)
    finally:
        gone.cancel()
        if not result.done():
            result.cancel()  # a queued run is dropped; a running one finishes unseen
    if result.cancelled():
        return None
    return result.result()


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


class _Server:
    """The handlers of one app over its :class:`ServerState`."""

    def __init__(self, state: ServerState) -> None:
        self.state = state
        self.tool = state.tool

    def error(
        self,
        error: BaseException,
        request: Request,
        *,
        command: str | None = None,
        location: Location = "body",
    ) -> Response:
        """Return the problem answer of an exception (:func:`_error_response`)."""
        return _error_response(
            error, request, tool=self.tool.name, command=command, location=location
        )

    # --- the parts of a request -------------------------------------------------

    def require_key(self, request: Request, keyed: bool) -> None:
        """Refuse a keyed route without the server's key (AGI-6.8).

        The key is read on every request (a rotated key file applies at once) and
        compared in constant time with the bytes of ``X-API-Key``.
        """
        if not keyed:
            return
        expected = self.state.key()
        if expected is None:
            variable, file_variable = api_key_names(self.tool.name)
            raise _Unauthorized(
                "api_key_not_configured",
                "No key is set on the server: it refuses the commands it keeps for "
                "its operator",
                f"Start the server with {variable} or {file_variable}.",
            )
        supplied = request.headers.get(API_KEY_HEADER.lower())
        if not supplied:
            raise _Unauthorized(
                "api_key_missing",
                "The server's key is missing",
                f"Send it in the {API_KEY_HEADER} header.",
            )
        # Starlette decodes a header as Latin-1: these are the bytes the client sent
        if not secrets.compare_digest(
            supplied.encode("latin-1"), expected.encode("utf-8")
        ):
            raise _Unauthorized(
                "api_key_invalid",
                "The server's key is invalid",
                f"Send the configured key in the {API_KEY_HEADER} header.",
            )

    async def body(self, request: Request) -> dict[str, Any]:
        """Return the JSON object of the body (an empty body: no options).

        Raises
        ------
        InvalidParameterError
            A body larger than the limit (``too_large``), no JSON (``invalid_json``)
            or JSON that is no object (``type``).
        """
        limit = self.state.body_max_bytes
        declared = request.headers.get("content-length", "")
        too_large = InvalidParameterError(
            f"The request is larger than {limit} bytes",
            details={"reason": "too_large", "limit_bytes": limit},
        )
        if declared.isdigit() and int(declared) > limit:
            raise too_large
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise too_large
            chunks.append(chunk)
        data = b"".join(chunks)
        if not data.strip():
            return {}

        def parse() -> Any:
            return json.loads(data, parse_constant=_reject_constant)

        try:
            value = await anyio.to_thread.run_sync(parse)
        except (ValueError, RecursionError) as exc:
            raise InvalidParameterError(
                f"The body is not valid JSON: {exc}", details={"reason": "invalid_json"}
            ) from exc
        if not isinstance(value, dict):
            raise InvalidParameterError(
                "The body must be a JSON object of the options",
                details={"reason": "type", "expected": "object"},
            )
        return value

    @staticmethod
    def check_of(request: Request, command: Command) -> bool:
        """Return ``check`` of the query of a ``POST``, its only parameter."""
        check = False
        for name, value in request.query_params.multi_items():
            if name != "check" or command.check is None:
                raise InvalidParameterError(
                    f"The query of POST {request.url.path} takes only 'check' of a "
                    f"command that plans itself; got {name!r}",
                    details={"option": name, "reason": "query_in_post"},
                    hint="Send the options in the JSON body.",
                )
            word = value.strip().lower()
            if word not in _TRUE | _FALSE:
                raise InvalidParameterError(
                    f"The parameter check must be true or false, got {value!r}",
                    details={"option": "check", "reason": "type", "value": value},
                )
            check = word in _TRUE
        return check

    def job(self, command: str, options: Mapping[str, Any]) -> Job:
        """Return the run of a request in the server's empty directory."""
        root = str(self.state.root)
        return Job(command, dict(options), root)

    # --- the routes of the catalog ----------------------------------------------

    def command_endpoint(
        self, served: Served, former: str | None = None
    ) -> Callable[[Request], Awaitable[Response]]:
        """Return the endpoint of the route of a served command.

        ``former`` is a former name of the command whose route this is: the run is
        the command's, under that name, so its envelope carries the notice
        ``deprecated``.
        """
        command = served.command
        called = former or command.name
        location: Location = "query" if served.rest.method == "GET" else "body"
        cacheable = (
            served.rest.method == "GET"
            and not served.rest.key
            and command.effects.read_only
        )

        async def endpoint(request: Request) -> Response:
            try:
                self.require_key(request, served.rest.key)
                if location == "query":
                    options = query_options(served, request.query_params.multi_items())
                else:
                    check = self.check_of(request, command)
                    options = await self.body(request)
                    if check:
                        options["check"] = True
                refuse_paths(served, options)
                normalized = await anyio.to_thread.run_sync(
                    functools.partial(self.tool.validate_command, command, options)
                )
            except (SzkarpawaError, _Unauthorized) as error:
                return self.error(
                    error, request, command=command.name, location=location
                )
            except ClientDisconnect:
                return Response(status_code=400)
            if command.network:
                return await self.cached(
                    request, command, options, normalized, location
                )
            outcome = await _waited(
                request, self.state.runner.submit(self.job(called, options))
            )
            if outcome is None:  # the client went away; nobody reads this
                return Response(status_code=400)
            ok = not outcome.error and outcome.document.get("status") == "ok"
            if ok and not outcome.document.get("check"):
                self.computed(command.name)
            control = f"public, max-age={MAX_AGE_S}" if cacheable and ok else _NO_STORE
            return _outcome_response(
                outcome,
                request,
                tool=self.tool.name,
                location=location,
                cache_control=control,
            )

        return endpoint

    async def cached(
        self,
        request: Request,
        command: Command,
        options: Mapping[str, Any],
        normalized: Mapping[str, Any],
        location: Location,
    ) -> Response:
        """Answer a command that uses the network from the provider's cache."""
        cache = self.state.cache

        async def run() -> Outcome:
            future = self.state.runner.submit(self.job(command.name, options))
            return await asyncio.wrap_future(future)

        outcome, age = await cache.get(cache_key(command.name, normalized), run)
        ok = not outcome.error and outcome.document.get("status") == "ok"
        if ok:
            self.computed(command.name)
            control = f"public, max-age={cache.remaining_s(age)}"
            extra = {"Age": str(int(age))}
        else:
            control, extra = _NO_STORE, {}
        return _outcome_response(
            outcome,
            request,
            tool=self.tool.name,
            location=location,
            cache_control=control,
            extra=extra,
        )

    def computed(self, command: str) -> None:
        """Tell the page of a computation of ``command`` answered ``ok``."""
        page = self.state.page
        if page is not None and page.computed is not None:
            page.computed(command)

    def not_served_endpoint(
        self, command: Command
    ) -> Callable[[Request], Awaitable[Response]]:
        """Return the endpoint of a command the server does not serve."""
        refused = not_served_error(self.tool, command)

        async def endpoint(request: Request) -> Response:
            return self.error(refused, request, command=command.name)

        return endpoint

    # --- the jobs -----------------------------------------------------------------

    async def start_job(self, request: Request) -> Response:
        """``POST /api/v1/jobs``: ``202``, ``Location: jobs/<id>`` and the job."""
        name: str | None = None
        try:
            body = await self.body(request)
            unknown = sorted(set(body) - _JOB_FIELDS)
            if unknown:
                raise InvalidParameterError(
                    f"A job takes only 'command' and 'options'; got {unknown}",
                    details={"option": unknown[0], "reason": "unknown_option"},
                )
            name = body.get("command")
            if not isinstance(name, str) or not name.strip():
                raise InvalidParameterError(
                    "A job needs 'command', the catalog name '<group> <verb>'",
                    details={"option": "command", "reason": "required"},
                )
            try:
                command = self.tool.get_command(name)
            except NotFoundError as exc:
                raise InvalidParameterError(
                    str(exc), details={"option": "command", "reason": "unknown_command"}
                ) from exc
            name = command.name
            route = command.rest
            if route is None:
                raise not_served_error(self.tool, command)
            if not command.long:
                raise InvalidParameterError(
                    f"{command.name!r} answers within a request; it is not a job",
                    details={
                        "option": "command",
                        "reason": "not_a_job",
                        "command": command.name,
                    },
                    hint=f"Call {route.method} {route.path}.",
                )
            options = body.get("options", {})
            if not isinstance(options, dict):
                raise InvalidParameterError(
                    "The options of a job must be a JSON object",
                    details={"option": "options", "reason": "type"},
                )
            self.require_key(request, route.key)
            served = next(
                item for item in served_commands(self.tool) if item.command is command
            )
            refuse_paths(served, options)
            await anyio.to_thread.run_sync(
                functools.partial(self.tool.validate_command, command, options)
            )
            job = self.state.jobs.create(command.name, _client(request))
        except (SzkarpawaError, _Unauthorized, JobLimitError) as error:
            return self.error(error, request, command=name)
        except ClientDisconnect:
            return Response(status_code=400)
        self.submit_job(job, command, options)
        return JSONResponse(
            job.document(),
            status_code=202,
            headers={"Location": f"jobs/{job.id}", "Cache-Control": _NO_STORE},
        )

    def submit_job(
        self, job: ServerJob, command: Command, options: Mapping[str, Any]
    ) -> None:
        """Queue the run of a job on the job pool."""
        jobs = self.state.jobs
        run = Job(
            command.name,
            dict(options),
            str(self.state.root),
            timeout_s=self.state.job_timeout_s,
        )
        future = self.state.job_runner.submit(
            run,
            progress=functools.partial(jobs.progress, job),
            started=functools.partial(jobs.started, job),
        )
        job.future = future

        def ended(done: Future[Outcome]) -> None:
            outcome = done.result()
            jobs.finished(job, outcome)
            ok = not outcome.error and outcome.document.get("status") == "ok"
            if ok:
                self.computed(command.name)

        future.add_done_callback(ended)

    async def read_job(self, request: Request) -> Response:
        """``GET /api/v1/jobs/<id>``: the job's ``nogat-job/1``."""
        try:
            job = self.state.jobs.get(request.path_params["job_id"])
        except SzkarpawaError as error:
            return self.error(error, request)
        return JSONResponse(job.document(), headers={"Cache-Control": _NO_STORE})

    async def job_result(self, request: Request) -> Response:
        """``GET /api/v1/jobs/<id>/result``: what the command's route would answer."""
        try:
            job = self.state.jobs.get(request.path_params["job_id"])
            outcome = self.state.jobs.result(job)
        except SzkarpawaError as error:
            return self.error(error, request)
        return _outcome_response(outcome, request, tool=self.tool.name, location="body")

    async def cancel_job(self, request: Request) -> Response:
        """``POST /api/v1/jobs/<id>/cancel``: ``202`` and the job."""
        try:
            job = self.state.jobs.get(request.path_params["job_id"])
        except SzkarpawaError as error:
            return self.error(error, request)
        if job.future is not None:
            self.state.job_runner.cancel(job.future)
        return JSONResponse(
            job.document(), status_code=202, headers={"Cache-Control": _NO_STORE}
        )

    # --- the server's own documents and errors --------------------------------------

    def not_allowed(self, request: Request, allow: str) -> Response:
        """Return ``405 method_not_allowed`` with ``Allow``."""
        lang = language_of(request.headers.get("accept-language"))
        body = rest_problem(
            "method_not_allowed",
            f"The method {request.method} is not allowed here; allowed: {allow}",
            {"reason": "method", "method": request.method, "allowed": allow},
            tool=self.tool.name,
            instance=request.url.path,
            lang=lang,
        )
        return _problem_response(body, lang, {"Allow": allow})

    def unknown_route(
        self, routes: Sequence[BaseRoute]
    ) -> Callable[[Request], Awaitable[Response]]:
        """Return the endpoint of a path under ``/api/v1`` that no route takes.

        A path of one of ``routes`` asked with another method is ``405
        method_not_allowed`` with ``Allow``; any other path ``404 not_found``.
        """

        async def endpoint(request: Request) -> Response:
            allowed: list[str] = []
            for route in routes:
                match, _ = route.matches(request.scope)
                if match == Match.PARTIAL and isinstance(route, Route):
                    allowed.extend(sorted(route.methods or ()))
            if allowed:
                return self.not_allowed(request, ", ".join(dict.fromkeys(allowed)))
            missing = NotFoundError(
                f"No route {request.url.path!r}",
                details={"reason": "unknown_route", "route": request.url.path},
                hint="GET /api/v1/openapi.json lists the routes.",
            )
            return self.error(missing, request)

        return endpoint

    async def http_error(self, request: Request, error: Exception) -> Response:
        """Answer an error of the routing: a problem under ``/api/``, else plain text.

        Under ``/api/`` a ``405`` is ``method_not_allowed`` with ``Allow`` and a
        ``404`` ``not_found``; a page's file that is missing keeps the plain answer of
        Starlette.
        """
        assert isinstance(error, HTTPException)
        path = request.url.path
        if not path.startswith("/api/"):
            return PlainTextResponse(
                str(error.detail), status_code=error.status_code, headers=error.headers
            )
        if error.status_code == 405:
            return self.not_allowed(request, (error.headers or {}).get("Allow", ""))
        if error.status_code == 404:
            missing = NotFoundError(
                f"No route {path!r}", details={"reason": "unknown_route", "route": path}
            )
            return self.error(missing, request)
        return Response(status_code=error.status_code, headers=error.headers)

    async def defect(self, request: Request, error: Exception) -> Response:
        """Answer a failure of the server: ``internal_error``, the cause in the log."""
        return self.error(error, request)


def _trusted(trusted_proxies: str | Sequence[str] | None) -> str | list[str]:
    if trusted_proxies is None:
        return os.environ.get(TRUSTED_PROXIES, "127.0.0.1")
    return (
        trusted_proxies if isinstance(trusted_proxies, str) else list(trusted_proxies)
    )


def build_app(
    tool: Tool,
    *,
    workers: int = 2,
    run_timeout_s: float = 30.0,
    job_workers: int = 1,
    job_timeout_s: float = JOB_TIMEOUT_S,
    job_keep_s: float = JOB_KEEP_S,
    jobs_per_client: int = 2,
    jobs_file: Path | None = None,
    body_max_bytes: int = BODY_MAX_BYTES,
    trusted_proxies: str | Sequence[str] | None = None,
    key: Callable[[], str | None] | None = None,
    page: Page | None = None,
    log: ServerLog | None = None,
    clock: Callable[[], float] = time.monotonic,
    worker_module: str | None = None,
) -> Starlette:
    """Build the app of a tool's server; see :func:`szkarpawa.server.create_app`.

    Parameters
    ----------
    tool : Tool
        The tool whose catalog the server serves.
    workers, run_timeout_s, job_workers, job_timeout_s, job_keep_s, jobs_per_client
        As in :func:`szkarpawa.server.create_app`.
    jobs_file : Path, optional
        The file of the active jobs (``<state_dir>/<tool>/jobs.json``); ``None``
        keeps nothing on disk.
    body_max_bytes : int, optional
        The largest body of a request [B].
    trusted_proxies : str or sequence of str, optional
        As in :func:`szkarpawa.server.create_app`.
    key : callable, optional
        Returns the server's key, read at every keyed request; by default
        ``<TOOL>_API_KEY`` or the file of ``<TOOL>_API_KEY_FILE``
        (:func:`szkarpawa._settings.api_key`).
    page : Page, optional
        A GUI served beside the API.
    log : ServerLog, optional
        Nogat's logs: with it the access log is the app's outermost middleware but
        the proxy headers.
    clock : callable, optional
        The monotonic clock [s] of the jobs' expiry and of the provider's cache.
    worker_module : str, optional
        The module the worker processes run, with the tool's ``ref``
        (:data:`szkarpawa.server._runner.WORKER_MODULE` by default; tests give
        their own).

    Returns
    -------
    starlette.applications.Starlette
        The app; ``app.state.server`` is its :class:`ServerState`.
    """
    root = Path(tempfile.mkdtemp(prefix=f"{tool.name}-server-")).resolve()
    state = ServerState(
        tool=tool,
        runner=Runner(
            tool,
            workers=workers,
            timeout_s=run_timeout_s,
            cwd=root,
            worker_module=worker_module,
        ),
        job_runner=Runner(
            tool,
            workers=job_workers,
            timeout_s=job_timeout_s,
            cwd=root,
            worker_module=worker_module,
        ),
        jobs=JobStore(
            tool.name,
            keep_s=job_keep_s,
            per_client=jobs_per_client,
            clock=clock,
            path=jobs_file,
        ),
        cache=ProviderCache(clock=clock),
        root=root,
        body_max_bytes=body_max_bytes,
        job_timeout_s=job_timeout_s,
        key=functools.partial(api_key, tool.name) if key is None else key,
        page=page,
    )
    server = _Server(state)
    openapi = _encoded(openapi_document(tool))
    described = _encoded(
        server_document(tool)
        if page is None
        else server_document(tool, gui=page.gui, terms=page.terms)
    )
    healthy = _encoded({"status": "ok", "app": tool.name, "version": tool.version})

    async def describe_server(request: Request) -> Response:
        return Response(
            described,
            media_type=_JSON,
            headers={"Content-Language": "en", "Cache-Control": "no-cache"},
        )

    async def describe_api(request: Request) -> Response:
        return Response(
            openapi,
            media_type=_JSON,
            headers={"Content-Language": "en", "Cache-Control": "no-cache"},
        )

    async def health(request: Request) -> Response:
        return Response(
            healthy, media_type=_JSON, headers={"Cache-Control": "no-store"}
        )

    jobs = JOBS_PATH
    served = served_commands(tool)
    api: list[BaseRoute] = [
        Route(SERVER_PATH, describe_server, methods=["GET"]),
        Route(OPENAPI_PATH, describe_api, methods=["GET"]),
        *api_docs_routes(),
        Route(jobs, server.start_job, methods=["POST"]),
        Route(f"{jobs}/{{job_id}}", server.read_job, methods=["GET"]),
        Route(f"{jobs}/{{job_id}}/result", server.job_result, methods=["GET"]),
        Route(f"{jobs}/{{job_id}}/cancel", server.cancel_job, methods=["POST"]),
        *(
            Route(
                item.rest.path,
                server.command_endpoint(item),
                methods=[item.rest.method],
            )
            for item in served
        ),
        # the former routes of renamed commands answer as the new ones, with the
        # notice deprecated; OpenAPI does not list them (Nogat ECO-101)
        *(
            Route(
                former.path,
                server.command_endpoint(item, former=name),
                methods=[former.method],
            )
            for item in served
            for name, former in zip(
                item.command.deprecated_names,
                item.command.deprecated_routes,
                strict=True,
            )
        ),
        *(
            Route(
                f"{API_BASE}/{command.group}/{command.subcommand}",
                server.not_served_endpoint(command),
                methods=list(_ALL_METHODS),
            )
            for command in not_served(tool)
        ),
    ]
    routes: list[BaseRoute] = [
        Route(HEALTH_PATH, health, methods=["GET"]),
        *api,
        Route(
            f"{API_BASE}/{{rest:path}}",
            server.unknown_route(api),
            methods=list(_ALL_METHODS),
        ),
        *(page.routes if page is not None else ()),
    ]

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        state.runner.start()
        state.job_runner.start()
        async with contextlib.AsyncExitStack() as stack:
            try:
                if page is not None and page.lifespan is not None:
                    await stack.enter_async_context(page.lifespan())
                yield
            finally:
                # also when the page's lifespan fails to start; and before it ends,
                # so that no computation reaches a page that has ended
                await anyio.to_thread.run_sync(state.close)

    middleware: list[Middleware] = [*(page.middleware if page is not None else ())]
    if log is not None:
        quiet = None if page is None else page.quiet
        middleware.insert(0, Middleware(AccessLog, log=log, quiet=quiet))
    middleware.insert(
        0, Middleware(ProxyHeadersMiddleware, trusted_hosts=_trusted(trusted_proxies))
    )
    app = Starlette(
        routes=routes,
        middleware=middleware,
        exception_handlers={HTTPException: server.http_error, Exception: server.defect},
        lifespan=lifespan,
    )
    app.state.server = state
    app.state.public = page is not None and page.public
    app.state.gui = None if page is None else page.state
    return app
