"""Warm worker processes of a tool's server: one queue of runs.

A :class:`Runner` keeps ``workers`` processes of :mod:`szkarpawa.server._worker`
(``python -m szkarpawa.server._worker <tool.ref>``), each driven by a thread of its
own, and one first-in, first-out queue of runs. A run may name a channel: a newer run
of the same channel ends an older one that is still queued with the ``cancelled``
envelope and the notice ``superseded``; one that already runs finishes. A run longer
than its time limit (the job's own, else ``timeout_s``) kills its worker, which is
replaced; the run ends ``cancelled`` with the notice ``timeout``. :meth:`Runner.cancel`
ends a queued run at once and kills the worker of a running one; either ends
``cancelled`` with the notice ``job_cancelled``. A worker that dies during a run is
replaced too, and the run ends with ``internal_error``. The cause of an unexpected
failure comes beside the document of the run and goes to the log, under the
``error_id`` the document has (:mod:`szkarpawa._remote`). A worker may report the
progress of a run (``commands batch``), which reaches the run's ``progress`` callback.

Threads, not processes, wait for the workers, so a :class:`~concurrent.futures.Future`
carries each outcome to any event loop (``asyncio.wrap_future``); cancelling the
future of a queued run (the client went away) drops the run.
"""

from __future__ import annotations

import contextlib
import dataclasses
import importlib.util
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Hashable, Mapping
from concurrent.futures import Future, InvalidStateError
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from szkarpawa._remote import Failure, log_failures
from szkarpawa.catalog.envelope import result_schema
from szkarpawa.catalog.notices import FRAMEWORK_NOTICES
from szkarpawa.exceptions import SzkarpawaError, error_document

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "POLL_S",
    "START_TIMEOUT_S",
    "THREAD_VARIABLES",
    "WORKER_MODULE",
    "Job",
    "Outcome",
    "Progress",
    "Runner",
    "cancelled",
    "cancelled_notice",
    "superseded_notice",
    "timeout_notice",
]

WORKER_MODULE: Final = "szkarpawa.server._worker"
"""The module a worker process runs (``python -m``), with the tool's ``ref``."""
THREAD_VARIABLES: Final[tuple[str, ...]] = (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
)
"""Set to 1 for the workers: one thread of numerical code each."""
START_TIMEOUT_S: Final = 120.0
"""How long a new worker may take to import its libraries [s]."""
POLL_S: Final = 0.1
"""How often a thread waiting for its worker looks for a cancellation [s]."""

_LOG = logging.getLogger(__name__)
_STOP_TIMEOUT_S = 10.0

Progress = Callable[[int, int | None], None]
"""A callback of the progress of a run: ``(done, total)``."""


@dataclass(frozen=True)
class Job:
    """One run of a catalog command.

    Attributes
    ----------
    command : str
        Catalog name (``"calc add"``).
    options : Mapping
        The options, paths already absolute inside ``root``. A queued run keeps only
        their JSON text, which takes a fraction of the memory.
    root : str
        The one allowed directory of the run.
    check : bool
        Plan the command instead of running it.
    timeout_s : float or None
        The run's own time limit [s]; ``None`` takes the runner's.
    """

    command: str
    options: Mapping[str, Any]
    root: str
    check: bool = False
    timeout_s: float | None = None


@dataclass(frozen=True)
class Outcome:
    """How a run ended: an envelope (also ``cancelled``) or an error document.

    Attributes
    ----------
    text : bytes
        The document as compact UTF-8 JSON, a tenth of the memory of its objects.
    error : bool
        It is an error document.
    status : str or None
        ``status`` of the envelope; the ``code`` of an error document.
    check : bool
        It is the envelope of a plan.
    """

    text: bytes
    error: bool = False
    status: str | None = None
    check: bool = False

    @classmethod
    def of(cls, document: Mapping[str, Any], *, error: bool = False) -> Outcome:
        """Return the outcome of a document the server made itself."""
        text = json.dumps(
            document, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
        status = document.get("code" if error else "status")
        return cls(text.encode("utf-8"), error, status, bool(document.get("check")))

    @property
    def document(self) -> dict[str, Any]:
        """The document, parsed anew."""
        parsed: dict[str, Any] = json.loads(self.text)
        return parsed


def superseded_notice() -> dict[str, Any]:
    """Return the notice of a run replaced by a newer one of its channel.

    Returns
    -------
    dict
        The notice ``superseded``.
    """
    return FRAMEWORK_NOTICES.notice("superseded").to_dict()


def timeout_notice(timeout_s: float) -> dict[str, Any]:
    """Return the notice of a run stopped after ``timeout_s`` seconds.

    Parameters
    ----------
    timeout_s : float
        The time limit of the run [s].

    Returns
    -------
    dict
        The notice ``timeout``.
    """
    return FRAMEWORK_NOTICES.notice("timeout", timeout_s=timeout_s).to_dict()


def cancelled_notice() -> dict[str, Any]:
    """Return the notice of a run its client cancelled.

    Returns
    -------
    dict
        The notice ``job_cancelled``.
    """
    return FRAMEWORK_NOTICES.notice("job_cancelled").to_dict()


def cancelled(tool: Tool, job: Job, notice: Mapping[str, Any]) -> Outcome:
    """Return the ``cancelled`` envelope of ``job`` with its one notice (AGI-4.2).

    Parameters
    ----------
    tool : Tool
        The tool whose command the run is (``tool`` and ``version`` of the envelope).
    job : Job
        The run.
    notice : Mapping
        Why it ended (``superseded``, ``timeout``, ``job_cancelled``).

    Returns
    -------
    Outcome
        The ``<tool>-result/1`` envelope with ``status`` ``cancelled`` and no result.
    """
    return Outcome.of(
        {
            "schema": result_schema(tool.name),
            "tool": tool.name,
            "version": tool.version,
            "command": job.command,
            "check": job.check,
            "status": "cancelled",
            "result": None,
            "notices": [dict(notice)],
        }
    )


def _failed(tool: Tool, job: Job, exc: SzkarpawaError) -> Outcome:
    document = error_document(exc, job.command, "pl", tool=tool.name)
    return Outcome.of(document, error=True)


def _stopped(tool: Tool, job: Job) -> Outcome:
    return _failed(
        tool,
        job,
        SzkarpawaError("The server stopped before the run ended", code="terminated"),
    )


def _resolve(future: Future[Outcome], outcome: Outcome) -> None:
    """Give ``future`` its outcome unless it already has one or was cancelled."""
    with contextlib.suppress(InvalidStateError):
        future.set_result(outcome)


def _root_of(module: str) -> str | None:
    """Return the directory that holds the top-level package of ``module``."""
    top = module.partition(".")[0]
    try:
        spec = importlib.util.find_spec(top)
    except (ImportError, ValueError):
        return None
    if spec is None or spec.origin is None or not spec.has_location:
        return None
    origin = Path(spec.origin).resolve()
    package = spec.submodule_search_locations is not None
    return str(origin.parent.parent if package else origin.parent)


def _environment(tool: Tool) -> dict[str, str]:
    """Return the environment of a worker: one thread, Szkarpawa and the tool on path.

    The directories of ``szkarpawa`` and of the tool's top-level package come first on
    ``PYTHONPATH``, so the worker imports the same code as the server, also from a
    source tree that is not installed.
    """
    environment = dict(os.environ)
    environment.update(dict.fromkeys(THREAD_VARIABLES, "1"))
    roots = [_root_of(__name__), _root_of(tool.ref.partition(":")[0])]
    paths = [*roots, *environment.get("PYTHONPATH", "").split(os.pathsep)]
    environment["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(p for p in paths if p))
    return environment


def _request(job: Job) -> bytes:
    """Return the line of the worker's protocol that runs ``job``."""
    request = {
        "command": job.command,
        "options": dict(job.options),
        "root": job.root,
        "check": job.check,
    }
    line = json.dumps(request, ensure_ascii=False, allow_nan=False)
    return line.encode("utf-8") + b"\n"


class _Crashed(Exception):
    """The worker process ended or its pipe broke."""

    def __init__(self, exit_code: int | None) -> None:
        super().__init__(f"exit code {exit_code}")
        self.exit_code = exit_code


class _Cancelled(Exception):
    """The run was cancelled while it ran."""


class _Worker:
    """One worker process and the thread that reads its answers."""

    def __init__(self, tool: Tool, module: str, cwd: Path | None) -> None:
        argv = [sys.executable, "-m", module, tool.ref]
        pipe = subprocess.PIPE
        environment = _environment(tool)
        # A group of its own: Ctrl+C in the terminal stops the server, which stops
        # the workers, instead of reaching the workers in the middle of a run.
        if sys.platform == "win32":
            self.process = subprocess.Popen(
                argv,
                stdin=pipe,
                stdout=pipe,
                env=environment,
                cwd=cwd,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        else:
            self.process = subprocess.Popen(
                argv,
                stdin=pipe,
                stdout=pipe,
                env=environment,
                cwd=cwd,
                start_new_session=True,
            )
        self._messages: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._reader = threading.Thread(
            target=self._read,
            name=f"{tool.name}-server-reader-{self.process.pid}",
            daemon=True,
        )
        self._reader.start()

    @property
    def pid(self) -> int:
        """int: the process id."""
        return self.process.pid

    def alive(self) -> bool:
        """Tell whether the process still runs."""
        return self.process.poll() is None

    def _read(self) -> None:
        stdout = self.process.stdout
        assert stdout is not None
        try:
            for line in stdout:
                message = json.loads(line)
                if "size" in message:  # the document follows its line
                    message["text"] = stdout.read(message["size"])
                    if len(message["text"]) < message["size"]:
                        break
                self._messages.put(message)
                del message
        except (OSError, ValueError):  # the pipe was closed by stop()
            pass
        finally:
            self._messages.put(None)

    def _exit_code(self) -> int | None:
        try:
            return self.process.wait(timeout=_STOP_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return None

    def wait_ready(self, timeout_s: float) -> None:
        """Wait for the line ``{"ready": true}``.

        Raises
        ------
        _Crashed
            If the process ends first.
        TimeoutError
            If it is not ready within ``timeout_s``.
        """
        try:
            message = self._messages.get(timeout=timeout_s)
        except queue.Empty as exc:
            raise TimeoutError(f"not ready within {timeout_s:g} s") from exc
        if message is None:
            raise _Crashed(self._exit_code())
        if message.get("ready") is not True:
            raise _Crashed(None)

    def call(
        self,
        item: _Item,
        timeout_s: float,
    ) -> Outcome | None:
        """Run ``item``; return ``None`` if it takes longer than ``timeout_s``.

        Lines ``{"progress": {"done", "total"}}`` before the answer go to the item's
        ``progress``.

        Raises
        ------
        _Crashed
            If the process ends or its pipe breaks during the run.
        _Cancelled
            If the item is stopped while the run waits.
        """
        progress = item.progress
        stdin = self.process.stdin
        assert stdin is not None
        try:
            stdin.write(item.request)
            stdin.flush()
        except (OSError, ValueError) as exc:
            raise _Crashed(self._exit_code()) from exc
        deadline = time.monotonic() + timeout_s
        while True:
            if item.stop.is_set():
                raise _Cancelled
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            try:
                message = self._messages.get(timeout=min(left, POLL_S))
            except queue.Empty:
                continue
            if message is None:
                raise _Crashed(self._exit_code())
            if "progress" in message:
                if progress is not None:
                    done = message["progress"].get("done", 0)
                    total = message["progress"].get("total")
                    with contextlib.suppress(Exception):
                        progress(int(done), None if total is None else int(total))
                continue
            failures = [Failure(**kept) for kept in message.get("failures", ())]
            log_failures(_LOG, repr(item.job.command), failures)
            return Outcome(
                message["text"], message["error"], message["status"], message["check"]
            )

    def stop(self) -> None:
        """Kill the process and close its pipes."""
        if self.alive():
            self.process.kill()
        self._exit_code()
        for stream in (self.process.stdin, self.process.stdout):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()
        self._reader.join(timeout=_STOP_TIMEOUT_S)


@dataclass(eq=False)
class _Item:
    job: Job
    request: bytes
    channel: Hashable | None
    progress: Progress | None = None
    future: Future[Outcome] = field(default_factory=Future)
    stop: threading.Event = field(default_factory=threading.Event)
    started: Callable[[], None] | None = None


class Runner:
    """Worker processes and the queue of runs of one server.

    Parameters
    ----------
    tool : Tool
        The tool whose commands the workers run: they import it by its ``ref``.
    workers : int, optional
        Number of worker processes (at least 1).
    timeout_s : float, optional
        Longest run [s] of a job without a limit of its own; a longer one kills its
        worker.
    cwd : Path, optional
        Working directory of the workers.
    worker_module : str, optional
        The module the workers run (``python -m <module> <tool.ref>``);
        :data:`WORKER_MODULE` by default.
    """

    def __init__(
        self,
        tool: Tool,
        *,
        workers: int = 2,
        timeout_s: float = 30.0,
        cwd: Path | None = None,
        worker_module: str | None = None,
    ) -> None:
        self.tool = tool
        self.workers = workers
        self.timeout_s = timeout_s
        self._cwd = cwd
        self._module = WORKER_MODULE if worker_module is None else worker_module
        self._lock = threading.Condition()
        self._queue: deque[_Item] = deque()
        self._pending: dict[Hashable, _Item] = {}
        self._items: dict[Future[Outcome], _Item] = {}
        self._threads: list[threading.Thread] = []
        self._live: set[_Worker] = set()
        self._started = False
        self._closed = False

    def start(self) -> None:
        """Start the workers (they import their libraries in the background)."""
        with self._lock:
            self._start()

    def _start(self) -> None:
        if self._started or self._closed:
            return
        self._started = True
        for slot in range(self.workers):
            thread = threading.Thread(
                target=self._drive,
                name=f"{self.tool.name}-server-worker-{slot}",
                daemon=True,
            )
            thread.start()
            self._threads.append(thread)

    def submit(
        self,
        job: Job,
        *,
        channel: Hashable | None = None,
        progress: Progress | None = None,
        started: Callable[[], None] | None = None,
    ) -> Future[Outcome]:
        """Queue a run; the newest run of a channel replaces its queued older one.

        Parameters
        ----------
        job : Job
            The run.
        channel : hashable, optional
            Key of the run's channel; ``None`` is a run that no other replaces.
        progress : callable, optional
            Called from a thread of the runner with ``(done, total)`` when the worker
            reports progress.
        started : callable, optional
            Called from a thread of the runner when a worker takes the run.

        Returns
        -------
        concurrent.futures.Future
            Its :class:`Outcome`; cancel it to drop the run while it is queued.
        """
        request = _request(job)
        job = dataclasses.replace(job, options={})
        item = _Item(job, request, channel, progress, started=started)
        replaced: _Item | None = None
        with self._lock:
            if self._closed:
                _resolve(item.future, _stopped(self.tool, job))
                return item.future
            self._start()
            if channel is not None:
                replaced = self._pending.pop(channel, None)
                if replaced is not None:
                    self._queue.remove(replaced)
                    self._items.pop(replaced.future, None)
                self._pending[channel] = item
            self._queue.append(item)
            self._items[item.future] = item
            item.future.add_done_callback(self._forget)
            self._lock.notify()
        if replaced is not None:
            outcome = cancelled(self.tool, replaced.job, superseded_notice())
            _resolve(replaced.future, outcome)
        return item.future

    def _forget(self, future: Future[Outcome]) -> None:
        with self._lock:
            self._items.pop(future, None)

    def cancel(self, future: Future[Outcome]) -> bool:
        """Cancel a run: a queued one ends at once, a running one kills its worker.

        Both end ``cancelled`` with the notice ``job_cancelled``.

        Parameters
        ----------
        future : concurrent.futures.Future
            The future :meth:`submit` returned.

        Returns
        -------
        bool
            False when the run has already ended.
        """
        with self._lock:
            item = self._items.get(future)
            if item is None or future.done():
                return False
            queued = item in self._queue
            if queued:
                self._queue.remove(item)
                if item.channel is not None and self._pending.get(item.channel) is item:
                    del self._pending[item.channel]
            item.stop.set()
        if queued:
            _resolve(future, cancelled(self.tool, item.job, cancelled_notice()))
        return True

    def close(self) -> None:
        """Stop the workers; queued runs end with ``terminated``."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            dropped = list(self._queue)
            self._queue.clear()
            self._pending.clear()
            live = list(self._live)
            self._lock.notify_all()
        for item in dropped:
            _resolve(item.future, _stopped(self.tool, item.job))
        for worker in live:
            worker.stop()
        for thread in self._threads:
            thread.join(timeout=_STOP_TIMEOUT_S)

    def _take(self) -> _Item | None:
        """Wait for the next queued run that was not cancelled; ``None`` when closed."""
        with self._lock:
            while not self._closed:
                while self._queue:
                    item = self._queue.popleft()
                    if (
                        item.channel is not None
                        and self._pending.get(item.channel) is item
                    ):
                        del self._pending[item.channel]
                    if item.future.set_running_or_notify_cancel():
                        return item
                self._lock.wait()
            return None

    def _spawn(self) -> _Worker | None:
        """Start a worker and wait until it is ready; ``None`` if it cannot start."""
        with self._lock:
            if self._closed:
                return None
            try:
                worker = _Worker(self.tool, self._module, self._cwd)
            except OSError:
                _LOG.exception("The worker process of the server cannot start")
                return None
            self._live.add(worker)
        try:
            worker.wait_ready(START_TIMEOUT_S)
        except (_Crashed, TimeoutError, ValueError) as exc:
            if not self._closed:  # close() kills the workers that are starting
                _LOG.error("The worker process of the server did not start: %s", exc)
            self._retire(worker)
            return None
        return worker

    def _retire(self, worker: _Worker) -> None:
        worker.stop()
        with self._lock:
            self._live.discard(worker)

    def _drive(self) -> None:
        """Run the queue on one worker, replacing the worker when it fails."""
        tool = self.tool
        worker = self._spawn()
        try:
            while (item := self._take()) is not None:
                if worker is None or not worker.alive():
                    if worker is not None:
                        self._retire(worker)
                    worker = self._spawn()
                if worker is None:
                    unavailable = SzkarpawaError(
                        "The worker process of the server did not start",
                        details={"reason": "worker_not_started"},
                    )
                    _resolve(item.future, _failed(tool, item.job, unavailable))
                    continue
                if item.stop.is_set():  # cancelled while the worker started
                    outcome = cancelled(tool, item.job, cancelled_notice())
                    _resolve(item.future, outcome)
                    continue
                if item.started is not None:
                    try:
                        item.started()
                    except Exception:  # the run goes on; the caller's defect is logged
                        _LOG.exception("The start callback of a run failed")
                result = self._call(worker, item)
                if result is None:
                    self._retire(worker)
                    worker = None
                    if self._closed:
                        result = _stopped(tool, item.job)
                    elif item.stop.is_set():
                        result = cancelled(tool, item.job, cancelled_notice())
                    else:
                        limit = item.job.timeout_s or self.timeout_s
                        result = cancelled(tool, item.job, timeout_notice(limit))
                _resolve(item.future, result)
                if worker is None or not worker.alive():
                    if worker is not None:
                        self._retire(worker)
                    worker = self._spawn()  # replaced now, warm for the next run
        finally:
            if worker is not None:
                self._retire(worker)

    def _call(self, worker: _Worker, item: _Item) -> Outcome | None:
        """Run an item on ``worker``; ``None`` for a timeout, a stop or a cancel."""
        job = item.job
        try:
            return worker.call(item, job.timeout_s or self.timeout_s)
        except _Cancelled:
            return None
        except _Crashed as crash:
            if self._closed:
                return None
            _LOG.error(
                "The worker process of the server ended during %r (%s)",
                job.command,
                crash,
            )
            worker.stop()
            message = (
                "The worker process of the server ended during the run "
                f"(exit code {crash.exit_code})"
            )
            details = {"exit_code": crash.exit_code}
            return _failed(self.tool, job, SzkarpawaError(message, details=details))
