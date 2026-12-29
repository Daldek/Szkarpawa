"""A warm worker process of a tool's server: catalog commands over a pipe.

:class:`szkarpawa.server._runner.Runner` starts ``python -m szkarpawa.server._worker
<tool.ref>`` with ``OPENBLAS_NUM_THREADS``, ``OMP_NUM_THREADS`` and ``MKL_NUM_THREADS``
at 1. The worker caps its address space at :data:`MEMORY_LIMIT_BYTES` (POSIX), imports
the tool by its ``ref`` (:func:`~szkarpawa.load_tool`) and the operation of every
command once (:func:`warm`), writes the line ``{"ready": true, "pid": ...}`` and then
answers each request line with one response line (UTF-8 JSON):

* request ``{"command": "calc add", "options": {...}, "root": "<directory>",
  "check": false}`` -- :meth:`~szkarpawa.Tool.run_command` (or
  :meth:`~szkarpawa.Tool.check_command`) with ``allowed_dirs=[root]``;
* response ``{"error": false, "status": "ok", "check": false, "size": 1234}`` and after
  the line ``size`` bytes: the ``<tool>-result/1`` envelope as the server sends it, or
  with ``"error": true`` the ``<tool>-error/1`` document (Polish ``title``), its code
  being the ``status``;
  every path inside ``root`` is relative to it in both (:func:`relative_paths`) and an
  error names no other directory of the server (:func:`server_directories`), so no path
  of the server reaches a client;
* the text of an unexpected failure does not reach one either: the document has an
  ``error_id`` (:mod:`szkarpawa._remote`), and the response, beside it, ``"failures":
  [{"error_id", "report"}]`` with the traceback, for the server's log;
* before the response, a run that reports its progress (``commands batch``,
  :mod:`szkarpawa._progress`) writes lines ``{"progress": {"done": 3, "total": 40}}``.

The protocol uses the process's original standard output; anything a library prints
goes to standard error instead. The worker ends at the end of its input; Ctrl+C in
the terminal is the server's, not the worker's.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import json
import os
import signal
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO, Final

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "MEMORY_LIMIT_BYTES",
    "RESULT_MAX_BYTES",
    "handle",
    "main",
    "relative_paths",
    "server_directories",
    "warm",
]

RESULT_MAX_BYTES: Final = 32 << 20
"""The largest document of a run [B]: a million ordinates with their times."""
MEMORY_LIMIT_BYTES: Final = 2 << 30
"""Address space of a worker on POSIX [B] (``RLIMIT_AS``, 2 GiB)."""
_USAGE: Final = "usage: python -m szkarpawa.server._worker <module>:<attribute>"


def relative_paths(value: Any, directory: str) -> Any:
    """Rewrite the paths inside ``directory`` relative to it.

    Parameters
    ----------
    value : object
        A JSON-compatible document (an envelope, an error document).
    directory : str
        The directory, absolute and resolved.

    Returns
    -------
    object
        A copy in which a text that is a path inside ``directory`` becomes relative
        with ``/`` (``in/x.csv``), the directory itself becomes ``.``, and paths
        inside longer texts (messages) lose the directory, so no server path reaches
        a client.
    """
    base = directory.rstrip(os.sep)
    prefix = base + os.sep

    def rewrite(item: Any) -> Any:
        if isinstance(item, str):
            if base not in item:
                return item
            if item == base:
                return "."
            if item.startswith(prefix):
                return item[len(prefix) :].replace(os.sep, "/").replace(base, ".")
            return item.replace(prefix, "").replace(base, ".")
        if isinstance(item, dict):
            return {key: rewrite(child) for key, child in item.items()}
        if isinstance(item, list):
            return [rewrite(child) for child in item]
        return item

    return rewrite(value)


def server_directories(tool: Tool, root: str) -> list[str]:
    """Return the directories of the server that no error may name to a client.

    Parameters
    ----------
    tool : Tool
        The tool of the server.
    root : str
        The one allowed directory of the run.

    Returns
    -------
    list of str
        ``root``, the user's home and configuration directory, the directories of
        ``nogat.toml``, the data, the state and the tool's store, and those of Python
        and of the installed packages.
    """
    import platformdirs

    from szkarpawa._settings import ROOT, config_path, load_file, resolve_setting

    settings = load_file(config_path())
    keys = ["data_dir", "state_dir", *([ROOT] if tool.store is not None else [])]
    return [
        root,
        os.path.expanduser("~"),
        platformdirs.user_config_dir("nogat"),
        str(config_path().parent),
        *(resolve_setting(key, tool=tool, file_data=settings).value for key in keys),
        sys.prefix,
        sys.base_prefix,
    ]


def handle(
    tool: Tool,
    request: Mapping[str, Any],
    progress: Callable[[int, int | None], None] | None = None,
) -> dict[str, Any]:
    """Run one request of the protocol.

    Parameters
    ----------
    tool : Tool
        The tool whose command runs.
    request : Mapping
        ``command``, ``options``, ``root`` (the one allowed directory) and ``check``.
    progress : callable, optional
        Receives the progress the run reports (:mod:`szkarpawa._progress`).

    Returns
    -------
    dict
        ``{"document": <envelope or error document>, "error": <bool>}``, with the
        paths inside ``root`` relative to it, and ``failures`` when there were any
        unexpected ones (a batch may have several).
    """
    from szkarpawa._progress import reporting
    from szkarpawa._remote import for_client
    from szkarpawa.exceptions import error_document

    command = str(request["command"])
    root = str(request["root"])
    run = tool.check_command if request.get("check") else tool.run_command
    context = (
        reporting(lambda done, total, _: progress(done, total))
        if progress is not None
        else contextlib.nullcontext()
    )
    with for_client(functools.partial(server_directories, tool, root)) as failures:
        try:
            with context:
                result = run(command, request["options"], allowed_dirs=[root])
                document, error = result.to_dict(), False
        except Exception as exc:  # every failure of a run is an error document
            document = error_document(exc, command, "pl", tool=tool.name)
            error = True
    reply = {"document": relative_paths(document, root), "error": error}
    if failures:
        reply["failures"] = [dataclasses.asdict(failure) for failure in failures]
    return reply


def warm(tool: Tool) -> None:
    """Import the operation of every command of the tool, once, before the first run.

    An operation that cannot be imported is left out: its runs answer the
    ``internal_error`` of :meth:`~szkarpawa.Tool.run_command`, the others run.

    Parameters
    ----------
    tool : Tool
        The tool.
    """
    from szkarpawa.catalog.dispatch import load_function
    from szkarpawa.exceptions import SzkarpawaError

    for command in tool.commands():
        with contextlib.suppress(SzkarpawaError):
            load_function(command)


def _encoded(message: Mapping[str, Any]) -> bytes:
    text = json.dumps(
        message, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return text.encode("utf-8")


def _send(stream: BinaryIO, message: Mapping[str, Any], text: bytes = b"") -> None:
    stream.write(_encoded(message) + b"\n")
    stream.write(text)
    stream.flush()


def _answer(tool: Tool, request: Mapping[str, Any], reply: dict[str, Any]) -> bytes:
    """Return the reply's document as text, or its refusal: too large to send."""
    from szkarpawa.exceptions import InvalidParameterError, error_document

    text = _encoded(reply["document"])
    if len(text) <= RESULT_MAX_BYTES:
        return text
    refused = InvalidParameterError(
        f"The result takes {len(text)} bytes; the server sends at most "
        f"{RESULT_MAX_BYTES}",
        details={
            "reason": "result_too_large",
            "size_bytes": len(text),
            "limit_bytes": RESULT_MAX_BYTES,
        },
        hint="Ask for a shorter period or a longer time step, or run the command on "
        "your computer.",
    )
    command = str(request["command"])
    reply["document"] = error_document(refused, command, "pl", tool=tool.name)
    reply["error"] = True
    return _encoded(reply["document"])


def _limit_memory() -> None:
    """Cap the address space at :data:`MEMORY_LIMIT_BYTES` (POSIX only).

    On Linux the worker also asks to be the first process ended when the memory of the
    server's unit, container or computer runs out: it is replaced and its run answers
    ``internal_error``, while the server and its other runs go on.
    """
    if sys.platform == "win32":
        return
    if sys.platform == "linux":
        with contextlib.suppress(OSError):
            Path("/proc/self/oom_score_adj").write_text("1000", encoding="ascii")
    import resource

    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = MEMORY_LIMIT_BYTES
    if hard != resource.RLIM_INFINITY:
        limit = min(limit, hard)
    # macOS refuses some values: there the cap is best effort.
    with contextlib.suppress(ValueError, OSError):
        resource.setrlimit(resource.RLIMIT_AS, (limit, hard))


def main(argv: Sequence[str] | None = None) -> None:
    """Serve the requests of standard input until it ends.

    Parameters
    ----------
    argv : sequence of str, optional
        The arguments: the tool's ``ref``, ``"<module>:<attribute>"``;
        ``sys.argv[1:]`` by default.

    Raises
    ------
    SystemExit
        Without exactly one argument (exit code 2).
    """
    arguments = sys.argv[1:] if argv is None else list(argv)
    if len(arguments) != 1:
        print(_USAGE, file=sys.stderr)
        raise SystemExit(2)
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _limit_memory()
    from szkarpawa.tool import load_tool

    tool = load_tool(arguments[0])
    warm(tool)

    def progress(done: int, total: int | None) -> None:
        _send(protocol, {"progress": {"done": done, "total": total}})

    _send(protocol, {"ready": True, "pid": os.getpid()})
    for line in sys.stdin.buffer:
        request = json.loads(line)
        reply = handle(tool, request, progress)
        text = _answer(tool, request, reply)
        document = reply.pop("document")
        reply["status"] = document.get("code" if reply["error"] else "status")
        reply["check"] = bool(document.get("check"))
        reply["size"] = len(text)
        del request, document  # the text alone while it is sent
        _send(protocol, reply, text)
        del reply, text


if __name__ == "__main__":
    main()
