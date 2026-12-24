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
* response ``{"document": {...}, "error": false}`` with the ``<tool>-result/1``
  envelope, or ``"error": true`` with the ``<tool>-error/1`` document (Polish
  ``title``); every path inside ``root`` is relative to it in both
  (:func:`relative_paths`), so no path of the server reaches a client;
* before the response, a run that reports its progress (``commands batch``,
  :mod:`szkarpawa._progress`) writes lines ``{"progress": {"done": 3, "total": 40}}``.

The protocol uses the process's original standard output; anything a library prints
goes to standard error instead. The worker ends at the end of its input; Ctrl+C in
the terminal is the server's, not the worker's.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, BinaryIO, Final

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = ["MEMORY_LIMIT_BYTES", "handle", "main", "relative_paths", "warm"]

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
        paths inside ``root`` relative to it.
    """
    from szkarpawa._progress import reporting
    from szkarpawa.exceptions import error_document

    command = str(request["command"])
    root = str(request["root"])
    run = tool.check_command if request.get("check") else tool.run_command
    context = (
        reporting(lambda done, total, _: progress(done, total))
        if progress is not None
        else contextlib.nullcontext()
    )
    try:
        with context:
            envelope = run(command, request["options"], allowed_dirs=[root]).to_dict()
    except Exception as exc:  # every failure of a run is an error document
        document = error_document(exc, command, "pl", tool=tool.name)
        return {"document": relative_paths(document, root), "error": True}
    return {"document": relative_paths(envelope, root), "error": False}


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


def _send(stream: BinaryIO, message: Mapping[str, Any]) -> None:
    text = json.dumps(message, ensure_ascii=False, allow_nan=False)
    stream.write(text.encode("utf-8") + b"\n")
    stream.flush()


def _limit_memory() -> None:
    """Cap the address space at :data:`MEMORY_LIMIT_BYTES` (POSIX only)."""
    if sys.platform == "win32":
        return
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
        _send(protocol, handle(tool, json.loads(line), progress))


if __name__ == "__main__":
    main()
