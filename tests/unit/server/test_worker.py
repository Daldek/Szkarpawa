"""The worker of the server: one request, one document, no server paths."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from szkarpawa.exceptions import ERROR_CODES
from szkarpawa.server import _worker
from tests.toy import TOOL

ROOT = Path(__file__).resolve().parents[3]
RECORD = ROOT / "tests" / "toy" / "data" / "record.json"
ADD = {"a": 1.5, "b": 2}


@pytest.fixture
def session(tmp_path):
    root = tmp_path / "session"
    (root / "in").mkdir(parents=True)
    (root / "out").mkdir()
    return root.resolve()


def request(command, options, root, check=False):
    return {"command": command, "options": options, "root": str(root), "check": check}


def started(*argv, cwd):
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    return subprocess.Popen(
        [sys.executable, "-m", "szkarpawa.server._worker", *argv],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
        cwd=cwd,
    )


def test_a_run_answers_its_envelope(session):
    reply = _worker.handle(TOOL, request("calc add", ADD, session))

    assert reply["error"] is False
    assert reply["document"]["schema"] == "toy-result/1"
    assert reply["document"]["status"] == "ok"
    assert reply["document"]["inputs"] == ADD


def test_a_failure_answers_its_error_document_in_polish(session):
    reply = _worker.handle(TOOL, request("calc add", {"a": "x", "b": 1}, session))

    assert reply["error"] is True
    assert reply["document"]["schema"] == "toy-error/1"
    assert reply["document"]["code"] == "validation_error"
    assert reply["document"]["title"] == ERROR_CODES["validation_error"].title
    assert reply["document"]["command"] == "calc add"


def test_paths_of_the_session_come_back_relative(session):
    (session / "in" / "record.json").write_bytes(RECORD.read_bytes())
    options = {"text": "hello", "output": str(session / "out" / "hello.txt")}
    source = {"input_file": str(session / "in" / "record.json")}

    written = _worker.handle(TOOL, request("files write", options, session))
    read = _worker.handle(TOOL, request("files read", source, session))

    document = written["document"]
    assert written["error"] is False
    assert document["inputs"]["output"] == "out/hello.txt"
    assert [item["path"] for item in document["result"]["files"]] == ["out/hello.txt"]
    assert (session / "out" / "hello.txt").is_file()
    assert read["error"] is False
    assert read["document"]["inputs"]["input_file"] == "in/record.json"
    for reply in (written, read):
        assert str(session) not in json.dumps(reply["document"])


def test_errors_name_no_server_path(session):
    options = {"input_file": str(session / "in" / "missing.json")}

    reply = _worker.handle(TOOL, request("files read", options, session))

    assert reply["error"] is True
    assert reply["document"]["code"] == "not_found"
    assert str(session) not in json.dumps(reply["document"])
    assert "in/missing.json" in json.dumps(reply["document"])


def test_a_path_outside_the_session_is_forbidden_in_the_worker_too(session, tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_bytes(RECORD.read_bytes())

    reply = _worker.handle(
        TOOL, request("files read", {"input_file": str(outside)}, session)
    )

    assert reply["error"] is True
    assert reply["document"]["code"] == "forbidden"
    assert reply["document"]["details"]["allowed_dirs"] == ["."]


def test_a_check_run_plans_without_writing(session):
    options = {"text": "hello", "output": str(session / "out" / "hello.txt")}

    reply = _worker.handle(TOOL, request("files write", options, session, check=True))

    assert reply["document"]["check"] is True
    assert reply["document"]["result"]["schema"] == "toy-plan/1"
    assert reply["document"]["result"]["targets"][0]["path"] == "out/hello.txt"
    assert not (session / "out" / "hello.txt").exists()


def test_the_progress_of_a_run_reaches_the_callback(session):
    reported = []

    reply = _worker.handle(
        TOOL,
        request("slow count", {"steps": 2}, session),
        lambda done, total: reported.append((done, total)),
    )

    assert reply["document"]["status"] == "ok"
    assert reported == [(0, 2), (1, 2), (2, 2)]


def test_the_worker_process_speaks_its_protocol(session):
    process = started(TOOL.ref, cwd=session)
    assert process.stdin is not None and process.stdout is not None
    try:
        ready = json.loads(process.stdout.readline())
        for command, options in (("calc add", ADD), ("slow count", {"steps": 2})):
            line = json.dumps(request(command, options, session)) + "\n"
            process.stdin.write(line.encode("utf-8"))
        process.stdin.flush()
        lines, documents = [], []
        for _ in range(5):
            lines.append(json.loads(process.stdout.readline()))
            if "size" in lines[-1]:
                size = lines[-1].pop("size")
                documents.append(json.loads(process.stdout.read(size)))
        process.stdin.close()
        code = process.wait(timeout=30)
    finally:
        process.kill()
        process.wait()

    assert ready["ready"] is True
    # The worker gives its own process id: the process started here, unless that is the
    # python.exe of a Windows venv, a launcher that runs the interpreter as its child
    base = getattr(sys, "_base_executable", sys.executable)
    if sys.platform != "win32" or sys.executable == base:
        assert ready["pid"] == process.pid
    head, *progress, last = lines
    added, counted = documents
    assert head == last == {"error": False, "status": "ok", "check": False}
    assert added["command"] == "calc add"
    assert [line["progress"] for line in progress] == [
        {"done": 0, "total": 2},
        {"done": 1, "total": 2},
        {"done": 2, "total": 2},
    ]
    assert counted["result"]["counted"] == 2
    assert code == 0


def test_a_result_too_large_to_send_is_refused(session, monkeypatch):
    monkeypatch.setattr(_worker, "RESULT_MAX_BYTES", 100)
    asked = request("calc add", ADD, session)
    reply = _worker.handle(TOOL, asked)

    document = json.loads(_worker._answer(TOOL, asked, reply))

    assert reply["error"] is True
    assert document["code"] == "validation_error"
    assert document["details"]["reason"] == "result_too_large"
    assert document["details"]["limit_bytes"] == 100


def test_a_worker_whose_tool_does_not_import_ends_before_it_is_ready(tmp_path):
    process = started("tests.no_such_module:TOOL", cwd=tmp_path)
    try:
        out, _ = process.communicate(timeout=60)
    finally:
        process.kill()

    assert out == b""
    assert process.returncode != 0


@pytest.mark.skipif(sys.platform != "linux", reason="Linux chooses by a score")
def test_a_worker_is_ended_before_the_server_when_memory_runs_out():
    script = (
        "from pathlib import Path\n"
        "from szkarpawa.server._worker import _limit_memory\n"
        "_limit_memory()\n"
        "print(Path('/proc/self/oom_score_adj').read_text())\n"
    )
    shown = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    ).stdout

    assert int(shown) == 1000


@pytest.mark.skipif(sys.platform == "win32", reason="RLIMIT_AS is POSIX")
def test_a_worker_caps_its_address_space():
    script = (
        "import resource\n"
        "from szkarpawa.server._worker import _limit_memory\n"
        "_limit_memory()\n"
        "print(resource.getrlimit(resource.RLIMIT_AS)[0])\n"
    )
    shown = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    ).stdout

    if sys.platform == "darwin" and int(shown) != _worker.MEMORY_LIMIT_BYTES:
        pytest.skip("macOS refused the cap (best effort there)")
    assert int(shown) == 2 * 2**30
