"""The jobs of a tool's server, ``nogat-job/1`` (AGI-6.10).

A job is the run of a ``long`` catalog command started by ``POST /api/v1/jobs``. Its id
holds 128 random bits (32 hexadecimal digits) and is the only way to it: the server
lists no jobs. A job is ``queued`` until a worker of the job pool takes it, then
``running``, and ends ``succeeded``, ``partial`` or ``failed`` by the status of its
envelope (or ``failed`` with an error document), ``cancelled`` when its client cancels
it or the job's time limit stops it (its envelope then says which), or
``interrupted`` when the server stops first. An ended job is kept
:attr:`JobStore.keep_s` (an hour by default), its options and result in memory only
(ECO-059); then it answers ``not_found`` with the reason ``job_expired``. Each client
(its address) has at most :attr:`JobStore.per_client` active jobs.

With a file (``<state_dir>/<tool>/jobs.json``) the store writes the id, command and
times of each active job there, never its options or result, so that the next start
finds the jobs a stop or a crash ended and keeps them ``interrupted``. Nothing here
imports Starlette.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

from nogat_core.exceptions import ConflictError, NotFoundError
from nogat_core.server._runner import Outcome

__all__ = [
    "ACTIVE",
    "JOB_SCHEMA",
    "JobLimitError",
    "JobState",
    "JobStore",
    "ServerJob",
]

JOB_SCHEMA: Final = "nogat-job/1"
JobState = Literal[
    "queued", "running", "succeeded", "partial", "failed", "interrupted", "cancelled"
]
ACTIVE: Final = frozenset({"queued", "running"})
"""The states of a job that has not ended."""
EXPIRED_KEPT: Final = 10_000
"""How many ids of expired jobs the store remembers, to answer ``job_expired``."""
RETRY_AFTER_S: Final = 10
"""``Retry-After`` of a start refused by the limit of active jobs [s]."""

_LOG = logging.getLogger(__name__)
_STATES: Final[Mapping[str, JobState]] = {
    "ok": "succeeded",
    "partial": "partial",
    "failed": "failed",
    "cancelled": "cancelled",
}


class JobLimitError(Exception):
    """A client already has its most active jobs (``rate_limited``, ``job_limit``).

    ``rate_limited`` is a REST code of the registry that no
    :class:`~nogat_core.NogatCoreError` carries: the app answers it.

    Parameters
    ----------
    limit : int
        The most active jobs of one client.
    """

    def __init__(self, limit: int) -> None:
        super().__init__(f"This client already has {limit} active jobs on the server")
        self.limit = limit
        self.retry_after_s = RETRY_AFTER_S


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _stamp(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


@dataclass(eq=False)
class ServerJob:
    """One job: what ``nogat-job/1`` says of it, and its outcome once it ended."""

    id: str
    tool: str
    command: str
    client: str
    state: JobState = "queued"
    created_at: datetime = field(default_factory=_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    done: int | None = None
    total: int | None = None
    outcome: Outcome | None = None
    future: Future[Outcome] | None = None
    ended: float | None = None
    """The monotonic time it ended [s]."""

    def document(self) -> dict[str, Any]:
        """Return the job's ``nogat-job/1`` document.

        Returns
        -------
        dict
            ``schema``, ``id``, ``tool``, ``command``, ``state``, ``progress`` once a
            worker reported it, and the times.
        """
        document: dict[str, Any] = {
            "schema": JOB_SCHEMA,
            "id": self.id,
            "tool": self.tool,
            "command": self.command,
            "state": self.state,
        }
        if self.done is not None:
            progress: dict[str, Any] = {"done": self.done}
            if self.total is not None:
                progress["total"] = self.total
            document["progress"] = progress
        document["created_at"] = _stamp(self.created_at)
        document["started_at"] = _stamp(self.started_at)
        document["finished_at"] = _stamp(self.finished_at)
        return document


def state_of(outcome: Outcome) -> JobState:
    """Return the state of a job that ended with ``outcome``.

    Parameters
    ----------
    outcome : Outcome
        How its run ended.

    Returns
    -------
    JobState
        ``interrupted`` for a run the server's stop ended, ``failed`` for any other
        error, else the state of the envelope's ``status``.
    """
    if outcome.error:
        return (
            "interrupted" if outcome.document.get("code") == "terminated" else "failed"
        )
    return _STATES.get(str(outcome.document.get("status")), "failed")


class JobStore:
    """The jobs of one server.

    Parameters
    ----------
    tool : str
        Name of the tool whose server it is (``tool`` of ``nogat-job/1``).
    keep_s : float, optional
        How long an ended job is kept [s].
    per_client : int, optional
        Most active jobs of one client.
    clock : callable, optional
        The monotonic clock of the expiry [s]; tests pass their own.
    path : Path, optional
        The file of the active jobs (``jobs.json``); ``None`` keeps nothing on disk.
    """

    def __init__(
        self,
        tool: str,
        *,
        keep_s: float = 3600.0,
        per_client: int = 2,
        clock: Callable[[], float] = time.monotonic,
        path: Path | None = None,
    ) -> None:
        self.tool = tool
        self.keep_s = keep_s
        self.per_client = per_client
        self._clock = clock
        self._path = path
        self._lock = threading.Lock()
        self._jobs: dict[str, ServerJob] = {}
        self._expired: OrderedDict[str, None] = OrderedDict()
        if path is not None:
            self._recover(path)

    # --- the file of the active jobs ----------------------------------------------

    def _recover(self, path: Path) -> None:
        """Keep the jobs a previous run left active as ``interrupted``."""
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            _LOG.warning("The file of the active jobs %s is unreadable: %s", path, exc)
            entries = []
        now = _now()
        for entry in entries if isinstance(entries, list) else []:
            try:
                job = ServerJob(
                    id=str(entry["id"]),
                    tool=self.tool,
                    command=str(entry["command"]),
                    client="",
                    state="interrupted",
                    created_at=datetime.fromisoformat(entry["created_at"]),
                    started_at=(
                        None
                        if entry.get("started_at") is None
                        else datetime.fromisoformat(entry["started_at"])
                    ),
                    finished_at=now,
                    ended=self._clock(),
                )
            except (KeyError, TypeError, ValueError):
                continue
            self._jobs[job.id] = job
        self._write()

    def _write(self) -> None:
        """Write the active jobs to the file (atomically); a failure is logged."""
        if self._path is None:
            return
        entries = [
            {
                "id": job.id,
                "command": job.command,
                "created_at": _stamp(job.created_at),
                "started_at": _stamp(job.started_at),
            }
            for job in self._jobs.values()
            if job.state in ACTIVE
        ]
        temporary = self._path.with_name(f".{self._path.name}.{os.getpid()}.tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(entries), encoding="utf-8")
            os.replace(temporary, self._path)
        except OSError as exc:
            _LOG.warning("The file of the active jobs cannot be written: %s", exc)
            with contextlib.suppress(OSError):
                temporary.unlink()

    # --- the jobs -------------------------------------------------------------------

    def create(self, command: str, client: str) -> ServerJob:
        """Create a queued job of ``client``.

        Parameters
        ----------
        command : str
            The catalog name of its command.
        client : str
            The address of the client.

        Returns
        -------
        ServerJob
            The job, ``queued``.

        Raises
        ------
        JobLimitError
            The client already has :attr:`per_client` active jobs.
        """
        with self._lock:
            self._sweep()
            active = sum(
                1
                for job in self._jobs.values()
                if job.client == client and job.state in ACTIVE
            )
            if active >= self.per_client:
                raise JobLimitError(self.per_client)
            job = ServerJob(
                id=secrets.token_hex(16), tool=self.tool, command=command, client=client
            )
            self._jobs[job.id] = job
            self._write()
            return job

    def started(self, job: ServerJob) -> None:
        """Mark a job running (a worker took it).

        Parameters
        ----------
        job : ServerJob
            The job.
        """
        with self._lock:
            if job.state == "queued":
                job.state = "running"
                job.started_at = _now()
                self._write()

    def progress(self, job: ServerJob, done: int, total: int | None) -> None:
        """Record the progress a worker reported.

        Parameters
        ----------
        job : ServerJob
            The job.
        done : int
            The units done.
        total : int or None
            The units of the whole run, ``None`` when unknown.
        """
        with self._lock:
            job.done = done
            job.total = total

    def finished(self, job: ServerJob, outcome: Outcome) -> None:
        """Record how a job ended.

        Parameters
        ----------
        job : ServerJob
            The job.
        outcome : Outcome
            How its run ended.
        """
        with self._lock:
            job.outcome = outcome
            job.state = state_of(outcome)
            job.finished_at = _now()
            job.ended = self._clock()
            if job.state in ("succeeded", "partial") and job.total is not None:
                job.done = job.total
            self._write()

    def get(self, job_id: str) -> ServerJob:
        """Return a job that is kept.

        Parameters
        ----------
        job_id : str
            The id of the job.

        Returns
        -------
        ServerJob
            The job.

        Raises
        ------
        NotFoundError
            ``job_expired`` for a job that ended more than :attr:`keep_s` ago,
            ``no_job`` for an id the server never gave or no longer remembers.
        """
        with self._lock:
            self._sweep()
            job = self._jobs.get(job_id)
            if job is not None:
                return job
            if job_id in self._expired:
                raise NotFoundError(
                    f"The job {job_id} ended more than {self.keep_s:g} s ago and is "
                    "no longer kept",
                    details={"reason": "job_expired", "job": job_id},
                    hint="Start the job again.",
                )
            raise NotFoundError(
                f"No job {job_id}",
                details={"reason": "no_job", "job": job_id},
                hint="Use the id of the Location header of POST /api/v1/jobs.",
            )

    def result(self, job: ServerJob) -> Outcome:
        """Return the outcome of an ended job.

        Parameters
        ----------
        job : ServerJob
            The job.

        Returns
        -------
        Outcome
            How its run ended.

        Raises
        ------
        ConflictError
            ``job_running`` before it ends; ``job_interrupted`` for a job a stop of
            the server ended, which has no result.
        """
        with self._lock:
            state, outcome = job.state, job.outcome
        if state in ACTIVE:
            raise ConflictError(
                f"The job {job.id} is {state}; its result comes when it ends",
                details={"reason": "job_running", "job": job.id, "state": state},
                hint="Follow GET jobs/<id> until its state is no longer queued or "
                "running.",
            )
        if outcome is None:
            raise ConflictError(
                f"The job {job.id} was interrupted by a stop of the server and has no "
                "result",
                details={"reason": "job_interrupted", "job": job.id},
                hint="Start the job again.",
            )
        return outcome

    def active(self) -> list[ServerJob]:
        """Return the jobs that have not ended.

        Returns
        -------
        list of ServerJob
            The ``queued`` and ``running`` jobs.
        """
        with self._lock:
            return [job for job in self._jobs.values() if job.state in ACTIVE]

    def _sweep(self) -> None:
        """Forget the ended jobs older than :attr:`keep_s` (the lock is held)."""
        now = self._clock()
        gone = [
            job_id
            for job_id, job in self._jobs.items()
            if job.ended is not None and now - job.ended > self.keep_s
        ]
        for job_id in gone:
            del self._jobs[job_id]
            self._expired[job_id] = None
        while len(self._expired) > EXPIRED_KEPT:
            self._expired.popitem(last=False)
