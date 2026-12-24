"""The tool's server behind Tuga's layer (Nogat AGI-6.8 to AGI-6.13).

Its keys from their files, the clients of a key file and their limits, the refusals, the
cache of the provider's answers in both modes of the server, and Tuga's conformance
suite on the toy tool. The key files are those of the test (``keys`` of ``conftest``).
"""

from concurrent.futures import ThreadPoolExecutor

import pytest

pytest.importorskip("starlette")

from starlette.responses import PlainTextResponse  # noqa: E402
from starlette.routing import Route  # noqa: E402
from tuga.testing import CASES, Server, assert_conforms  # noqa: E402

from szkarpawa import SzkarpawaError  # noqa: E402
from szkarpawa.server import Page, create_app  # noqa: E402
from szkarpawa.server._app import build_app  # noqa: E402
from tests.integration.server import _keyed_net  # noqa: E402
from tests.integration.server._client import local_client  # noqa: E402
from tests.toy import TOOL  # noqa: E402

FRONT, FRONT_NEW, OTHER = "1a" * 32, "2b" * 32, "3c" * 32
RUN = "4d" * 32
NET = "tests.integration.server._net_worker"
LONG = {"command": "slow count", "options": {"steps": 100, "delay_s": 1}}
KEYED = {"command": "commands batch", "options": {"calls": []}}
KEYED_ROUTES = [("GET", "/api/v1/config/show"), ("POST", "/api/v1/commands/batch")]


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)
    return path


def _bearer(key, **headers):
    return {"Authorization": f"Bearer {key}", **headers}


@pytest.fixture
def make_client():
    """Yield ``make_client(**settings)``: clients of the toy's server, one worker each,
    which reads the key files the test has written."""
    apps = []

    def make(tool=TOOL, build=create_app, **settings):
        app = build(tool, workers=1, **settings)
        apps.append(app)
        return local_client(app)

    yield make
    for app in apps:
        app.state.server.close()


# --- the key files --------------------------------------------------------------------


@pytest.mark.parametrize("places", [("fixed",), ("named",), ("fixed", "named")])
def test_the_clients_keys_come_from_the_fixed_file_first(
    keys, tmp_path, monkeypatch, make_client, places
):
    if "fixed" in places:
        _write(keys / "toy-front.key", f"latarnik {FRONT}\n")
    if "named" in places:
        named = _write(tmp_path / "front", f"latarnik {OTHER}\n")
        monkeypatch.setenv("TOY_FRONT_KEY_FILE", str(named))
    client = make_client()

    statuses = {
        key: client.get("/api/v1/server", headers=_bearer(key)).status_code
        for key in (FRONT, OTHER)
    }

    known = FRONT if "fixed" in places else OTHER
    assert statuses == {key: 200 if key == known else 401 for key in (FRONT, OTHER)}


@pytest.mark.parametrize("places", [("fixed",), ("named",), ("fixed", "named")])
def test_the_run_key_comes_from_the_fixed_file_first(
    keys, tmp_path, monkeypatch, make_client, places
):
    if "fixed" in places:
        _write(keys / "toy-api.key", f"{RUN}\n")
    if "named" in places:
        monkeypatch.setenv(
            "TOY_API_KEY_FILE", str(_write(tmp_path / "api", f"{OTHER}\n"))
        )
    client = make_client()

    statuses = {
        key: client.get("/api/v1/config/show", headers={"X-API-Key": key}).status_code
        for key in (RUN, OTHER)
    }

    known = RUN if "fixed" in places else OTHER
    assert statuses == {key: 200 if key == known else 401 for key in (RUN, OTHER)}


@pytest.mark.parametrize("name", ["TOY_FRONT_KEY", "TOY_API_KEY"])
def test_a_key_in_the_environment_stops_the_start_and_is_not_shown(
    keys, monkeypatch, name
):
    _write(keys / "toy-front.key", f"latarnik {FRONT}\n")
    _write(keys / "toy-api.key", RUN)
    monkeypatch.setenv(name, OTHER)

    with pytest.raises(SzkarpawaError) as raised:
        create_app(TOOL)

    assert raised.value.code == "validation_error"
    assert raised.value.details == {
        "reason": "credential_in_environment",
        "variable": name,
    }
    assert OTHER not in str(raised.value)


@pytest.mark.parametrize("name", ["TOY_FRONT_KEY_FILE", "TOY_API_KEY_FILE"])
def test_a_blank_variable_of_a_key_file_stops_the_start(monkeypatch, name):
    monkeypatch.setenv(name, " ")

    with pytest.raises(SzkarpawaError) as raised:
        create_app(TOOL)

    assert raised.value.details["reason"] == "key_file_unnamed"


# --- the clients of a key file --------------------------------------------------------


def test_each_client_is_accepted_and_limited_apart(keys, make_client):
    _write(keys / "toy-front.key", f"latarnik {FRONT}\nhydrolog {OTHER}\n")
    client = make_client(request_limit=2, job_limit=1)

    def server(key):
        return client.get("/api/v1/server", headers=_bearer(key)).status_code

    assert [server(FRONT) for _ in range(3)] == [200, 200, 429]
    assert server(OTHER) == 200


def test_the_jobs_of_each_client_are_limited_apart(keys, make_client):
    _write(keys / "toy-front.key", f"latarnik {FRONT}\nhydrolog {OTHER}\n")
    client = make_client(job_limit=1)

    def start(key):
        return client.post("/api/v1/jobs", json=LONG, headers=_bearer(key))

    first, second, other = start(FRONT), start(FRONT), start(OTHER)
    job = f"/api/v1/{first.headers['location']}"
    client.post(f"{job}/cancel", headers=_bearer(FRONT))
    while client.get(job, headers=_bearer(FRONT)).json()["state"] == "running":
        pass
    again = start(FRONT)

    assert [a.status_code for a in (first, second, other)] == [202, 429, 202]
    assert second.json()["details"] == {"reason": "job_limit", "limit": 1}
    assert second.headers["retry-after"]
    assert again.status_code == 202  # the ended job gave its place back


def test_a_client_has_two_keys_until_the_old_one_is_removed(keys, make_client):
    path = keys / "toy-front.key"
    _write(path, f"latarnik {FRONT}\nlatarnik {FRONT_NEW}\n")
    during = make_client()
    _write(path, f"latarnik {FRONT_NEW}\n")
    after = make_client()

    def statuses(client):
        return [
            client.get("/api/v1/calc/add?a=1&b=2", headers=_bearer(key)).status_code
            for key in (FRONT, FRONT_NEW)
        ]

    assert statuses(during) == [200, 200]
    assert statuses(after) == [401, 200]


def test_with_a_key_file_only_health_answers_without_a_key(keys, make_client):
    _write(keys / "toy-front.key", f"latarnik {FRONT}\n")
    client = make_client()

    missing = [
        client.get(path)
        for path in ("/", "/api/v1/server", "/api/v1/calc/add?a=1&b=2", "/api/v1/docs/")
    ]

    assert {answer.status_code for answer in missing} == {401}
    reasons = {answer.json()["details"]["reason"] for answer in missing}
    assert reasons == {"front_key_missing"}
    assert client.get("/health").status_code == 200


def test_a_client_with_a_key_starts_no_keyed_run(keys, make_client):
    """Neither by a route, a job nor the run key itself; the refusal keeps the fields of
    ``toy-error/1``."""
    _write(keys / "toy-front.key", f"latarnik {FRONT}\n")
    _write(keys / "toy-api.key", RUN)
    client = make_client()
    headers = _bearer(FRONT, **{"X-API-Key": RUN})

    answers = [
        client.request(
            method, path, json=None if method == "GET" else {}, headers=headers
        )
        for method, path in KEYED_ROUTES
    ]
    answers.append(client.post("/api/v1/jobs", json=KEYED, headers=headers))

    for answer in answers:
        assert answer.status_code == 403
        problem = answer.json()
        assert problem["details"]["reason"] == "public_read_only"
        assert problem["schema"] == "toy-error/1"
        assert problem["message"] == problem["detail"]
        assert problem["exit_code"] == 12


def test_a_forged_address_gives_nobody_another_limit(keys, make_client):
    alone = make_client(request_limit=2)
    _write(keys / "toy-front.key", f"latarnik {FRONT}\n")
    behind = make_client(request_limit=2)

    for client, headers in ((alone, {}), (behind, _bearer(FRONT))):
        statuses = [
            client.get(
                "/api/v1/server", headers={**headers, "X-Forwarded-For": f"192.0.2.{n}"}
            ).status_code
            for n in range(3)
        ]
        assert statuses == [200, 200, 429]


# --- the hosts, other sites and answers -----------------------------------------------


def test_the_server_answers_for_the_hosts_of_its_settings(monkeypatch, make_client):
    monkeypatch.setenv("TOY_HOSTS", "toy.example, https://toy.example.org/")
    client = make_client(hosts=["http://192.0.2.5:8070/"])

    statuses = {
        host: client.get("/api/v1/server", headers={"Host": host}).status_code
        for host in ("toy.example", "toy.example.org", "192.0.2.5:8070", "evil.example")
    }

    assert list(statuses.values()) == [200, 200, 200, 403]


def test_a_gui_is_not_limited_and_answers_for_the_addresses_of_the_deployment(
    monkeypatch, tmp_path, make_client
):
    """One opening of a page asks for more files than the limit of a program."""
    settings = tmp_path / "nogat.toml"
    settings.write_text('[nogat.gui]\ntoy = "https://toy.example/"\nother = "/o/"\n')
    monkeypatch.setenv("NOGAT_CONFIG", str(settings))
    client = make_client(page=Page(routes=[]), request_limit=2)

    statuses = [
        client.get("/api/v1/server", headers={"Host": "toy.example"}).status_code
        for _ in range(5)
    ]

    assert statuses == [200] * 5


def test_with_a_key_file_a_gui_limits_each_key_on_the_api_alone(keys, make_client):
    _write(keys / "toy-front.key", f"latarnik {FRONT}\nhydrolog {OTHER}\n")
    files = [Route("/page.js", lambda request: PlainTextResponse("page"))]
    client = make_client(page=Page(routes=files), request_limit=2)

    def ask(path, key=FRONT):
        return client.get(path, headers=_bearer(key))

    assert [ask("/page.js").status_code for _ in range(4)] == [200] * 4
    answers = [ask("/api/v1/server") for _ in range(3)]
    assert [answer.status_code for answer in answers] == [200, 200, 429]
    assert answers[2].json()["details"]["reason"] == "request_limit"
    assert ask("/page.js").status_code == 200
    assert ask("/api/v1/server", OTHER).status_code == 200


def test_a_page_of_another_site_starts_no_computation(make_client):
    client = make_client()
    body = {"values": [1, 2]}

    own = client.post(
        "/api/v1/calc/mean", json=body, headers={"Origin": "http://localhost:8070"}
    )
    other = client.post(
        "/api/v1/calc/mean", json=body, headers={"Origin": "http://evil.example"}
    )
    simple = client.post(
        "/api/v1/calc/mean", content=b"{}", headers={"Content-Type": "text/plain"}
    )

    assert own.status_code == 200
    assert (other.status_code, other.json()["details"]["reason"]) == (403, "cross_site")
    assert (simple.status_code, simple.json()["details"]["reason"]) == (
        400,
        "content_type",
    )


@pytest.mark.parametrize(
    "settings", [{"hosts": ["not a host"]}, {"trusted_proxies": "*"}]
)
def test_a_setting_the_layer_cannot_use_stops_the_start(settings):
    with pytest.raises(SzkarpawaError) as raised:
        create_app(TOOL, **settings)

    assert raised.value.code == "validation_error"


def test_every_answer_forbids_guessing_its_type(make_client):
    client = make_client()

    for path in ("/health", "/api/v1/server", "/api/v1/docs/", "/api/v1/nope", "/nope"):
        answer = client.get(path)
        assert answer.headers.get_list("x-content-type-options") == ["nosniff"], path


# --- the provider's answers -----------------------------------------------------------


@pytest.mark.parametrize("front", [False, True], ids=["no key file", "key file"])
def test_a_network_command_asks_its_provider_once_for_two_requests(
    keys, make_client, front
):
    if front:
        _write(keys / "toy-front.key", f"latarnik {FRONT}\nhydrolog {OTHER}\n")
    settings = {"worker_module": NET}
    if front:
        from tuga import client_keys

        settings["clients"] = client_keys("toy")
    client = make_client(build=build_app, **settings)
    headers = [_bearer(FRONT), _bearer(OTHER)] if front else [{}, {}]

    with client, ThreadPoolExecutor(2) as pool:
        together = list(
            pool.map(
                lambda sent: client.get("/api/v1/net/fetch?key=abc", headers=sent),
                headers,
            )
        )
        later = client.get("/api/v1/net/fetch?key=abc", headers=headers[0])

    answers = [*together, later]
    assert {answer.status_code for answer in answers} == {200}
    assert len({answer.json()["result"]["fetch"] for answer in answers}) == 1
    assert later.headers["cache-control"].startswith("public, max-age=86")


def test_a_keyed_network_command_runs_each_time_and_is_not_stored(make_client):
    """Its operator's run may write: the cache is for what the public may ask."""
    client = make_client(
        tool=_keyed_net.TOOL, build=build_app, worker_module=NET, run_key=RUN
    )

    answers = [
        client.get("/api/v1/net/fetch?key=abc", headers={"X-API-Key": RUN})
        for _ in range(2)
    ]

    assert len({answer.json()["result"]["fetch"] for answer in answers}) == 2
    assert {answer.headers["cache-control"] for answer in answers} == {"no-store"}


# --- Tuga's conformance suite ---------------------------------------------------------


def test_the_server_conforms_to_agi_6(keys, tmp_path):
    from szkarpawa.nogat_logging import ServerLog

    logs = tmp_path / "logs"
    _write(keys / "toy-api.key", RUN)
    local = create_app(TOOL, workers=1)
    _write(keys / "toy-front.key", f"latarnik {FRONT}\nlatarnik {FRONT_NEW}\n")
    log = ServerLog("toy", TOOL.version, logs)
    front = create_app(TOOL, workers=1, log=log)

    report = assert_conforms(
        Server(
            app=front,
            keys=(FRONT, FRONT_NEW),
            local=local,
            run_key=RUN,
            job=LONG,
            keyed_job=KEYED,
            logs=logs,
        )
    )

    assert list(logs.glob("access-*.jsonl"))
    assert set(report.skipped) == {
        "health_failed",
        "forwarded_host",
        "forwarded_prefix",
    }
    assert len(report.results) == len(CASES)
