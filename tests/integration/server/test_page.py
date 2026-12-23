"""A tool's GUI on its server: the ``Page`` hook of ``create_app`` (Nogat AGI §6).

A page of the tests (its files at ``/``, a route of its own under ``/api/``, a
middleware, a lifespan, a state and a callback) is served beside the toy's API: its
routes after those of the API, its middleware around every answer inside the trusted
proxies' and the access log, its lifespan with the server's, its address and
regulamin in ``nogat-server/1``, its static content out of the access log, a call of
``computed`` per computation answered ``ok``, the whole under a host's prefix too, and
``public`` in the record ``start`` of :func:`szkarpawa.server.serve`.

Ported from the generic part of Hydrolog's ``tests/integration/gui/test_app.py`` and
``test_public.py``: the page's contract with the server. The GUI's own routes,
security headers, cross-site guard, regulamin, request limit, daily totals, admin
panel and feedback are Hydrolog's.
"""

import contextlib
import html.parser
import json
import signal
import sys
import time
import urllib.parse
from importlib.resources import files

import pytest

pytest.importorskip("starlette")

from starlette.applications import Starlette  # noqa: E402
from starlette.datastructures import Headers, MutableHeaders  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402
from starlette.responses import PlainTextResponse  # noqa: E402
from starlette.routing import Mount, Route  # noqa: E402
from starlette.staticfiles import StaticFiles  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from szkarpawa.nogat_logging import ServerLog  # noqa: E402
from szkarpawa.schemas import validator  # noqa: E402
from szkarpawa.server import Page  # noqa: E402
from szkarpawa.server._app import MAX_AGE_S, build_app  # noqa: E402
from tests.integration.server._started import (  # noqa: E402
    Started,
    get,
    log_records,
    posix_signals,
)
from tests.toy import TOOL  # noqa: E402

KEY = "test-key"
PAGE = "<!doctype html><title>Toy</title>\n"
STYLE = "body { margin: 0; }\n"
ADDRESS = "203.0.113.7"
"""A client's address (RFC 5737), which no log may hold."""
RECORD = validator("record-1")
SERVE_PAGE = (
    "import json\n"
    "from starlette.responses import PlainTextResponse\n"
    "from starlette.routing import Route\n"
    "from szkarpawa.server import Page, create_app, serve\n"
    "from tests.toy import TOOL\n"
    "async def start(request):\n"
    "    return PlainTextResponse('toy page')\n"
    "page = Page(routes=[Route('/', start)], public=True)\n"
    "def make_app(log, state_dir):\n"
    "    return create_app(TOOL, page=page, log=log)\n"
    "print(json.dumps(serve(TOOL, host='127.0.0.1', port=0, make_app=make_app)))\n"
)
"""``serve`` of the toy with a public page of its own."""


class _State:
    """The page's own state (``app.state.gui``): what its parts saw."""

    greeting = "hello"

    def __init__(self):
        self.lifespan = []
        self.computed = []
        self.clients = []


class _Tagging:
    """The page's middleware: it names the page in every answer, keeps the address of
    each client it sees and refuses a request that asks for it (``X-Refuse``)."""

    def __init__(self, app, state):
        self.app = app
        self.state = state

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        self.state.clients.append(scope["client"][0])

        async def tagged(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).append("X-Toy-Page", "1")
            await send(message)

        if Headers(scope=scope).get("x-refuse"):
            refusal = PlainTextResponse("Too Many Requests", status_code=429)
            await refusal(scope, receive, tagged)
            return
        await self.app(scope, receive, tagged)


def _page(web, **fields):
    """Return a page of the tests: a route of its own under ``/api/``, its files at
    ``/`` (last), its middleware, lifespan, state, callback and quiet paths."""
    state = _State()

    async def hello(request):
        return PlainTextResponse(request.app.state.gui.greeting)

    @contextlib.asynccontextmanager
    async def lifespan():
        state.lifespan.append("start")
        try:
            yield
        finally:
            state.lifespan.append("stop")

    return Page(
        routes=[
            Route("/api/hello", hello, methods=["GET"]),
            Mount("/", app=StaticFiles(directory=web, html=True)),
        ],
        middleware=[Middleware(_Tagging, state=state)],
        computed=state.computed.append,
        lifespan=lifespan,
        state=state,
        quiet=r"^/css/",
        **fields,
    )


@pytest.fixture
def web(tmp_path):
    """The page's files: its start page and its stylesheet."""
    directory = tmp_path / "web"
    (directory / "css").mkdir(parents=True)
    (directory / "index.html").write_text(PAGE, encoding="utf-8", newline="\n")
    (directory / "css" / "app.css").write_text(STYLE, encoding="utf-8", newline="\n")
    return directory


@pytest.fixture
def make_app(web):
    """Yield ``make_app(page=None, **settings)``: apps of the toy with a page of the
    tests, one worker and the key ``KEY`` unless the settings say otherwise; their
    workers stop at the end."""
    made = []

    def make(*, page=None, **settings):
        settings.setdefault("workers", 1)
        settings.setdefault("key", lambda: KEY)
        app = build_app(TOOL, page=_page(web) if page is None else page, **settings)
        made.append(app)
        return app

    yield make
    for app in made:
        app.state.server.close()


def _wait(client, location, *, timeout_s=30.0):
    deadline = time.monotonic() + timeout_s
    while True:
        document = client.get(f"/api/v1/{location}").json()
        if document["state"] not in ("queued", "running"):
            return document
        if time.monotonic() > deadline:
            return document
        time.sleep(0.05)


def test_the_server_document_names_the_page_and_its_regulamin(make_app, web):
    terms = {"url": "../../terms.html", "version": "1.1"}
    plain = TestClient(make_app())
    public = TestClient(make_app(page=_page(web, terms=terms)))

    described = plain.get("/api/v1/server")
    named = public.get("/api/v1/server")

    for answer in (described, named):
        validator("server-1").validate(answer.json())
    (service,) = described.json()["services"]
    assert service["gui"] == "../../"
    assert "terms" not in service
    address = urllib.parse.urljoin(str(described.url), service["gui"])
    assert plain.get(address).text == PAGE
    (service,) = named.json()["services"]
    assert service["terms"] == terms


def test_the_pages_routes_come_after_those_of_the_api(make_app):
    """Its files at ``/`` take no path of the API; a missing one keeps Starlette's
    plain answer, and a routing error under ``/api/`` is a problem."""
    client = TestClient(make_app())

    page = client.get("/")
    style = client.get("/css/app.css")
    hello = client.get("/api/hello")
    added = client.get("/api/v1/calc/add", params={"a": 1, "b": 2})
    no_command = client.get("/api/v1/calc/nope")
    no_route = client.get("/api/nope")
    method = client.post("/api/hello", headers={"Accept-Language": "pl"})
    missing = client.get("/missing.html")

    assert (page.text, style.text) == (PAGE, STYLE)
    assert hello.text == "hello"  # from the page's state, app.state.gui
    assert added.json()["result"]["sum"] == 3
    for answer, status in ((no_command, 404), (no_route, 404), (method, 405)):
        assert answer.status_code == status, answer.url
        assert answer.headers["content-type"] == "application/problem+json"
        validator("error-1").validate(answer.json())
    assert no_command.json()["details"]["reason"] == "unknown_route"
    assert no_route.json()["details"]["reason"] == "unknown_route"
    assert method.json()["code"] == "method_not_allowed"
    assert method.headers["allow"] == "GET, HEAD"
    assert method.headers["content-language"] == "pl"
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("text/plain")


def test_the_pages_middleware_wraps_every_answer_inside_the_proxy_headers(make_app):
    app = make_app(trusted_proxies="testclient")
    client = TestClient(app)
    options = {"numerator": 3, "denominator": 1.5}

    answers = [
        client.get("/"),
        client.get("/api/hello"),
        client.get("/api/v1/calc/divide", params=options),
        client.get("/api/v1/calc/nope"),
        client.get("/api/v1/server", headers={"X-Forwarded-For": "203.0.113.9"}),
    ]
    etag = answers[2].headers["etag"]
    again = client.get(
        "/api/v1/calc/divide", params=options, headers={"If-None-Match": etag}
    )

    for answer in [*answers, again]:
        assert answer.headers["x-toy-page"] == "1", answer.url
    # the API's own caching stays
    assert answers[2].headers["cache-control"] == f"public, max-age={MAX_AGE_S}"
    assert again.status_code == 304
    # the page sees the client's address of a trusted proxy's X-Forwarded-For
    assert app.state.gui.clients == [*["testclient"] * 4, "203.0.113.9", "testclient"]


def test_the_access_log_leaves_out_the_pages_static_content(make_app, tmp_path):
    """Nogat DEV-12.4, DEV-12.5: one record per request, without the client's address,
    but none of an answer below 400 of the page's quiet paths; the access log is
    outside the page's middleware, so it records the page's refusals too."""
    logs = tmp_path / "logs"
    app = make_app(log=ServerLog("toy", TOOL.version, logs))
    client = TestClient(
        app, client=(ADDRESS, 50000), headers={"User-Agent": "Testowa/2.0"}
    )
    requests = [
        ("GET", "/", {}),
        ("GET", "/css/app.css", {}),  # the page's static content: not logged
        ("GET", "/css/missing.css", {}),  # not found: logged
        ("GET", "/api/hello?email=jan@example.org&x=1", {}),
        ("GET", "/api/v1/calc/add?a=1&b=2", {}),
        ("GET", "/api/hello", {"X-Refuse": "1"}),  # refused by the page's middleware
    ]

    responses = [
        client.request(method, path, headers=headers)
        for method, path, headers in requests
    ]

    assert [r.status_code for r in responses] == [200, 200, 404, 200, 200, 429]
    logged = [
        (request, response)
        for request, response in zip(requests, responses, strict=True)
        if request[1] != "/css/app.css"
    ]
    records = log_records(logs, "access")
    assert len(records) == len(logged)
    for record, ((method, path, _), response) in zip(records, logged, strict=True):
        RECORD.validate(record)
        assert (record["app"], record["kind"]) == ("toy", "access")
        assert (record["method"], record["status"], record["bytes"]) == (
            method,
            response.status_code,
            len(response.content),
        )
        assert record["path"] == path.replace("jan@example.org", "")
        assert record["agent"] == "script"
        assert "x-request-id" not in response.headers
    assert len({record["request_id"] for record in records}) == len(records)
    text = "".join(path.read_text(encoding="utf-8") for path in logs.glob("*.jsonl"))
    assert ADDRESS not in text
    assert "Testowa" not in text


def test_the_pages_lifespan_runs_with_the_servers_and_ok_computations_are_counted(
    make_app,
):
    """``computed`` gets the command's name once per computation answered ``ok``: a
    run, one of a former route (under the command's name), one of the network and a
    job; never a failure, a refusal or a plan."""
    app = make_app()
    state = app.state.gui
    assert state.lifespan == []

    with TestClient(app) as client:
        assert state.lifespan == ["start"]
        answers = [
            client.get("/api/v1/calc/add", params={"a": 1, "b": 2}),
            client.get("/api/v1/calc/plus", params={"a": 1, "addend": 2}),
            client.get(
                "/api/v1/calc/divide", params={"numerator": 1, "denominator": 0}
            ),
            client.get(
                "/api/v1/calc/divide", params={"numerator": "x", "denominator": 1}
            ),
            client.get(
                "/api/v1/commands/guide", params={"format": "llms", "check": "true"}
            ),
            client.get("/api/v1/net/fetch", params={"key": "abc"}),
        ]
        started = client.post(
            "/api/v1/jobs", json={"command": "slow count", "options": {"steps": 1}}
        )
        ended = _wait(client, started.headers["location"])

    assert [a.json().get("code") or a.json()["status"] for a in answers] == [
        "ok",
        "ok",
        "calculation_error",
        "validation_error",
        "ok",
        "ok",
    ]
    assert answers[4].json()["check"] is True
    assert ended["state"] == "succeeded"
    assert state.lifespan == ["start", "stop"]
    assert state.computed == ["calc add", "calc add", "net fetch", "slow count"]


def test_a_page_whose_lifespan_fails_to_start_leaves_nothing_running(make_app):
    """The workers that the server's lifespan started stop with its failed start, and
    the server's directory goes with them: a run asked afterwards is ``terminated``."""

    @contextlib.asynccontextmanager
    async def failing():
        raise RuntimeError("the page cannot start")
        yield

    app = make_app(page=Page(routes=[], lifespan=failing))

    with pytest.raises(RuntimeError), TestClient(app):
        pass

    assert not app.state.server.root.exists()
    late = TestClient(app).get("/api/v1/calc/add", params={"a": 1, "b": 2})
    assert late.json()["code"] == "terminated"


def test_the_pages_lifespan_ends_after_the_workers_have_stopped(make_app):
    """No computation reaches a page whose lifespan has ended: when it ends, the
    server's directory, removed once the workers have stopped, is gone."""
    gone = []

    @contextlib.asynccontextmanager
    async def lifespan():
        yield
        gone.append(not app.state.server.root.exists())

    app = make_app(page=Page(routes=[], lifespan=lifespan))

    with TestClient(app) as client:
        added = client.get("/api/v1/calc/add", params={"a": 1, "b": 2})

    assert added.status_code == 200
    assert gone == [True]


def test_a_host_serves_the_page_and_the_api_under_its_prefix(make_app):
    async def own(request):
        return PlainTextResponse("host")

    host = Starlette(routes=[Route("/", own), Mount("/m/toy", app=make_app())])
    client = TestClient(host)

    page = client.get("/m/toy/")
    style = client.get("/m/toy/css/app.css")
    added = client.get("/m/toy/api/v1/calc/add", params={"a": 1, "b": 2})
    described = client.get("/m/toy/api/v1/server")
    openapi = client.get("/m/toy/api/v1/openapi.json")
    missing = client.get("/m/toy/api/v1/calc/nope")
    started = client.post(
        "/m/toy/api/v1/jobs", json={"command": "slow count", "options": {"steps": 1}}
    )
    elsewhere = client.get("/")

    assert (page.text, style.text) == (PAGE, STYLE)
    assert added.json()["result"]["sum"] == 3
    (service,) = described.json()["services"]
    address = urllib.parse.urljoin(str(described.url), service["gui"])
    assert address == "http://testserver/m/toy/"
    assert client.get(address).text == PAGE
    (server,) = openapi.json()["servers"]
    base = urllib.parse.urljoin(str(openapi.url), server["url"])
    assert base == "http://testserver/m/toy/api/v1"
    assert missing.status_code == 404
    assert missing.json()["details"]["reason"] == "unknown_route"
    assert started.status_code == 202
    job = urllib.parse.urljoin(str(started.url), started.headers["location"])
    assert client.get(job).json()["id"] == started.json()["id"]
    assert elsewhere.text == "host"
    assert "x-toy-page" not in elsewhere.headers  # the page's middleware stays inside


def test_the_uptime_check_precedes_the_pages_files_and_follows_a_prefix(make_app):
    """``/health`` is the server's (Nogat AGI-6.11), not a file of the page at ``/``,
    with its middleware around it; under a host's prefix it is ``<prefix>/health``."""
    healthy = {"status": "ok", "app": "toy", "version": TOOL.version}
    alone = TestClient(make_app(key=lambda: None))
    host = TestClient(Starlette(routes=[Mount("/m/toy", app=make_app())]))

    checks = [alone.get("/health"), host.get("/m/toy/health")]
    head = host.head("/m/toy/health")
    outside = host.get("/health")

    for answer in (*checks, head):
        assert answer.status_code == 200, answer.url
        assert answer.headers["cache-control"] == "no-store"
        assert answer.headers["x-toy-page"] == "1"
    assert [check.json() for check in checks] == [healthy, healthy]
    assert head.content == b""
    assert outside.status_code == 404  # the host's root is not the server's


class _Links(html.parser.HTMLParser):
    """The addresses a page loads or links: ``src``, ``href`` and ``openapi``."""

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        self.found += [v for k, v in attrs if k in {"src", "href", "openapi"} and v]


def test_the_api_page_precedes_the_pages_files_and_follows_a_prefix(make_app, web):
    """``api/v1/docs/`` is the server's (Nogat AGI-6.12), not the page's files of the
    same name, with the page's middleware around it; under a host's prefix it and every
    address it names resolve below ``<prefix>/api/v1/``."""
    docs = web / "api" / "v1" / "docs"
    docs.mkdir(parents=True)
    for name in ("index.html", "nogat-api-docs.js", "nogat-api-docs.css"):
        (docs / name).write_text("the page's own file\n", encoding="utf-8")
    nogat = files("szkarpawa.server").joinpath("nogat")
    host = TestClient(Starlette(routes=[Mount("/m/toy", app=make_app())]))

    moved = host.get("/m/toy/api/v1/docs", follow_redirects=False)
    address = urllib.parse.urljoin(str(moved.url), moved.headers["location"])
    page = host.get(address)
    links = _Links()
    links.feed(page.text)
    resolved = [urllib.parse.urljoin(address, link) for link in links.found]
    named = {url: host.get(url) for url in resolved}

    assert (moved.status_code, address) == (308, "http://testserver/m/toy/api/v1/docs/")
    assert page.content == nogat.joinpath("nogat-api-docs.html").read_bytes()
    assert page.headers["x-toy-page"] == "1"
    assert sorted(named) == [
        "http://testserver/m/toy/api/v1/docs/nogat-api-docs.css",
        "http://testserver/m/toy/api/v1/docs/nogat-api-docs.js",
        "http://testserver/m/toy/api/v1/openapi.json",
    ]
    for url, answer in named.items():
        assert answer.status_code == 200, url
        name = url.rsplit("/", 1)[1]
        if name != "openapi.json":
            assert answer.content == nogat.joinpath(name).read_bytes()
    assert named["http://testserver/m/toy/api/v1/openapi.json"].json()["paths"]


@posix_signals
def test_a_public_page_says_so_in_the_record_start_of_its_server(
    tmp_path, tmp_path_factory
):
    state_dir = tmp_path_factory.mktemp("state")
    server = Started([sys.executable, "-c", SERVE_PAGE], tmp_path, state_dir)
    try:
        _, _, page = get(server.url)
        _, _, described = get(server.url + "api/v1/server")
    finally:
        server.stop(signal.SIGTERM)

    assert server.process.returncode == 0
    start = json.loads(server.stderr[0])
    assert (start["event"], start["settings"]) == (
        "start",
        {"url": server.url, "public": True},
    )
    assert page == b"toy page"
    (service,) = json.loads(described)["services"]
    assert service["gui"] == "../../"
