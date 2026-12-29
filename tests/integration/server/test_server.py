"""``toy server`` against the catalog and Nogat's schemas (Nogat AGI §6).

Every command of the toy's catalog has its route (or answers ``not_served``) and its
answer validates against ``result-1`` and gives what its catalog entry promises; the
OpenAPI document agrees with the catalog (``tests/contract/test_tool_contract.py``
validates the whole document); ``GET
/api/v1/server`` is ``nogat-server/1``; the command list is ``command-list-1``; a
sample per group answers the same envelope from the CLI, Python and REST; a command
that uses the network answers from the cache of a day; the jobs (``nogat-job/1``) end
``cancelled``, expire and outlast the request's time limit; a command whose
``rest.key`` is true is refused without the key, and a path option whatever the key.

Ported from Hydrolog's ``tests/integration/server/test_server.py`` onto the toy tool,
with the check of the app's settings of its ``tests/integration/gui/test_app.py``; its
tests of Hydrolog's domain (the schematic of ``route network``) are not.
"""

import hashlib
import io
import json
import math
import os
import shlex
import shutil
import time
from contextlib import redirect_stdout
from importlib.resources import files

import pytest

pytest.importorskip("starlette")

from starlette.routing import Route  # noqa: E402

from szkarpawa._remote import UNEXPECTED  # noqa: E402
from szkarpawa.cli import main as cli  # noqa: E402
from szkarpawa.exceptions import InvalidParameterError  # noqa: E402
from szkarpawa.schemas import error_registry, validator  # noqa: E402
from szkarpawa.server import _answers, _bodies, _jobs, create_app  # noqa: E402
from szkarpawa.server._app import MAX_AGE_S, Page, build_app  # noqa: E402
from szkarpawa.server._bodies import ELEMENTS_MAX  # noqa: E402
from tests.integration.server._client import local_client  # noqa: E402
from tests.integration.server._failing_worker import MODEL, SECRET  # noqa: E402
from tests.toy import TOOL  # noqa: E402

KEY = "test-key"
NET = "tests.integration.server._net_worker"
LONG = {"command": "slow count", "options": {"steps": 100, "delay_s": 1}}
"""A job that runs until it is cancelled or its server stops."""
WAIT_S = 30.0

NOGAT_DOCUMENTS = {
    "toy-commands/1": "commands-1",
    "toy-command-list/1": "command-list-1",
}
"""The catalog's own documents, which Nogat's schemas describe."""


def _paths(command):
    return {option.name for option in command.options if option.path_role}


def _inline_example(command):
    """Return ``(number, options)`` of the first example that names no file."""
    paths = _paths(command)
    for number, example in enumerate(command.examples):
        if not paths.intersection(example):
            return number, dict(example)
    return None


def _call(client, command, options, **headers):
    route = command.rest
    if route.method == "GET":
        return client.get(route.path, params=options, headers=headers)
    return client.post(route.path, json=options, headers=headers)


def _contains(actual, excerpt):
    """Tell whether ``excerpt`` is in ``actual`` as an ``example_results`` entry is in
    a result: a mapping's items, a list's first items, numbers within a tolerance."""
    if isinstance(excerpt, dict):
        return isinstance(actual, dict) and all(
            name in actual and _contains(actual[name], value)
            for name, value in excerpt.items()
        )
    if isinstance(excerpt, list):
        return (
            isinstance(actual, list)
            and len(actual) >= len(excerpt)
            and all(map(_contains, actual, excerpt))
        )
    if isinstance(excerpt, float):
        return isinstance(actual, int | float) and math.isclose(actual, excerpt)
    return actual == excerpt


def _registered(code):
    """Return the entry of ``code`` in Nogat's error registry."""
    (entry,) = [e for e in error_registry()["errors"] if e["code"] == code]
    return entry


@pytest.fixture(scope="module")
def client():
    """Yield a client of one app (two workers) for the tests that need no app of their
    own. It runs no lifespan: the workers start with the first run, inside a test and
    so with its isolated environment, as in a host that mounts the app without its
    lifespan; the fixture stops them."""
    app = build_app(TOOL, workers=2, run_key=KEY)
    yield local_client(app)
    app.state.server.close()


def _app(**settings):
    settings.setdefault("run_key", KEY)
    return build_app(TOOL, **settings)


def _wait(client, location, *, until=("queued", "running"), timeout_s=WAIT_S):
    deadline = time.monotonic() + timeout_s
    while True:
        document = client.get(f"/api/v1/{location}").json()
        if document["state"] not in until or time.monotonic() > deadline:
            return document
        time.sleep(0.05)


# --- the routes against the catalog --------------------------------------------------


def test_every_command_has_its_route_and_its_answer_matches_its_catalog(client):
    answered = set()
    for command in TOOL.commands():
        route = command.rest
        if route is None:
            answer = client.get(f"/api/v1/{command.group}/{command.subcommand}")
            assert answer.status_code == 403, command.name
            assert answer.json()["details"]["reason"] == "not_served"
            continue
        assert route.path == f"/api/v1/{command.group}/{command.subcommand}"
        found = _inline_example(command)
        if found is None:
            # every example names a file: the route exists and refuses the path
            given = dict(command.examples[0])
            answer = _call(client, command, given, **{"X-API-Key": KEY})
            assert answer.status_code == 403, (command.name, answer.text[:300])
            assert answer.json()["details"]["reason"] == "local_option"
            continue
        number, example = found
        answer = _call(client, command, example, **{"X-API-Key": KEY})
        assert answer.status_code == 200, (command.name, answer.text[:300])
        envelope = answer.json()
        validator("result-1").validate(envelope)
        assert envelope["command"] == command.name
        assert envelope["computation_version"] == command.computation_version
        result = envelope["result"]
        assert result["schema"] == command.result_schema
        if command.result_schema in NOGAT_DOCUMENTS:
            validator(NOGAT_DOCUMENTS[command.result_schema]).validate(result)
        assert _contains(result, command.example_results[number]), command.name
        answered.add(command.name)
    # a GET, a POST, a long command, one of the network and both keyed ones
    assert {
        "calc add",
        "calc mean",
        "slow count",
        "net fetch",
        "config show",
        "commands batch",
    } <= answered


def test_the_openapi_document_agrees_with_the_catalog(client):
    answer = client.get("/api/v1/openapi.json")
    document = answer.json()
    assert (document["info"]["title"], document["info"]["version"]) == (
        TOOL.title,
        TOOL.version,
    )
    assert document["servers"] == [
        {"url": "../v1", "description": document["servers"][0]["description"]}
    ]
    operations = {
        operation["operationId"]: (path, method)
        for path, item in document["paths"].items()
        for method, operation in item.items()
    }
    for command in TOOL.commands():
        if command.rest is None or command.replaced_by:
            # a replaced command keeps its route, but OpenAPI does not name it
            assert command.operation_id not in operations
            continue
        path, method = operations.pop(command.operation_id)
        assert "/api/v1" + path == command.rest.path
        assert method == command.rest.method.lower()
    assert operations == {
        "toy_server": ("/server", "get"),
        "toy_openapi": ("/openapi.json", "get"),
        "toy_jobs_start": ("/jobs", "post"),
        "toy_jobs_read": ("/jobs/{job_id}", "get"),
        "toy_jobs_result": ("/jobs/{job_id}/result", "get"),
        "toy_jobs_cancel": ("/jobs/{job_id}/cancel", "post"),
    }
    keyed = {
        operation["operationId"]
        for item in document["paths"].values()
        for operation in item.values()
        if "security" in operation
    }
    assert keyed == {"toy_config_show", "toy_commands_batch", "toy_jobs_start"}
    start = document["paths"]["/jobs"]["post"]
    assert start["security"] == [
        {"ApiKey": []},
        {},
        {"ClientKey": []},
    ]
    assert document["security"] == [{}, {"ClientKey": []}]
    client_key = document["components"]["securitySchemes"]["ClientKey"]
    assert (client_key["type"], client_key["scheme"]) == ("http", "bearer")
    assert "keys/toy-front.key" in client_key["description"]
    scheme = document["components"]["securitySchemes"]["ApiKey"]
    assert (scheme["type"], scheme["in"], scheme["name"]) == (
        "apiKey",
        "header",
        "X-API-Key",
    )
    assert "keys/toy-api.key" in scheme["description"]
    assert "TOY_API_KEY_FILE" in scheme["description"]
    assert "hydrolog" not in answer.text.lower()


def test_the_former_route_of_calc_add_answers_with_the_notice_deprecated(client):
    """``calc plus`` is the former name of ``calc add`` and ``addend`` that of its
    option ``b``: the former route and option answer until the toy's ``removed_in``,
    and OpenAPI names only the new route."""
    command = TOOL.get_command("calc add")
    new = _call(client, command, {"a": 1, "b": 2})

    (route,) = command.deprecated_routes
    old = client.request(route.method, route.path, params={"a": 1, "addend": 2})

    assert route.path == "/api/v1/calc/plus"
    assert (old.status_code, new.status_code) == (200, 200)
    assert old.json()["command"] == new.json()["command"] == "calc add"
    assert old.json()["result"] == new.json()["result"]
    assert new.json()["notices"] == []
    assert [(n["code"], n["details"]["name"]) for n in old.json()["notices"]] == [
        ("deprecated", "calc plus"),
        ("deprecated", "addend"),
    ]
    paths = client.get("/api/v1/openapi.json").json()["paths"]
    assert "/calc/add" in paths
    assert not [path for path in paths if "plus" in path]
    (operation,) = paths["/calc/add"].values()
    assert "addend" not in json.dumps(operation.get("parameters", []))


def test_the_server_document_is_nogat_server_1(client):
    document = client.get("/api/v1/server").json()
    validator("server-1").validate(document)
    (service,) = document["services"]
    assert (service["tool"], service["version"]) == ("toy", TOOL.version)
    assert service["api"] == {"1": "../v1"}  # relative: right behind a prefix
    served = [command.group for command in TOOL.listed_commands() if command.rest]
    assert service["capabilities"] == [*dict.fromkeys(served), "jobs"]
    assert "view" not in service["capabilities"]  # its one command is not served
    assert "legacy" not in service["capabilities"]  # its one command is replaced
    assert "gui" not in service
    assert service["attribution"] == list(TOOL.served_lines.lines)
    assert service["terms_notice"] == list(TOOL.served_lines.terms_notice)


def test_the_command_list_gives_each_route_as_served(client):
    answer = client.get("/api/v1/commands/list")
    document = answer.json()["result"]
    validator("command-list-1").validate(document)
    entries = {entry["name"]: entry for entry in document["commands"]}
    assert entries["commands batch"]["rest"]["key"] is True
    assert entries["config show"]["rest"]["key"] is True
    assert entries["view serve"]["rest"] is None
    assert entries["files read"]["rest"] is None
    assert entries["calc mean"]["rest"] == {
        "method": "POST",
        "path": "/api/v1/calc/mean",
        "key": False,
    }
    assert entries["calc add"]["rest"] == {
        "method": "GET",
        "path": "/api/v1/calc/add",
        "key": False,
    }


def test_cli_python_and_rest_give_one_envelope_per_group(client):
    seen = set()
    for command in TOOL.commands():
        found = _inline_example(command)
        if command.group in seen or command.rest is None or found is None:
            continue
        if command.rest.key or command.network:
            continue
        seen.add(command.group)
        _, example = found
        python = TOOL.run_command(command, example).to_dict()
        rest = _call(client, command, example).json()
        out = io.StringIO()
        with redirect_stdout(out):
            line = shlex.split(TOOL.format_command(command, example))[1:]
            code = cli(TOOL, [*line, "--json"])
        assert code == 0, command.name
        printed = json.loads(out.getvalue())
        assert python == rest == printed, command.name
    assert seen == {"calc", "legacy", "slow", "commands"}


@pytest.mark.parametrize(
    ("name", "options", "result"),
    [
        ("calc sum", {"a": 1, "b": 2}, {"sum": 3.0}),
        ("legacy mean", {"values": [1, 2, 3, 6]}, {"mean": 3.0, "count": 4}),
    ],
)
def test_the_route_of_a_replaced_command_answers_with_the_notice_deprecated(
    client, name, options, result
):
    """A command another program replaces keeps its route until the toy's
    ``removed_in``; neither OpenAPI nor the command list names it (ECO-108)."""
    command = TOOL.get_command(name)
    answer = _call(client, command, options)

    assert answer.status_code == 200
    envelope = answer.json()
    assert envelope["command"] == name
    assert _contains(envelope["result"], result)
    assert envelope["notices"][0] == {
        "level": "warning",
        "code": "deprecated",
        "message": (
            f"{name!r} is deprecated: use {command.replaced_by!r}; version "
            f"{TOOL.removed_in} removes it."
        ),
        "details": {
            "name": name,
            "replacement": command.replaced_by,
            "removed_in": TOOL.removed_in,
        },
    }
    path = command.rest.path.removeprefix("/api/v1")
    assert path not in client.get("/api/v1/openapi.json").json()["paths"]
    listed = client.get("/api/v1/commands/list").json()["result"]["commands"]
    assert name not in {entry["name"] for entry in listed}


# --- access, refusals, caching -------------------------------------------------------


def test_a_keyed_command_is_refused_without_the_key(client):
    missing = client.get("/api/v1/config/show")
    assert missing.status_code == 401
    assert missing.headers["www-authenticate"] == "X-API-Key"
    validator("error-1").validate(missing.json())
    assert missing.json()["details"]["reason"] == "api_key_missing"
    assert missing.json()["command"] == "config show"
    wrong = client.get("/api/v1/config/show", headers={"X-API-Key": "nope"})
    assert wrong.status_code == 401
    assert wrong.json()["details"]["reason"] == "api_key_invalid"
    batch = client.post("/api/v1/commands/batch", json={"calls": []})
    assert batch.status_code == 401
    job = client.post(
        "/api/v1/jobs",
        json={"command": "commands batch", "options": {"calls": []}},
    )
    assert job.status_code == 401
    right = client.get("/api/v1/config/show", headers={"X-API-Key": KEY})
    assert right.status_code == 200


def test_a_server_without_a_key_refuses_every_keyed_command():
    with local_client(create_app(TOOL, workers=1)) as made:
        shown = made.get("/api/v1/config/show", headers={"X-API-Key": "x"})
        batch = made.post(
            "/api/v1/commands/batch", json={"calls": []}, headers={"X-API-Key": "x"}
        )
        for answer in (shown, batch):
            assert answer.status_code == 401
            assert answer.json()["details"]["reason"] == "api_key_not_configured"


def test_a_path_option_is_forbidden_and_the_problem_names_the_inline_form(
    client, tmp_path
):
    read = client.post(
        "/api/v1/commands/batch",
        json={"input_file": str(tmp_path / "calls.jsonl")},
        headers={"X-API-Key": KEY},
    )
    assert read.status_code == 403
    assert read.headers["content-type"] == "application/problem+json"
    problem = read.json()
    validator("error-1").validate(problem)
    assert problem["details"]["reason"] == "local_option"
    assert problem["details"]["option"] == "input_file"
    assert ["calls"] in problem["details"]["inline"]
    job = client.post(
        "/api/v1/jobs",
        json={"command": "commands batch", "options": {"input_file": "calls.jsonl"}},
        headers={"X-API-Key": KEY},
    )
    assert job.status_code == 403
    assert job.json()["details"]["reason"] == "local_option"
    target = tmp_path / "hello.txt"
    write = client.post(
        "/api/v1/files/write", json={"text": "hello", "output": str(target)}
    )
    assert write.status_code == 403
    assert write.json()["details"]["option"] == "output"
    assert not target.exists()


def test_problems_follow_accept_language_and_routing_errors_are_problems(client):
    query = {"numerator": "abc", "denominator": 2}
    invalid = client.get(
        "/api/v1/calc/divide", params=query, headers={"Accept-Language": "pl"}
    )
    assert invalid.status_code == 400
    assert invalid.headers["content-language"] == "pl"
    validator("error-1").validate(invalid.json())
    assert invalid.json()["title"] == _registered("validation_error")["title_pl"]
    assert invalid.json()["errors"][0]["pointer"] == "/query/numerator"
    other = client.get(
        "/api/v1/calc/divide", params=query, headers={"Accept-Language": "de, pl;q=0.5"}
    )
    assert other.headers["content-language"] == "en"
    assert other.json()["title"] == _registered("validation_error")["title_en"]
    # the error of a run in a worker, as well
    zero = {"numerator": 1, "denominator": 0}
    failed = client.get(
        "/api/v1/calc/divide", params=zero, headers={"Accept-Language": "pl"}
    )
    entry = _registered("calculation_error")
    assert failed.status_code == entry["http_status"]
    assert failed.headers["content-type"] == "application/problem+json"
    validator("error-1").validate(failed.json())
    assert (failed.json()["code"], failed.json()["title"]) == (
        "calculation_error",
        entry["title_pl"],
    )
    method = client.post("/api/v1/calc/divide", json={})
    assert method.status_code == 405
    assert method.headers["allow"] == "GET, HEAD"
    validator("error-1").validate(method.json())
    assert method.json()["code"] == "method_not_allowed"
    unknown = client.get("/api/v1/no/route")
    assert unknown.status_code == 404
    assert unknown.headers["content-type"] == "application/problem+json"
    validator("error-1").validate(unknown.json())
    assert unknown.json()["details"]["reason"] == "unknown_route"
    # outside the API, without a page: Starlette's plain answer
    outside = client.get("/no/page")
    assert outside.status_code == 404
    assert outside.headers["content-type"].startswith("text/plain")


def test_a_get_answer_is_public_with_an_etag_and_a_post_is_not_stored(client):
    options = {"numerator": 3, "denominator": 1.5}
    first = client.get("/api/v1/calc/divide", params=options)
    assert first.headers["cache-control"] == f"public, max-age={MAX_AGE_S}"
    again = client.get(
        "/api/v1/calc/divide",
        params=options,
        headers={"If-None-Match": first.headers["etag"]},
    )
    assert again.status_code == 304
    posted = client.post("/api/v1/calc/mean", json={"values": [1, 2]})
    assert posted.status_code == 200
    assert posted.headers["cache-control"] == "no-store"
    keyed = client.get("/api/v1/config/show", headers={"X-API-Key": KEY})
    assert keyed.status_code == 200
    assert keyed.headers["cache-control"] == "no-store"


def test_net_fetch_answers_from_the_cache_of_a_day():
    """Each fetch of the worker ``_net_worker`` has an id of its own: an answer with
    the id of an earlier one comes from the cache."""
    now = [1000.0]
    app = _app(workers=1, worker_module=NET, clock=lambda: now[0])
    with local_client(app) as made:
        first = made.get("/api/v1/net/fetch", params={"key": "abc"})
        assert first.status_code == 200, first.text[:300]
        assert first.headers["cache-control"] == "public, max-age=86400"
        fetched = first.json()["result"]["fetch"]
        now[0] += 3600
        second = made.get("/api/v1/net/fetch", params={"key": "abc"})
        assert second.json() == first.json()
        assert second.headers["cache-control"] == "public, max-age=82800"
        assert second.headers["age"] == "3600"
        other = made.get("/api/v1/net/fetch", params={"key": "abd"})
        assert other.json()["result"]["fetch"] != fetched
        now[0] += 82_800
        later = made.get("/api/v1/net/fetch", params={"key": "abc"})
    assert later.status_code == 200
    assert later.json()["result"]["fetch"] != fetched
    assert later.headers["cache-control"] == "public, max-age=86400"


# --- jobs -----------------------------------------------------------------------------


def test_a_long_job_outlasts_the_requests_time_limit():
    app = _app(workers=1, run_timeout_s=0.5)
    with local_client(app) as made:
        options = {"steps": 3, "delay_s": 0.4}
        sync = made.get("/api/v1/slow/count", params=options)
        assert sync.status_code == 200
        validator("result-1").validate(sync.json())
        assert sync.json()["status"] == "cancelled"
        assert [n["code"] for n in sync.json()["notices"]] == ["timeout"]
        started = made.post(
            "/api/v1/jobs", json={"command": "slow count", "options": options}
        )
        assert started.status_code == 202
        location = started.headers["location"]
        assert location == f"jobs/{started.json()['id']}"
        validator("job-1").validate(started.json())
        running = made.get(f"/api/v1/{location}/result")
        assert running.status_code == 409
        assert running.json()["details"]["reason"] == "job_running"
        ended = _wait(made, location)
        validator("job-1").validate(ended)
        assert ended["state"] == "succeeded"
        assert ended["progress"] == {"done": 3, "total": 3}
        result = made.get(f"/api/v1/{location}/result").json()
        assert result["status"] == "ok"
        assert result["result"]["counted"] == 3


def test_a_cancelled_job_ends_cancelled_running_or_queued():
    app = _app(workers=1, job_workers=1)
    with local_client(app) as made:
        running = made.post("/api/v1/jobs", json=LONG).json()
        queued = made.post("/api/v1/jobs", json=LONG).json()
        _wait(made, f"jobs/{running['id']}", until=("queued",))
        for job in (queued, running):
            answer = made.post(f"/api/v1/jobs/{job['id']}/cancel")
            assert answer.status_code == 202
        never = _wait(made, f"jobs/{queued['id']}")
        stopped = _wait(made, f"jobs/{running['id']}")
        for document in (never, stopped):
            validator("job-1").validate(document)
            assert document["state"] == "cancelled"
        assert never["started_at"] is None
        assert stopped["started_at"] is not None
        result = made.get(f"/api/v1/jobs/{running['id']}/result").json()
        assert result["status"] == "cancelled"
        assert [n["code"] for n in result["notices"]] == ["job_cancelled"]


def test_an_ended_job_expires_after_its_hour():
    now = [1000.0]
    app = _app(workers=1, job_keep_s=3600, clock=lambda: now[0])
    with local_client(app) as made:
        started = made.post(
            "/api/v1/jobs", json={"command": "slow count", "options": {"steps": 1}}
        ).json()
        ended = _wait(made, f"jobs/{started['id']}")
        assert ended["state"] == "succeeded"
        now[0] += 3600
        kept = made.get(f"/api/v1/jobs/{started['id']}")
        assert kept.status_code == 200
        now[0] += 1
        expired = made.get(f"/api/v1/jobs/{started['id']}")
        assert expired.status_code == 404
        validator("error-1").validate(expired.json())
        assert expired.json()["details"]["reason"] == "job_expired"
        unknown = made.get("/api/v1/jobs/" + "0" * 32)
        assert unknown.status_code == 404
        assert unknown.json()["details"]["reason"] == "no_job"


def test_the_oldest_results_go_first_when_they_need_too_much_memory(monkeypatch):
    monkeypatch.setattr(_jobs, "RESULTS_BYTES", 1)
    body = {"command": "slow count", "options": {"steps": 1}}
    with local_client(_app(workers=1)) as made:
        first = made.post("/api/v1/jobs", json=body).json()["id"]
        _wait(made, f"jobs/{first}")
        alone = made.get(f"/api/v1/jobs/{first}/result")
        second = made.post("/api/v1/jobs", json=body).json()["id"]
        _wait(made, f"jobs/{second}")
        dropped = made.get(f"/api/v1/jobs/{first}/result")
        job = made.get(f"/api/v1/jobs/{first}")
        last = made.get(f"/api/v1/jobs/{second}/result")

    assert alone.status_code == last.status_code == 200
    assert dropped.status_code == 404
    validator("error-1").validate(dropped.json())
    assert dropped.json()["details"]["reason"] == "job_expired"
    assert job.json()["state"] == "succeeded"


def test_two_active_jobs_per_client_counted_behind_a_trusted_proxy():
    app = _app(workers=1, trusted_proxies="192.0.2.1")
    with local_client(app, client=("192.0.2.1", 50000)) as made:

        def start(address):
            return made.post(
                "/api/v1/jobs", json=LONG, headers={"X-Forwarded-For": address}
            )

        assert start("203.0.113.5").status_code == 202
        assert start("203.0.113.5").status_code == 202
        third = start("203.0.113.5")
        assert third.status_code == 429
        assert third.json()["details"]["reason"] == "job_limit"
        assert int(third.headers["retry-after"]) > 0
        assert start("203.0.113.6").status_code == 202


def test_a_command_that_is_not_long_is_no_job(client):
    answer = client.post("/api/v1/jobs", json={"command": "calc add", "options": {}})
    assert answer.status_code == 400
    assert answer.json()["details"]["reason"] == "not_a_job"


# --- the uptime check (Nogat AGI-6.11) ------------------------------------------------

HEALTHY = {"status": "ok", "app": "toy", "version": TOOL.version}


def test_the_uptime_check_answers_get_and_head_without_a_key(client):
    got = client.get("/health")
    head = client.head("/health")

    for answer in (got, head):
        assert answer.status_code == 200
        assert answer.headers["content-type"] == "application/json"
        assert answer.headers["cache-control"] == "no-store"
    assert got.json() == HEALTHY
    assert head.content == b""
    # at the server's root, not under the API, whose unknown paths stay problems
    beside = client.get("/api/v1/health")
    assert beside.status_code == 404
    assert beside.json()["details"]["reason"] == "unknown_route"


def test_the_uptime_check_is_never_refused_by_the_job_limit():
    app = _app(workers=1, job_limit=1)
    with local_client(app) as made:
        assert made.post("/api/v1/jobs", json=LONG).status_code == 202
        assert made.post("/api/v1/jobs", json=LONG).status_code == 429

        checks = [made.get("/health") for _ in range(50)]
        added = made.get("/api/v1/calc/add", params={"a": 1, "b": 2})

    assert all(check.status_code == 200 for check in checks)
    assert added.json()["result"]["sum"] == 3


def test_the_uptime_check_reads_no_file_and_runs_no_worker(tmp_path):
    """A server whose workers cannot start, whose working directory is gone and whose
    file of jobs is unreadable fails its computations but answers its uptime check."""
    locked = tmp_path / "locked"
    locked.mkdir()
    app = _app(
        workers=1,
        jobs_file=locked / "jobs.json",
        worker_module="tests.integration.server.no_such_worker",
    )
    locked.chmod(0)
    try:
        with local_client(app) as made:
            shutil.rmtree(app.state.server.root)
            added = made.get("/api/v1/calc/add", params={"a": 1, "b": 2})
            check = made.get("/health")
    finally:
        locked.chmod(0o700)

    assert added.status_code >= 500
    assert (check.status_code, check.json()) == (200, HEALTHY)


# --- the API page (Nogat AGI-6.12) ----------------------------------------------------

KIT_SHA256 = {
    "nogat-api-docs.html": (
        "fe84984972658377323e05506081d3f30555bf9e57d3e20cc94930ae85e15c21"
    ),
    "nogat-api-docs.js": (
        "2997cc3b81eb13c6d32a8fa8900e25b3bc5a505f6c9b1ad172b378fb1dfbe236"
    ),
    "nogat-api-docs.css": (
        "7591bfb94d0e336a727fbfc3c4227f49846323290891aa5497d3e8fee2dc5500"
    ),
}
"""The page's files in Nogat's kit 1.6.0 (``design/kit/nogat-kit.json``)."""
API_PAGE = [
    ("", "nogat-api-docs.html", "text/html; charset=utf-8"),
    ("nogat-api-docs.js", "nogat-api-docs.js", "text/javascript; charset=utf-8"),
    ("nogat-api-docs.css", "nogat-api-docs.css", "text/css; charset=utf-8"),
]
"""Each file of the page: its path below ``/api/v1/docs/``, its packaged name and its
``Content-Type``."""


def _packaged(name):
    return files("szkarpawa.server").joinpath("nogat", name).read_bytes()


def _policy(header):
    """Return a ``Content-Security-Policy`` as ``{directive: [source, ...]}``."""
    directives = (part.split() for part in header.split(";") if part.strip())
    return {name: sources for name, *sources in directives}


@pytest.mark.parametrize(("path", "name", "content_type"), API_PAGE)
def test_the_api_page_answers_the_kits_files_as_they_are(
    client, path, name, content_type
):
    got = client.get(f"/api/v1/docs/{path}")
    head = client.head(f"/api/v1/docs/{path}")

    for answer in (got, head):
        assert answer.status_code == 200  # without the key
        assert answer.headers["content-type"] == content_type
        assert answer.headers["cache-control"] == "no-cache"
        assert answer.headers["etag"] == got.headers["etag"]
        policy = _policy(answer.headers["content-security-policy"])
        sources = {source for listed in policy.values() for source in listed}
        assert sources <= {"'self'", "'none'"}  # no other origin
        for needed in ("script-src", "style-src", "connect-src"):
            assert policy.get(needed, policy.get("default-src")) == ["'self'"]
    assert got.content == _packaged(name)
    assert hashlib.sha256(got.content).hexdigest() == KIT_SHA256[name]
    assert head.content == b""


def test_the_api_page_answers_304_to_its_etag(client):
    first = client.get("/api/v1/docs/nogat-api-docs.js")
    tag = first.headers["etag"]

    again = client.get("/api/v1/docs/nogat-api-docs.js", headers={"If-None-Match": tag})
    other = client.get("/api/v1/docs/", headers={"If-None-Match": tag})

    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["cache-control"] == "no-cache"
    assert other.status_code == 200  # each file has its own tag


def test_the_api_pages_path_without_its_slash_answers_308_to_it(client):
    for answer in (
        client.get("/api/v1/docs", follow_redirects=False),
        client.head("/api/v1/docs", follow_redirects=False),
    ):
        assert answer.status_code == 308
        assert answer.headers["location"] == "docs/"
    followed = client.get("/api/v1/docs")
    assert str(followed.url) == "http://localhost/api/v1/docs/"
    assert followed.content == _packaged("nogat-api-docs.html")


def test_the_api_page_is_no_operation_and_its_other_paths_stay_problems(client):
    other = client.get("/api/v1/docs/other")
    written = client.post("/api/v1/docs/")
    paths = client.get("/api/v1/openapi.json").json()["paths"]

    assert other.status_code == 404
    assert other.headers["content-type"] == "application/problem+json"
    assert other.json()["details"]["reason"] == "unknown_route"
    assert written.status_code == 405
    assert written.headers["allow"] == "GET, HEAD"
    assert not [path for path in paths if path.startswith("/docs")]
    # no other documentation page: the server never served one at /docs or /redoc
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404


# --- what a client learns of a failure ------------------------------------------------


FAILING = "tests.integration.server._failing_worker"
HIDDEN = (MODEL, SECRET, "RuntimeError", "FileNotFoundError", "Traceback")


def _logged(caplog, error_id):
    """Return the one record of the server's log under ``error_id``."""
    (record,) = [r for r in caplog.records if error_id in r.getMessage()]
    assert record.levelname == "ERROR"
    return record.getMessage()


def _assert_unexpected(document, caplog, *causes):
    """Check the document of a defect: an id for the client, the cause in the log."""
    validator("error-1").validate(document)
    assert document["code"] == "internal_error"
    assert document["message"] == UNEXPECTED
    error_id = document["details"]["error_id"]
    assert error_id in document["hint"]
    assert not [text for text in HIDDEN if text in json.dumps(document)]
    logged = _logged(caplog, error_id)
    assert "Traceback" in logged
    assert all(cause in logged for cause in causes)


def test_a_defect_answers_an_id_and_its_text_goes_to_the_log_only(caplog):
    with local_client(_app(workers=1, worker_module=FAILING)) as made:
        answer = made.get("/api/v1/calc/add?a=1&b=2")
        job = made.post("/api/v1/jobs", json={"command": "slow count", "options": {}})
        ended = _wait(made, job.headers["location"])
        result = made.get(f"/api/v1/{job.headers['location']}/result")
        batch = made.post(
            "/api/v1/commands/batch",
            json={
                "calls": [
                    {"command": "calc add", "options": {"a": 1, "b": 2}},
                    {"command": "slow count", "options": {}},
                ]
            },
            headers={"X-API-Key": KEY},
        )

    assert answer.status_code == result.status_code == 500
    assert ended["state"] == "failed"
    _assert_unexpected(answer.json(), caplog, MODEL, SECRET)
    _assert_unexpected(result.json(), caplog, MODEL, "FileNotFoundError")
    assert not [text for text in HIDDEN if text in batch.text]
    defect, missing = batch.json()["result"]["results"]
    _assert_unexpected(defect, caplog, MODEL, SECRET)
    _assert_unexpected(missing, caplog, MODEL, "FileNotFoundError")


def test_an_error_a_caller_can_act_on_keeps_its_hint_without_the_servers_paths(caplog):
    with local_client(_app(workers=1, worker_module=FAILING)) as made:
        answer = made.post("/api/v1/calc/mean", json={"values": [1, 2]})

    document = answer.json()
    validator("error-1").validate(document)
    assert document["code"] == "io_error"
    name = ".config/nogat/keys/toy-provider.key"
    assert document["details"] == {"reason": "key_file_open", "path": name}
    written = name.replace("/", os.sep)  # in a sentence a path stays as written
    assert document["hint"] == f"Run chmod 600 {written}."
    assert document["message"] == (
        f"the key file {written} is open to others: set its mode to 0600"
    )
    assert not caplog.records


def test_a_defect_of_the_server_itself_answers_an_id_too(caplog):
    async def broken(request):
        raise RuntimeError(f"cannot map {MODEL}")

    page = Page(routes=[Route("/api/v1x", broken)])
    app = _app(page=page)
    with local_client(app, raise_server_exceptions=False) as made:
        answer = made.get("/api/v1x")

    assert answer.status_code == 500
    _assert_unexpected(answer.json(), caplog, MODEL)


# --- the bodies -----------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/v1/calc/mean", "/api/v1/jobs"])
def test_a_body_of_too_many_values_is_refused(client, path):
    body = b'{"values":[' + b"[]," * (ELEMENTS_MAX // 2) + b"[]]}"
    answer = client.post(
        path, content=body, headers={"Content-Type": "application/json"}
    )

    assert answer.status_code == 400
    validator("error-1").validate(answer.json())
    assert answer.json()["details"] == {
        "reason": "too_many_elements",
        "limit": ELEMENTS_MAX,
    }


def test_the_longest_series_a_body_can_hold_is_computed(client):
    """A time and a reading take 28 bytes: 20 MiB of them stay within the limit."""
    rows = 20 * (1 << 20) // 28
    assert 2 * rows < ELEMENTS_MAX

    answer = client.post("/api/v1/calc/mean", json={"values": [1.5] * 1_400_000})

    assert answer.status_code == 200
    assert answer.json()["result"]["mean"] == 1.5


def test_a_body_larger_than_the_limit_is_refused_declared_or_not():
    def chunks():
        yield b" " * 200

    app = _app(workers=1, body_max_bytes=100)
    json_type = {"Content-Type": "application/json"}
    with local_client(app) as made:
        declared = made.post("/api/v1/calc/mean", content=b" " * 200, headers=json_type)
        streamed = made.post("/api/v1/calc/mean", content=chunks(), headers=json_type)

    for answer in (declared, streamed):
        assert answer.status_code == 400
        assert answer.json()["details"] == {"reason": "too_large", "limit_bytes": 100}


def test_a_large_body_without_a_place_is_told_when_to_come_back(monkeypatch):
    monkeypatch.setattr(_bodies, "LARGE_AT_ONCE", 0)
    monkeypatch.setattr(_bodies, "PLACE_WAIT_S", 0.01)
    large = {"values": [0.123456789] * 100_000}
    with local_client(_app(workers=1)) as made:
        refused = made.post("/api/v1/calc/mean", json=large)
        small = made.post("/api/v1/calc/mean", json={"values": [1, 2]})

    assert small.status_code == 200
    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) > 0
    validator("error-1").validate(refused.json())
    assert refused.json()["code"] == "rate_limited"
    assert refused.json()["details"]["reason"] == "large_bodies"


# --- the answers ----------------------------------------------------------------------


def test_large_answers_take_a_bounded_memory_together(monkeypatch):
    monkeypatch.setattr(_answers, "LARGE_BYTES", 0)
    app = _app(workers=1)
    with local_client(app) as made:
        sent = made.get("/api/v1/calc/add?a=1&b=2")
        left = app.state.server.answers.sending
        monkeypatch.setattr(_answers, "SENDING_BYTES", 0)
        refused = made.get("/api/v1/calc/add?a=1&b=2")

    assert sent.json()["result"]["sum"] == 3
    assert left == 0
    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) > 0
    validator("error-1").validate(refused.json())
    assert refused.json()["details"]["reason"] == "large_answers"


# --- the app's settings ---------------------------------------------------------------


@pytest.mark.parametrize(
    "arguments",
    [
        {"workers": 0},
        {"workers": 1.5},
        {"job_workers": True},
        {"job_limit": 0},
        {"request_limit": 0},
        {"request_window": 0},
        {"run_timeout_s": 0},
        {"job_timeout_s": -1.0},
        {"job_keep_s": 0},
    ],
)
def test_the_app_needs_workers_and_positive_times(arguments):
    with pytest.raises(InvalidParameterError) as raised:
        create_app(TOOL, **arguments)
    assert raised.value.details["option"] == next(iter(arguments))
