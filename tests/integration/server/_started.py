"""A server of the tests as a process of its own, as an operator starts it.

``test_serve.py`` and ``test_page.py`` start ``serve`` with the repository on
``PYTHONPATH`` (for ``tests.toy``), wait for its record ``start`` on standard error,
ask it over HTTP, stop it with a signal and read the logs it keeps.
"""

import contextlib
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
START_TIMEOUT_S = 20
STOP_TIMEOUT_S = 20

posix_signals = pytest.mark.skipif(
    sys.platform == "win32",
    reason="SIGINT and SIGTERM are POSIX signals; Windows stops a console with Ctrl+C",
)


class Started:
    """A server process, the address of its record ``start`` and its standard error.

    Its temporary directory and working directory are ``tmp_path``, its logs go to
    ``state_dir`` (``TOY_STATE_DIR``).
    """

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
    """Return a TCP port of ``127.0.0.1`` that nothing listens on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def log_records(directory, kind):
    """Return the records of ``<directory>/<kind>-*.jsonl``, in order."""
    return [
        json.loads(line)
        for path in sorted(directory.glob(f"{kind}-*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def get(url):
    """Return the status, headers and body of ``GET url``."""
    with urllib.request.urlopen(url, timeout=STOP_TIMEOUT_S) as response:
        return response.status, response.headers, response.read()
