"""Where a result and a written CSV come from (Nogat DAT-7.1).

The envelope says which program and which computation made a result; its field
``provenance`` adds the ``inputs``: for each input file of the call the option that gave
it, its SHA-256 and what its reader knows of it. The framework finds the files among the
options and hashes them; the readers of a tool say the rest with :func:`describe_input`
(the provider, the dataset, the version in a store, the variable and its unit), so no
operation has to carry it. A run without an input file has no ``provenance``.

A CSV has no place for this, so the block stands beside it in ``PROVENANCE.json``
(``nogat-provenance/1``), which holds one block per file of its directory, by the file's
name. :func:`~szkarpawa.run_command` writes it after an operation that wrote a CSV;
:func:`~szkarpawa.plan_outputs` lists it in the plan. The entries of other files stay,
and a ``PROVENANCE.json`` of another kind is a conflict, like any file in the way.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from collections.abc import Iterable, Iterator, Mapping
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Final

from szkarpawa._atomic import atomic_output
from szkarpawa.exceptions import OutputError

__all__ = [
    "PROVENANCE_FILE",
    "PROVENANCE_SCHEMA",
    "describe_input",
    "describing",
    "input_entries",
    "is_provenance",
    "needs_provenance",
    "write_provenance",
]

PROVENANCE_FILE: Final = "PROVENANCE.json"
"""The file beside a CSV that says where it comes from."""
PROVENANCE_SCHEMA: Final = "nogat-provenance/1"
"""Its ``schema``."""

_CHUNK: Final = 1 << 20
_DESCRIBED: ContextVar[dict[str, dict[str, Any]] | None] = ContextVar(
    "szkarpawa_inputs", default=None
)


def _key(path: str | os.PathLike[str]) -> str:
    return os.path.realpath(os.path.expanduser(os.fspath(path)))


@contextlib.contextmanager
def describing() -> Iterator[dict[str, dict[str, Any]]]:
    """Collect what the readers say of the input files inside the block.

    Yields
    ------
    dict
        What is known of each file, by its resolved path.
    """
    described: dict[str, dict[str, Any]] = {}
    token = _DESCRIBED.set(described)
    try:
        yield described
    finally:
        _DESCRIBED.reset(token)


def describe_input(
    path: str | os.PathLike[str],
    *,
    provider: str | None = None,
    station_code: str | None = None,
    dataset: str | None = None,
    version: str | None = None,
    variable: str | None = None,
    unit: str | None = None,
) -> None:
    """Say what an input file of the running command holds, as far as it is known.

    For the readers of a tool; nothing happens outside a run. What a second call for
    the same file says is added to the first.

    Parameters
    ----------
    path : str or os.PathLike
        The file, as the option gave it.
    provider, station_code, dataset, version : str, optional
        The provider's id, the station, the key of the dataset and the version in a
        store (DAT-2.1, DAT-2.2).
    variable, unit : str, optional
        The variable of a series the result was computed from, and its unit
        (DAT-4.2).
    """
    described = _DESCRIBED.get()
    if described is None:
        return
    given = {
        "provider": provider,
        "station_code": station_code,
        "dataset": dataset,
        "version": version,
        "variable": variable,
        "unit": unit,
    }
    known = {name: value for name, value in given.items() if value is not None}
    described.setdefault(_key(path), {}).update(known)


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def input_entries(
    given: Mapping[str, str], described: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Return an entry for each input file of a call (``provenance.inputs``).

    Parameters
    ----------
    given : Mapping of str to str
        The paths of the input options of the call, by option.
    described : Mapping
        What the readers said (:func:`describing`).

    Returns
    -------
    list of dict
        ``option``, what is known of the file and its ``sha256``; a directory or
        another path that is no readable file has no entry unless it was described.
    """
    entries = []
    for option, path in given.items():
        entry: dict[str, Any] = {"option": option, **described.get(_key(path), {})}
        if os.path.isfile(path):
            with contextlib.suppress(OSError):
                entry["sha256"] = _sha256(path)
        if len(entry) > 1:
            entries.append(entry)
    return entries


def needs_provenance(path: str | os.PathLike[str]) -> bool:
    """Whether a written file has no place for its provenance: a CSV."""
    return os.fspath(path).lower().endswith(".csv")


def is_provenance(path: str | os.PathLike[str]) -> bool:
    """Whether a file is a ``PROVENANCE.json`` that another entry can join."""
    return _entries(Path(path)) is not None


def _entries(path: Path) -> dict[str, Any] | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict) or document.get("schema") != PROVENANCE_SCHEMA:
        return None
    files = document.get("files")
    return files if isinstance(files, dict) else None


def write_provenance(
    files: Iterable[str | os.PathLike[str]], block: Mapping[str, Any]
) -> list[Path]:
    """Write the block of a run beside each CSV it wrote.

    Parameters
    ----------
    files : iterable of str or os.PathLike
        The files the run wrote; only CSV files are taken.
    block : Mapping
        ``producer``, ``computation`` and ``inputs`` (DAT-7.1).

    Returns
    -------
    list of pathlib.Path
        The ``PROVENANCE.json`` written, one per directory.

    Raises
    ------
    OutputError
        If one cannot be written.
    """
    names: dict[Path, list[str]] = {}
    for file in files:
        if needs_provenance(file):
            path = Path(os.path.abspath(os.fspath(file)))
            names.setdefault(path.parent / PROVENANCE_FILE, []).append(path.name)
    for target, written in names.items():
        entries = {**(_entries(target) or {}), **dict.fromkeys(written, dict(block))}
        document = {
            "schema": PROVENANCE_SCHEMA,
            "files": {name: entries[name] for name in sorted(entries)},
        }
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        try:
            with atomic_output(target) as temporary:
                temporary.write_text(text, encoding="utf-8", newline="\n")
        except OSError as exc:
            raise OutputError(
                f"Cannot write the file {target}: {exc}",
                details={"path": str(target), "reason": "output_unwritable"},
            ) from exc
    return list(names)
