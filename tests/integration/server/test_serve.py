"""The standalone server: ``toy server`` answers, stops on a signal with exit 0, keeps
Nogat's logs (DEV-12.4 to DEV-12.9), and refuses a port in use, an unknown host and a
missing extra.

Ported from Hydrolog's ``tests/integration/gui/test_serve.py``: the server without a
page, which is all nogat-core serves; the GUI's page, its stylesheet and security
headers, its terms and its public mode are Hydrolog's.
"""

import contextlib
import json
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("uvicorn")

from nogat_core.exceptions import (  # noqa: E402
    ConflictError,
    InvalidParameterError,
    MissingDependencyError,
)
from nogat_core.schemas import validator  # noqa: E402
from nogat_core.server import create_app, loopback, serve, url_of  # noqa: E402
from tests.toy import TOOL  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
SERVE = (
    "import json\n"
    "from nogat_core.server import serve\n"
    "from tests.toy import TOOL\n"
    "print(json.dumps(serve(TOOL, host='127.0.0.1', port=0, open_browser=False)))\n"
)
PROGRAM = [sys.executable, "-m", "tests.toy", "server"]
"""``toy server``: the toy's program, run from the repository."""
TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
START_TIMEOUT_S = 20
STOP_TIMEOUT_S = 20
RECORD = validator("record-1")

posix_signals = pytest.mark.skipif(
    sys.platform == "win32",
    reason="SIGINT and SIGTERM are POSIX signals; Windows stops a console with Ctrl+C",
)


@pytest.fixture
def state_dir(tmp_path_factory):
    """The server's ``state_dir``, outside its working and temporary directory."""
    return tmp_path_factory.mktemp("state")


class Started:
    """A server process, the address of its record ``start`` and its standard error."""

    def __init__(self, argv, tmp_path, state_dir):
        environment = {
            **os.environ,
            "TMPDIR": str(tmp_path),
            "TOY_STATE_DIR": str(state_dir),
            "PYTHONPATH": str(ROOT),
        }
        self.process = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=environment,
            cwd=tmp_path,
        )
        self.stderr = []
        lines = queue.Queue()

        def read():
            for line in self.process.stderr:
                self.stderr.append(line)
                lines.put(line)
            lines.put(None)

        self._reader = threading.Thread(target=read, daemon=True)
        self._reader.start()
        while True:
            try:
                line = lines.get(timeout=START_TIMEOUT_S)
            except queue.Empty:
                self.process.kill()
                pytest.fail(f"the server did not announce itself: {self.stderr}")
            if line is None:
                pytest.fail(f"the server ended: {self.stderr}")
            with contextlib.suppress(ValueError):
                record = json.loads(line)
                if record.get("event") == "start":
                    self.url = record["settings"]["url"]
                    return

    def stop(self, number):
        """Send the signal; return standard output once the process has ended."""
        try:
            self.process.send_signal(number)
            self.process.wait(timeout=STOP_TIMEOUT_S)
            out = self.process.stdout.read()
            self._reader.join(timeout=STOP_TIMEOUT_S)
        finally:
            self.process.kill()
        return out


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def log_records(state_dir, kind):
    """Return the records of ``<state_dir>/toy/logs/<kind>-*.jsonl``, in order."""
    return [
        json.loads(line)
        for path in sorted((state_dir / "toy" / "logs").glob(f"{kind}-*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def get(url):
    with urllib.request.urlopen(url, timeout=STOP_TIMEOUT_S) as response:
        return response.status, response.headers, response.read()


@posix_signals
@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGINT], ids=lambda s: s.name)
def test_the_server_answers_and_a_signal_stops_it_with_exit_0(
    tmp_path, state_dir, stop
):
    server = Started([sys.executable, "-c", SERVE], tmp_path, state_dir)
    process, url = server.process, server.url
    try:
        status, _, body = get(url + "api/v1/server")
        added, _, envelope = get(url + "api/v1/calc/add?a=1.5&b=2")
    finally:
        out = server.stop(stop)

    assert (status, added) == (200, 200)
    (service,) = json.loads(body)["services"]
    assert service["tool"] == "toy"
    assert "gui" not in service
    assert json.loads(envelope)["result"]["sum"] == 3.5
    assert process.returncode == 0
    times = json.loads(out)
    assert times["url"] == url
    assert TIMESTAMP.match(times["started_at"])
    assert TIMESTAMP.match(times["stopped_at"])
    assert list(tmp_path.iterdir()) == []  # the server's directory went with it


@posix_signals
def test_toy_server_logs_to_files_and_prints_only_its_lifecycle(tmp_path, state_dir):
    port = free_port()

    server = Started([*PROGRAM, "--port", str(port)], tmp_path, state_dir)
    process, url = server.process, server.url
    try:
        status, headers, _ = get(url + "api/v1/net/fetch?key=abc")
        listed, _, _ = get(url + "api/v1/commands/list")
    finally:
        out = server.stop(signal.SIGTERM)

    assert url == f"http://127.0.0.1:{port}/"
    assert (status, listed) == (200, 200)
    assert "x-request-id" not in {name.lower() for name in headers}
    assert process.returncode == 0
    assert out == ""
    printed = [json.loads(line) for line in server.stderr]
    assert [(r["kind"], r["event"]) for r in printed] == [
        ("lifecycle", "start"),
        ("lifecycle", "stop"),
    ]
    assert printed[0]["settings"] == {"url": url, "public": False}
    assert log_records(state_dir, "lifecycle") == printed
    access = log_records(state_dir, "access")
    for record in [*printed, *access]:
        RECORD.validate(record)
    # the value of a secret's parameter (``key``) stays out of the log
    assert [(r["method"], r["path"], r["status"]) for r in access] == [
        ("GET", "/api/v1/net/fetch?key=", 200),
        ("GET", "/api/v1/commands/list", 200),
    ]
    assert {r["agent"] for r in access} == {"script"}


@posix_signals
def test_warnings_before_the_log_starts_go_to_the_app_log_not_to_stderr(
    tmp_path, state_dir
):
    """DEV-12.7: the warning of a host beyond loopback (``toy server``) and that of
    building the app (an unreadable file of the active jobs) are app records, never
    plain lines."""
    jobs = state_dir / "toy" / "jobs.json"
    jobs.parent.mkdir(parents=True)
    jobs.write_text("{not json", encoding="utf-8")
    port = free_port()
    argv = [*PROGRAM, "--host", "0.0.0.0", "--port", str(port)]

    server = Started(argv, tmp_path, state_dir)
    try:  # an answer: uvicorn serves and stops on the signal
        status, _, _ = get(f"http://127.0.0.1:{port}/api/v1/server")
    finally:
        server.stop(signal.SIGTERM)

    assert status == 200
    assert server.process.returncode == 0
    printed = [json.loads(line) for line in server.stderr]
    assert [(r["kind"], r["event"]) for r in printed] == [
        ("lifecycle", "start"),
        ("lifecycle", "stop"),
    ]
    held = log_records(state_dir, "app")
    for record in held:
        RECORD.validate(record)
    assert [(r["level"], r["event"]) for r in held] == [
        ("warning", "exposed_without_auth"),
        ("warning", "nogat_core.server._jobs"),
    ]


def test_a_port_in_use_is_a_conflict():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]

        with pytest.raises(ConflictError) as raised:
            serve(TOOL, host="127.0.0.1", port=port, open_browser=False)

    assert raised.value.code == "conflict"
    assert raised.value.details == {
        "reason": "port_in_use",
        "host": "127.0.0.1",
        "port": port,
    }


def test_a_host_that_does_not_resolve_is_a_validation_error():
    with pytest.raises(InvalidParameterError) as raised:
        serve(TOOL, host="no-such-host.invalid", port=0, open_browser=False)

    assert raised.value.code == "validation_error"
    assert raised.value.details["option"] == "host"
    assert raised.value.details["reason"] == "invalid_host"


@pytest.mark.parametrize("module", ["starlette", "uvicorn"])
def test_without_the_extra_the_server_says_how_to_install_it(monkeypatch, module):
    monkeypatch.setitem(sys.modules, module, None)

    for start in (
        lambda: serve(TOOL, host="127.0.0.1", port=0, open_browser=False),
        lambda: create_app(TOOL),
    ):
        with pytest.raises(MissingDependencyError) as raised:
            start()
        assert raised.value.hint == 'pip install "nogat-core[server]"'
        assert raised.value.details == {"extra": "server", "module": module}


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:8070/"),
        ("localhost", "http://localhost:8070/"),
        ("::1", "http://[::1]:8070/"),
    ],
)
def test_the_address_of_the_server(host, url):
    assert url_of(host, 8070) == url


@pytest.mark.parametrize(
    ("host", "only_here"),
    [
        ("127.0.0.1", True),
        ("127.8.9.10", True),
        ("localhost", True),
        ("LocalHost", True),
        ("::1", True),
        ("0.0.0.0", False),
        ("::", False),
        ("192.0.2.7", False),
        ("example.org", False),
    ],
)
def test_loopback_is_a_host_reachable_from_this_computer_only(host, only_here):
    assert loopback(host) is only_here
