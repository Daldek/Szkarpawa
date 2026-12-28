"""The Starlette application of a tool's server (AGI §6).

Tuga's layer (:class:`tuga.Layer`, AGI-6.9 to AGI-6.13) stands around the app of
:func:`build_app`, inside the access log. It checks the clients' keys where the server
has a file of them, the hosts, the writes of other sites and the type of a body, limits
the requests of each client, believes a trusted proxy, and answers itself:

* ``GET`` and ``HEAD /health``, at the app's root (``<prefix>/health`` under a mount
  prefix), the uptime check of AGI-6.11: ``{"status": "ok", "app", "version"}``,
  ``no-store``, without a key and never limited; the server owns no dependency;
* ``GET /api/v1/server``, ``nogat-server/1`` (AGI-6.7).

Under ``/api/v1`` the app serves:

* ``GET /openapi.json`` (AGI-6.2);
* ``GET /docs/``, the kit's API page that draws ``openapi.json`` (AGI-6.12,
  :mod:`szkarpawa.server._api_docs`), with its two files beside it, and ``308`` from
  ``/docs`` to it, without a key;
* the route of every command whose catalog entry has a ``rest``
  (:mod:`szkarpawa.server._routes`): a ``GET`` reads its options from the query, a
  ``POST`` from a JSON object of at most :data:`BODY_MAX_BYTES` (``?check=true`` plans a
  command that is its own ``check``). The answer is the ``<tool>-result/1`` envelope, as
  ``<tool> <group> <verb> --json`` prints it, ``Content-Language: en`` (AGI-9.2). A
  command whose ``rest.key`` is true needs the server's run key in ``X-API-Key`` (``401
  unauthorized`` without it, AGI-6.8) and never runs for a client with a key of its own
  (``403 forbidden``, ``public_read_only``); an option with a ``path_role`` is ``403
  forbidden``; a command the server does not serve answers ``403 forbidden``
  (``not_served``) at its path;
* the jobs (``nogat-job/1``, AGI-6.10, :mod:`szkarpawa.server._jobs`): ``POST /jobs``
  with ``{"command", "options"}`` of a ``long`` command answers ``202``, ``Location:
  jobs/<id>`` and the job; ``GET /jobs/<id>``, ``GET /jobs/<id>/result`` (``409
  conflict``, ``job_running``, before it ends) and ``POST /jobs/<id>/cancel``.

The runs go to warm worker processes (:mod:`szkarpawa.server._runner`): the requests'
runs to ``workers`` of them, each within ``run_timeout_s`` (a longer run ends
``cancelled`` with the notice ``timeout``), the jobs to ``job_workers`` of their own,
each within ``job_timeout_s``, so a long job never holds the requests' workers. A run
whose client goes away while it is queued is dropped. A command that uses the network
(``network`` in the catalog) and needs no key answers from Tuga's cache of the
provider's answers, each kept a day (:data:`PROVIDED_S`), in every mode of the server.

Every error is ``application/problem+json`` with the fields of ``<tool>-error/1``
(:mod:`szkarpawa.server._problems`), its ``title`` in the language of
``Accept-Language``: ``404 not_found`` for a path under ``/api/v1`` that is no route,
``405 method_not_allowed`` with ``Allow`` for another method. A refusal of the layer
itself has the fields of RFC 9457, ``code``, ``hint`` and ``details`` only.

A ``GET`` answer of a read-only command that uses no network is ``public`` for
:data:`MAX_AGE_S` with an ``ETag`` (``304`` to ``If-None-Match``); one from the
provider's cache is ``public`` for the cache's remaining life; every other answer is
``no-store`` (AGI-6.8). Without a file of clients' keys a client is its address, the
connection's or the one a trusted proxy gives in ``X-Forwarded-For``
(``trusted_proxies``, by default ``FORWARDED_ALLOW_IPS``, else ``127.0.0.1``), which
also gives the scheme. Links and ``Location`` are relative.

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
import os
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
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import BaseRoute, Match, Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from tuga import ClientKeys, Layer, Problem, ProviderCache, caller

from szkarpawa._errors import BY_CODE
from szkarpawa._settings import tuga_errors
from szkarpawa.catalog.spec import API_BASE, Command
from szkarpawa.exceptions import (
    InvalidParameterError,
    NotFoundError,
    SzkarpawaError,
    error_schema,
)
from szkarpawa.nogat_logging import AccessLog, ServerLog
from szkarpawa.server._answers import Answers
from szkarpawa.server._api_docs import api_docs_routes
from szkarpawa.server._bodies import (
    BODY_MAX_BYTES,
    Bodies,
    BodiesBusy,
    options_of,
    release,
)
from szkarpawa.server._jobs import JobStore, ServerJob
from szkarpawa.server._openapi import (
    API_KEY_HEADER,
    JOBS_PATH,
    OPENAPI_PATH,
    SERVER_PATH,
    openapi_document,
    service_of,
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

MAX_AGE_S: Final = 3600
"""``max-age`` of a ``GET`` answer of a read-only command without network [s]."""
JOB_TIMEOUT_S: Final = 600.0
"""The longest run of a job [s] by default."""
JOB_KEEP_S: Final = 3600.0
"""How long an ended job is kept [s] by default (AGI-6.10: at least an hour)."""
JOB_RETRY_S: Final = 10
"""``Retry-After`` of a job refused by the limit of active jobs [s]."""
BUSY_RETRY_S: Final = 10
"""``Retry-After`` of a large body that got no place in time [s]."""
PROVIDED_S: Final = 86_400.0
"""How long a provider's answer to a ``network`` command is kept [s] (a day)."""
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


@dataclass(frozen=True)
class Page:
    """A GUI the server serves beside the API (a tool's web page).

    The server does not limit the requests of a GUI's visitors: one opening of a page
    may ask for a hundred files. A public GUI limits them itself, in its middleware
    (Nogat DEV-15.9). With a file of clients' keys each key has the server's
    `request_limit` on the routes of the API (AGI-6.9); the page's own stay outside it.

    Attributes
    ----------
    routes : sequence of BaseRoute
        Its routes, after those of the API (its files last) and after
        :data:`HEALTH_PATH`, which the server answers itself.
    middleware : sequence of Middleware
        Its middleware, inside the access log and the layer, whose own answers
        (``/health``, ``nogat-server/1``, a refusal) it does not see.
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
    """The state of one server: its tool, workers, jobs and cache."""

    tool: Tool
    runner: Runner
    job_runner: Runner
    jobs: JobStore
    cache: ProviderCache[Outcome]
    root: Path
    bodies: Bodies
    answers: Answers
    job_timeout_s: float
    page: Page | None = None
    started: float = field(default_factory=time.monotonic)

    def close(self) -> None:
        """Stop the workers (queued and running jobs end ``interrupted``)."""
        self.runner.close()
        self.job_runner.close()
        shutil.rmtree(self.root, ignore_errors=True)


def _ok(outcome: Outcome) -> bool:
    """Tell whether a run ended ``ok``: such an answer is counted and kept."""
    return not outcome.error and outcome.status == "ok"


def _encoded(document: Any) -> bytes:
    """Return a document as compact UTF-8 JSON, the form of every answer."""
    return json.dumps(
        document, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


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
        "X-Content-Type-Options": "nosniff",  # a defect's answer passes no middleware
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
    body = problem(
        error, tool=tool, instance=path, lang=lang, command=command, location=location
    )
    return _problem_response(body, lang)


def _busy_response(
    request: Request, reason: str, text: str, tool: str, command: str | None = None
) -> Response:
    """Return the ``429`` of a large request or answer the server has no room for."""
    lang = language_of(request.headers.get("accept-language"))
    body = rest_problem(
        "rate_limited",
        text,
        {"reason": reason, "retry_after_s": BUSY_RETRY_S},
        tool=tool,
        instance=request.url.path,
        lang=lang,
        hint=f"Send the request again after {BUSY_RETRY_S} s.",
        command=command,
    )
    return _problem_response(body, lang, {"Retry-After": str(BUSY_RETRY_S)})


def _outcome_response(
    outcome: Outcome,
    request: Request,
    *,
    answers: Answers,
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
    payload = outcome.text
    if not answers.fits(len(payload)):
        return _busy_response(
            request, "large_answers", "The server is sending other large results", tool
        )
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
    return answers.response(payload, headers)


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

    def refused(
        self,
        refusal: Problem,
        command: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Response:
        """Return the layer's answer to a run, with the fields of ``<tool>-error/1``."""
        body = {
            **refusal.body,
            "schema": error_schema(self.tool.name),
            "message": refusal.body["detail"],
            "exit_code": BY_CODE[refusal.body["code"]].exit_code,
        }
        if command is not None:
            body["command"] = command
        lang = refusal.headers["Content-Language"]
        return _problem_response(body, lang, headers)

    def run_refused(self, request: Request, served: Served) -> Response | None:
        """Return the refusal of a keyed command (AGI-6.8), ``None`` when it may run.

        The endpoint asks, not the layer by the request's path: the router has then
        settled the command, so no other writing of a path passes unasked.
        """
        if not served.rest.key:
            return None
        refusal = caller(request.scope).run_refused(request.scope)
        if refusal is None:
            return None
        challenge = (
            {"WWW-Authenticate": API_KEY_HEADER} if refusal.status == 401 else {}
        )
        return self.refused(refusal, served.command.name, challenge)

    def busy(self, request: Request, command: str | None = None) -> Response:
        """Return the refusal of a large body that got no place in time."""
        text = "The server is busy with other large requests"
        return _busy_response(request, "large_bodies", text, self.tool.name, command)

    def outcome(
        self,
        outcome: Outcome,
        request: Request,
        *,
        location: Location = "body",
        cache_control: str = _NO_STORE,
        extra: Mapping[str, str] | None = None,
    ) -> Response:
        """Return the answer of an outcome (:func:`_outcome_response`)."""
        return _outcome_response(
            outcome,
            request,
            answers=self.state.answers,
            tool=self.tool.name,
            location=location,
            cache_control=cache_control,
            extra=extra,
        )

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
                    details={"option": "check", "reason": "wrong_type", "value": value},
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

        cached = command.network and not served.rest.key

        def submit(
            options: dict[str, Any], check: bool
        ) -> tuple[Future[Outcome] | None, dict[str, Any]]:
            """Check the options and queue their run, except a cached command's."""
            if check:
                options["check"] = True
            refuse_paths(served, options)
            normalized = self.tool.validate_command(command, options)
            if cached:
                return None, normalized
            return self.state.runner.submit(self.job(called, options)), {}

        async def endpoint(request: Request) -> Response:
            if (refusal := self.run_refused(request, served)) is not None:
                return refusal
            try:
                async with self.state.bodies.place(request):
                    return await answer(request)
            except BodiesBusy:
                return self.busy(request, command.name)
            except SzkarpawaError as error:  # a body declared larger than the limit
                return self.error(error, request, command=command.name)

        async def answer(request: Request) -> Response:
            try:
                if location == "query":
                    options = query_options(served, request.query_params.multi_items())
                    future, normalized = await anyio.to_thread.run_sync(
                        submit, options, False
                    )
                else:
                    check = self.check_of(request, command)
                    data = await self.state.bodies.read(request)
                    async with self.state.bodies.turn(data):
                        options = await anyio.to_thread.run_sync(options_of, data)
                        del data
                        future, normalized = await anyio.to_thread.run_sync(
                            submit, options, check
                        )
            except SzkarpawaError as error:
                release(error)
                return self.error(
                    error, request, command=command.name, location=location
                )
            except ClientDisconnect:
                return Response(status_code=400)
            if future is None:
                return await self.cached(
                    request, command, options, normalized, location
                )
            del options  # the queued run has its text
            outcome = await _waited(request, future)
            if outcome is None:  # the client went away; nobody reads this
                return Response(status_code=400)
            ok = _ok(outcome)
            if ok and not outcome.check:
                self.computed(command.name)
            control = f"public, max-age={MAX_AGE_S}" if cacheable and ok else _NO_STORE
            return self.outcome(
                outcome, request, location=location, cache_control=control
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

        async def run() -> Outcome:
            future = self.state.runner.submit(self.job(command.name, options))
            return await asyncio.wrap_future(future)

        name = command.name  # its source too: a tool names no source of a command yet
        provided = await self.state.cache.get(name, name, normalized, run)
        outcome = provided.value
        if _ok(outcome):
            self.computed(command.name)
            control = f"public, max-age={int(provided.remaining)}"
            extra = {"Age": str(int(provided.age))}
        else:
            control, extra = _NO_STORE, {}
        return self.outcome(
            outcome, request, location=location, cache_control=control, extra=extra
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
        bodies = self.state.bodies
        try:
            async with bodies.place(request):
                data = await bodies.read(request)
                async with bodies.turn(data):
                    return await self.queue_job(request, data)
        except BodiesBusy:
            return self.busy(request)
        except SzkarpawaError as error:
            return self.error(error, request)
        except ClientDisconnect:
            return Response(status_code=400)

    async def queue_job(self, request: Request, data: bytes) -> Response:
        """Check the body of a job and queue its run."""
        name: str | None = None
        try:
            body = await anyio.to_thread.run_sync(options_of, data)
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
                    details={"option": "command", "reason": "missing_option"},
                )
            command = self.tool.get_command(name)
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
                    details={"option": "options", "reason": "wrong_type"},
                )
            served = next(
                item for item in served_commands(self.tool) if item.command is command
            )
            if (refusal := self.run_refused(request, served)) is not None:
                return refusal
            refuse_paths(served, options)
            await anyio.to_thread.run_sync(
                functools.partial(self.tool.validate_command, command, options)
            )
        except SzkarpawaError as error:
            release(error)
            return self.error(error, request, command=name)
        who = caller(request.scope)
        slot = who.start_job()
        if slot is None:
            wait = {"Retry-After": str(JOB_RETRY_S)}
            return self.refused(who.job_limit_reached(request.scope), name, wait)
        with slot:
            job = self.state.jobs.create(name, slot)
            await anyio.to_thread.run_sync(self.submit_job, job, command, options)
            slot.keep()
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
            if _ok(outcome):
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
        return self.outcome(outcome, request)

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


async def _by_the_layer(request: Request) -> Response:
    """Stand for ``/health`` and ``/server`` in the routes the app lists (AGI-4.6)."""
    raise RuntimeError("the app runs without its layer")


class _NoSniff:
    """``X-Content-Type-Options: nosniff`` on every answer."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def marked(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
            await send(message)

        await self.app(scope, receive, marked)


def build_app(
    tool: Tool,
    *,
    workers: int = 2,
    run_timeout_s: float = 30.0,
    job_workers: int = 1,
    job_timeout_s: float = JOB_TIMEOUT_S,
    job_keep_s: float = JOB_KEEP_S,
    jobs_file: Path | None = None,
    body_max_bytes: int = BODY_MAX_BYTES,
    clients: ClientKeys | None = None,
    run_key: str | None = None,
    hosts: Sequence[str] = (),
    request_limit: int = 300,
    request_window: float = 60,
    job_limit: int = 2,
    trusted_proxies: str | Sequence[str] | None = None,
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
    workers, run_timeout_s, job_workers, job_timeout_s, job_keep_s
        As in :func:`szkarpawa.server.create_app`.
    jobs_file : Path, optional
        The file of the active jobs (``<state_dir>/<tool>/jobs.json``); ``None``
        keeps nothing on disk.
    body_max_bytes : int, optional
        The largest body of a request [B].
    clients : tuga.ClientKeys, optional
        The keys of the server's clients; ``None`` asks for none.
    run_key : str, optional
        The run key; without it no keyed command runs.
    hosts, request_limit, request_window, job_limit, trusted_proxies
        As in :func:`szkarpawa.server.create_app`.
    page : Page, optional
        A GUI served beside the API.
    log : ServerLog, optional
        Nogat's logs: with it the access log is the app's outermost middleware.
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

    Raises
    ------
    SzkarpawaError
        If a host is no name or a trusted proxy no address (``validation_error``).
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
            clock=clock,
            path=jobs_file,
        ),
        cache=ProviderCache(
            {item.name: PROVIDED_S for item in tool.commands() if item.network},
            is_ok=_ok,
            clock=clock,
        ),
        root=root,
        bodies=Bodies(body_max_bytes),
        answers=Answers(),
        job_timeout_s=job_timeout_s,
        page=page,
    )
    server = _Server(state)
    openapi = _encoded(openapi_document(tool))

    async def describe_api(request: Request) -> Response:
        return Response(
            openapi,
            media_type=_JSON,
            headers={"Content-Language": "en", "Cache-Control": "no-cache"},
        )

    jobs = JOBS_PATH
    served = served_commands(tool)
    api: list[BaseRoute] = [
        Route(SERVER_PATH, _by_the_layer, methods=["GET"]),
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
        Route(HEALTH_PATH, _by_the_layer, methods=["GET"]),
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

    service = (
        service_of(tool)
        if page is None
        else service_of(tool, gui=page.gui, terms=page.terms)
    )
    if trusted_proxies is None:
        trusted_proxies = os.environ.get(TRUSTED_PROXIES, "127.0.0.1")

    def is_limited(method: str, path: str) -> bool:
        if page is None:
            return True
        return clients is not None and path.startswith(f"{API_BASE}/")

    layer = Middleware(
        Layer,
        service=service,
        clients=clients,
        run_key=run_key,
        request_limit=request_limit,
        request_window=request_window,
        is_limited=is_limited,
        job_limit=job_limit,
        trusted_proxies=trusted_proxies,
        hosts=hosts,
    )
    middleware = [Middleware(_NoSniff), layer]
    if page is not None:
        middleware.extend(page.middleware)
    if log is not None:
        quiet = None if page is None else page.quiet
        middleware.insert(0, Middleware(AccessLog, log=log, quiet=quiet))
    app = Starlette(
        routes=routes,
        middleware=middleware,
        exception_handlers={HTTPException: server.http_error, Exception: server.defect},
        lifespan=lifespan,
    )
    try:  # now, not at the first request: a bad host stops the start
        with tuga_errors():
            app.middleware_stack = app.build_middleware_stack()
    except BaseException:
        state.close()
        raise
    app.state.server = state
    app.state.public = page is not None and page.public
    app.state.gui = None if page is None else page.state
    return app
