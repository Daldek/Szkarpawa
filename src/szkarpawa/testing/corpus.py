r"""A tool's reference corpus: the guard of its computation versions (Nogat CMP-2.9).

Every catalog command of a computation tool has an integer ``computation_version``,
raised whenever the command's result or error for the same input and options can
change. The reference corpus checks that it was: ``tests/reference/`` of the tool
holds, per command, recorded inputs and options and the canonical ``result`` stored
beside its SHA-256 (or the ``error`` code and ``details``), and the tool's gate runs
:func:`assert_corpus`, which compares the current canonical form of each case with
the recorded one, value by value (decided 2026-12-07):

* non-float values (integers, strings, the length of a list, keys, the place of a
  ``null``) must be identical;
* two floats pass when ``|a - b| <= bound * max(1, |a|, |b|)``: relative, with an
  absolute floor equal to the bound so that a value near zero does not fail on
  rounding. The bound is :data:`RELATIVE_BOUND` (1e-12), or :data:`ITERATIVE_BOUND`
  (1e-6) for a case whose record carries ``"iterative": "<reason>"``, the reason
  naming the iterative optimizer its code path calls (``scipy.optimize.minimize via
  stats.genextreme.fit``). Only the author who records a case flags it, per case,
  never per command; Szkarpawa never flags one itself;
* the stored SHA-256 identifies the recording (a digest that is not that of the
  stored form is ``corrupt``); it is not compared with the current one;
* a case outside its bound, or with any other difference, under an unchanged version
  fails and names the command: raise the version and record again (:func:`record`,
  in the same commit as the raise); a version that differs from the recorded one
  fails until the cases are recorded again.

The check must hold on any machine with the pinned dependencies; a difference within
the bound is none. A dependency update whose cases all hold may record again without
a raise.

Layout
------
``<directory>/<group>/<verb>.json`` holds one command (``tests/reference/calc/add.json``
for ``calc add``)::

    {
      "command": "calc add",
      "computation_version": 1,
      "cases": [
        {"name": "example-1", "options": {...}, "canonical": {...},
         "sha256": "<hex>"},
        {"name": "fit", "options": {...}, "canonical": {...}, "sha256": "<hex>",
         "iterative": "scipy.optimize.minimize via stats.genextreme.fit"}
      ]
    }

``<directory>/<group>/<verb>/`` holds the files its cases read; each case runs in a
temporary copy of that directory as its working directory, so a relative path of its
options finds them and the files it writes stay out of the repository.

Canonical form
--------------
The canonical form of a successful run is ``{"status", "result", "items"?, "notices"}``:
the domain document, the outcome of each unit of a batch without its ``message``, and
each notice's ``level``, ``code`` and ``details`` without its text. That of a failed run
is ``{"error": {"code", "details"}}``. The tool's version, the ``inputs``, the
providers' lines (``attribution``, ``terms_notice``), the ``provenance`` and every text
meant for a person are left out; a nested envelope or error document (a batch's results)
takes the same form; the path of the case's working directory is written ``$CASE``, with
``/`` between the parts of the path on every platform. The SHA-256 is that of the
canonical JSON: keys sorted, no blanks, UTF-8.

The framework's own commands (``config show``, ``commands *``), which describe the
catalog rather than compute, and the commands that use the network are left out by
default.

Use from a tool's tests::

    from szkarpawa.testing import corpus

    def test_reference_corpus():
        corpus.assert_corpus(TOOL, Path(__file__).parent / "reference")

and to record (a new command, a raised version, a dependency update)::

    python -m szkarpawa.testing.corpus record --tool hydrolog.tool:TOOL \
        --directory tests/reference [--command "tc kirpich"]
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any, Final, Literal

if TYPE_CHECKING:
    from szkarpawa.catalog.spec import Command
    from szkarpawa.tool import Tool

__all__ = [
    "DEFAULT_EXCLUDED",
    "ITERATIVE_BOUND",
    "RELATIVE_BOUND",
    "Case",
    "CommandCorpus",
    "Comparison",
    "Difference",
    "Finding",
    "Report",
    "assert_corpus",
    "canonical",
    "canonical_json",
    "check",
    "compare",
    "corpus_path",
    "digest",
    "load",
    "main",
    "record",
    "run_case",
]

RELATIVE_BOUND: Final = 1e-12
"""The bound of the floats of a case: ``|a - b| <= bound * max(1, |a|, |b|)``."""
ITERATIVE_BOUND: Final = 1e-6
"""The bound of the floats of a case flagged ``iterative`` (an optimizer's noise)."""
DEFAULT_EXCLUDED: Final = (
    "config show",
    "commands batch",
    "commands guide",
    "commands list",
    "commands schema",
)
"""The framework's commands, which describe the catalog and the settings: no corpus."""
CASE_DIRECTORY: Final = "$CASE"
"""How a canonical form writes the working directory of its case."""

_DROPPED_ITEM_KEYS: Final = ("message",)


# --- canonical form -------------------------------------------------------------------


def _is_document(value: object, suffix: str) -> bool:
    return (
        isinstance(value, Mapping)
        and isinstance(value.get("schema"), str)
        and value["schema"].endswith(suffix)
    )


def _value(value: Any) -> Any:
    """Canonical form of a value: nested envelopes and error documents reduced."""
    if _is_document(value, "-result/1") and "result" in value:
        return canonical(value)
    if _is_document(value, "-error/1") and "code" in value:
        return canonical(value)
    if isinstance(value, Mapping):
        return {str(key): _value(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_value(item) for item in value]
    return value


def canonical(document: Mapping[str, Any]) -> dict[str, Any]:
    """Return the canonical form of an envelope or an error document.

    Parameters
    ----------
    document : Mapping
        A ``<tool>-result/1`` envelope (``CommandResult.to_dict()``) or a
        ``<tool>-error/1`` document (:func:`szkarpawa.error_document`).

    Returns
    -------
    dict
        ``{"status", "result", "items"?, "notices"}`` of an envelope, ``{"error":
        {"code", "details"}}`` of an error document (see the module).

    Raises
    ------
    ValueError
        If ``document`` is neither.

    Examples
    --------
    >>> canonical({"schema": "toy-error/1", "code": "not_found", "message": "x",
    ...            "details": {"command": "y z"}, "exit_code": 3})
    {'error': {'code': 'not_found', 'details': {'command': 'y z'}}}
    """
    if _is_document(document, "-error/1"):
        return {
            "error": {
                "code": document["code"],
                "details": _value(document.get("details", {})),
            }
        }
    if not _is_document(document, "-result/1"):
        raise ValueError("Not an envelope or an error document of a tool")
    form: dict[str, Any] = {
        "status": document["status"],
        "result": _value(document["result"]),
    }
    if "items" in document:
        form["items"] = [
            {key: value for key, value in item.items() if key not in _DROPPED_ITEM_KEYS}
            for item in document["items"]
        ]
    form["notices"] = [
        {
            key: _value(notice[key])
            for key in ("level", "code", "details")
            if key in notice
        }
        for notice in document.get("notices", ())
    ]
    return form


def canonical_json(value: Any) -> str:
    """Return the canonical JSON text of a value: keys sorted, no blanks.

    Parameters
    ----------
    value : object
        A JSON-native value.

    Returns
    -------
    str
        The text (``NaN`` and infinities are refused).

    Examples
    --------
    >>> canonical_json({"b": 1, "a": [1.5, "ż"]})
    '{"a":[1.5,"ż"],"b":1}'
    """
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def digest(value: Any) -> str:
    """Return the SHA-256 of the canonical JSON of a value (UTF-8).

    Parameters
    ----------
    value : object
        A canonical form.

    Returns
    -------
    str
        64 lowercase hexadecimal digits.
    """
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _replaced(value: Any, directory: PurePath) -> Any:
    r"""Return ``value`` with ``directory`` written :data:`CASE_DIRECTORY` in strings.

    A string that names the directory gets ``/`` between the parts of its paths on
    every platform, so a corpus recorded on one holds on another. On Windows a string
    names it with ``\``, or with ``/`` where a result holds a ``Path``.
    """
    if isinstance(value, str):
        native, posix = str(directory), directory.as_posix()
        if native != posix and native in value:
            value = value.replace("\\", "/")
        return value.replace(posix, CASE_DIRECTORY)
    if isinstance(value, Mapping):
        return {key: _replaced(item, directory) for key, item in value.items()}
    if isinstance(value, list):
        return [_replaced(item, directory) for item in value]
    return value


# --- running a case -------------------------------------------------------------------


def corpus_path(directory: str | os.PathLike[str], command: str) -> Path:
    """Return the file of a command's corpus: ``<directory>/<group>/<verb>.json``.

    Parameters
    ----------
    directory : str or os.PathLike
        The corpus (``tests/reference``).
    command : str
        The catalog name (``"calc add"``).

    Returns
    -------
    pathlib.Path
        The file.
    """
    group, verb = command.split(" ", 1)
    return Path(directory) / group / f"{verb}.json"


@contextlib.contextmanager
def _case_directory(files: Path | None) -> Iterator[Path]:
    """Yield a temporary working directory holding a copy of ``files``."""
    base = Path(tempfile.mkdtemp(prefix="nogat-corpus-")).resolve()
    work = base / "case"
    try:
        if files is not None and files.is_dir():
            shutil.copytree(files, work)
        else:
            work.mkdir()
        with contextlib.chdir(work):
            yield work
    finally:
        shutil.rmtree(base, ignore_errors=True)


def run_case(
    tool: Tool,
    command: str,
    options: Mapping[str, Any],
    *,
    files: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Run one case of a command and return its canonical form.

    Parameters
    ----------
    tool : Tool
        The tool.
    command : str
        The catalog name.
    options : Mapping
        The options of the case.
    files : str or os.PathLike, optional
        The directory of the files the case reads; a temporary copy of it is the
        working directory of the run.

    Returns
    -------
    dict
        The canonical form of the envelope, or of the error document when the run
        fails (any exception: a tool's error keeps its code, any other is
        ``internal_error``).
    """
    from szkarpawa.exceptions import error_document

    with _case_directory(None if files is None else Path(files)) as work:
        try:
            document = tool.run_command(command, dict(options)).to_dict()
        except Exception as exc:
            document = error_document(exc, command, tool=tool.name)
        form: dict[str, Any] = _replaced(canonical(document), work)
        return form


# --- the files of the corpus ----------------------------------------------------------


@dataclass(frozen=True)
class Case:
    """One recorded case of a command.

    Attributes
    ----------
    name : str
        Its name, unique in the command (``example-1``).
    options : dict
        The options it runs with.
    canonical : dict
        The canonical form it gave when it was recorded.
    sha256 : str
        The digest of ``canonical``: it identifies the recording.
    iterative : str or None
        Why its floats are compared at :data:`ITERATIVE_BOUND`: the iterative
        optimizer its code path calls, set by the author who records it; ``None``
        compares them at :data:`RELATIVE_BOUND`.
    """

    name: str
    options: dict[str, Any]
    canonical: dict[str, Any]
    sha256: str
    iterative: str | None = None

    @property
    def bound(self) -> float:
        """float: the bound of its floats (see the module)."""
        return RELATIVE_BOUND if self.iterative is None else ITERATIVE_BOUND

    def to_dict(self) -> dict[str, Any]:
        """Return the case as the corpus file holds it."""
        data: dict[str, Any] = {
            "name": self.name,
            "options": self.options,
            "canonical": self.canonical,
            "sha256": self.sha256,
        }
        if self.iterative is not None:
            data["iterative"] = self.iterative
        return data


@dataclass(frozen=True)
class CommandCorpus:
    """The corpus of one command: its recorded version and cases.

    Attributes
    ----------
    command : str
        The catalog name.
    computation_version : int
        The version the cases were recorded under.
    cases : tuple of Case
        The cases.
    """

    command: str
    computation_version: int
    cases: tuple[Case, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Return the corpus as its file holds it."""
        return {
            "command": self.command,
            "computation_version": self.computation_version,
            "cases": [case.to_dict() for case in self.cases],
        }


def load(path: str | os.PathLike[str]) -> CommandCorpus:
    """Read the corpus file of one command.

    Parameters
    ----------
    path : str or os.PathLike
        The file (:func:`corpus_path`).

    Returns
    -------
    CommandCorpus
        Its command, version and cases.

    Raises
    ------
    ValueError
        If the file is not a corpus file, if a case's ``iterative`` is not a reason
        (a non-blank string), or if the command itself carries ``iterative``: a flag
        is per case.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        if "iterative" in data:
            raise ValueError(
                f"{path}: 'iterative' flags a case, not a command: move it to each "
                "case whose code path calls an iterative optimizer"
            )
        cases = tuple(
            Case(
                name=str(item["name"]),
                options=dict(item["options"]),
                canonical=dict(item["canonical"]),
                sha256=str(item["sha256"]),
                iterative=_reason(path, item),
            )
            for item in data["cases"]
        )
        return CommandCorpus(
            command=str(data["command"]),
            computation_version=int(data["computation_version"]),
            cases=cases,
        )
    except (KeyError, TypeError) as exc:
        raise ValueError(f"{path}: not a corpus file of a command: {exc}") from exc


def _reason(path: str | os.PathLike[str], item: Mapping[str, Any]) -> str | None:
    """Return the ``iterative`` reason of a case, ``None`` without the key."""
    if "iterative" not in item:
        return None
    reason = item["iterative"]
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(
            f"{path}: case {item.get('name')!r}: 'iterative' must name the iterative "
            f"optimizer its code path calls, not {reason!r}"
        )
    return reason


def _write(path: Path, corpus: CommandCorpus) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(corpus.to_dict(), ensure_ascii=False, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def _selected(
    tool: Tool,
    commands: Iterable[str] | None,
    exclude: Iterable[str],
    include_network: bool,
) -> list[Command]:
    if commands is not None:
        return [tool.get_command(name) for name in commands]
    left_out = set(exclude)
    return [
        command
        for command in tool.commands()
        if command.name not in left_out and (include_network or not command.network)
    ]


def record(
    tool: Tool,
    directory: str | os.PathLike[str],
    *,
    commands: Iterable[str] | None = None,
    exclude: Iterable[str] = DEFAULT_EXCLUDED,
    include_network: bool = False,
) -> list[Path]:
    """Record the cases of commands: their canonical forms and digests.

    A command whose file exists keeps its cases (names, options and ``iterative``
    flags) and gets their current canonical forms and its current
    ``computation_version``; a command without a file gets one case per catalog
    example (``example-<n>``), unflagged. Record after raising a command's version,
    for a new command, or after a dependency update whose cases all hold (see the
    module); never to make a failing check pass silently.

    Parameters
    ----------
    tool : Tool
        The tool.
    directory : str or os.PathLike
        The corpus (``tests/reference``).
    commands : iterable of str, optional
        The commands to record; by default every command but ``exclude`` and, without
        ``include_network``, those that use the network.
    exclude : iterable of str, optional
        Commands left out by default (:data:`DEFAULT_EXCLUDED`).
    include_network : bool, optional
        Record the commands that use the network too (with recorded answers).

    Returns
    -------
    list of pathlib.Path
        The files written.
    """
    written: list[Path] = []
    for command in _selected(tool, commands, exclude, include_network):
        path = corpus_path(directory, command.name)
        if path.exists():
            seeds = [
                (case.name, case.options, case.iterative) for case in load(path).cases
            ]
        else:
            seeds = [
                (f"example-{number}", dict(example), None)
                for number, example in enumerate(command.examples, start=1)
            ]
        files = path.with_suffix("")
        cases = []
        for name, options, iterative in seeds:
            form = run_case(tool, command.name, options, files=files)
            cases.append(Case(name, dict(options), form, digest(form), iterative))
        _write(
            path, CommandCorpus(command.name, command.computation_version, tuple(cases))
        )
        written.append(path)
    return written


# --- comparison -----------------------------------------------------------------------


@dataclass(frozen=True)
class Difference:
    """One difference between a recorded canonical form and the current one.

    Attributes
    ----------
    path : str
        Where it is (``result.ratio``, ``notices[0].code``).
    recorded, current : object
        The two values (``None`` for a missing one).
    relative : float or None
        The difference of two floating values relative to the larger of 1 and their
        magnitudes, ``|a - b| / max(1, |a|, |b|)``, which a case's bound limits;
        ``None`` for any other difference.
    """

    path: str
    recorded: Any
    current: Any
    relative: float | None = None


@dataclass(frozen=True)
class Comparison:
    """The differences of two canonical forms.

    Attributes
    ----------
    differences : tuple of Difference
        Every difference, in document order.
    """

    differences: tuple[Difference, ...]

    @property
    def largest_relative(self) -> float | None:
        """Float or None: the largest relative difference of floating values."""
        values = [
            item.relative for item in self.differences if item.relative is not None
        ]
        return max(values) if values else None

    def holds(self, bound: float = RELATIVE_BOUND) -> bool:
        """Return whether every difference is of floats within ``bound``.

        Parameters
        ----------
        bound : float, optional
            The case's bound (:attr:`Case.bound`).

        Returns
        -------
        bool
            ``True`` for no difference, or only floats with ``relative <= bound``.
        """
        return all(
            item.relative is not None and item.relative <= bound
            for item in self.differences
        )


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _relative(first: float, second: float) -> float:
    return abs(first - second) / max(1.0, abs(first), abs(second))


def _walk(recorded: Any, current: Any, path: str, found: list[Difference]) -> None:
    if isinstance(recorded, Mapping) and isinstance(current, Mapping):
        for key in [*recorded, *(key for key in current if key not in recorded)]:
            where = f"{path}.{key}" if path else str(key)
            if key not in current or key not in recorded:
                found.append(Difference(where, recorded.get(key), current.get(key)))
            else:
                _walk(recorded[key], current[key], where, found)
        return
    if isinstance(recorded, list) and isinstance(current, list):
        if len(recorded) != len(current):
            found.append(Difference(path, recorded, current))
            return
        for number, (left, right) in enumerate(zip(recorded, current, strict=True)):
            _walk(left, right, f"{path}[{number}]", found)
        return
    if recorded == current and type(recorded) is type(current):
        return
    if (
        _number(recorded)
        and _number(current)
        and (isinstance(recorded, float) or isinstance(current, float))
        and math.isfinite(recorded)
        and math.isfinite(current)
    ):
        found.append(Difference(path, recorded, current, _relative(recorded, current)))
        return
    found.append(Difference(path, recorded, current))


def compare(recorded: Any, current: Any) -> Comparison:
    """Compare a recorded canonical form with the current one.

    Parameters
    ----------
    recorded, current : object
        Two canonical forms.

    Returns
    -------
    Comparison
        The differences; a pair of floating values (or of an integer and a float)
        carries its relative difference, ``|a - b| / max(1, |a|, |b|)``.

    Examples
    --------
    >>> found = compare({"result": {"q": 1.0}}, {"result": {"q": 1.0 + 1e-15}})
    >>> found.holds(), found.differences[0].path
    (True, 'result.q')
    """
    found: list[Difference] = []
    _walk(recorded, current, "", found)
    return Comparison(tuple(found))


# --- checking -------------------------------------------------------------------------

FindingKind = Literal["missing", "unknown", "corrupt", "version_changed", "changed"]


@dataclass(frozen=True)
class Finding:
    """One failure of the corpus check, naming its command.

    Attributes
    ----------
    command : str
        The command.
    kind : str
        One of ``missing``, ``unknown``, ``corrupt``, ``version_changed``,
        ``changed``. ``missing``: the command has no corpus; ``unknown``: a corpus
        names no command of the catalog; ``corrupt``: a stored digest is not that of
        its canonical form; ``version_changed``: the catalog's version differs from
        the recorded one (record again); ``changed``: a result changed under the same
        version beyond its case's bound (raise it).
    message : str
        What happened and what to do.
    case : str or None
        The case, where one is concerned.
    largest_relative : float or None
        The largest relative difference of floating values of the case.
    """

    command: str
    kind: FindingKind
    message: str
    case: str | None = None
    largest_relative: float | None = None


@dataclass(frozen=True)
class Report:
    """The outcome of a corpus check.

    Attributes
    ----------
    findings : tuple of Finding
        The failures; empty when the corpus holds.
    cases : int
        The cases run.
    """

    findings: tuple[Finding, ...]
    cases: int

    @property
    def ok(self) -> bool:
        """bool: no finding."""
        return not self.findings

    def text(self) -> str:
        """Return the findings, one line each, for the failure of a test."""
        return "\n".join(finding.message for finding in self.findings)


def _shown(value: Any) -> str:
    text = canonical_json(value) if value is not None else "missing"
    return text if len(text) <= 80 else text[:79] + "…"


def _case_finding(command: Command, case: Case, comparison: Comparison) -> Finding:
    largest = comparison.largest_relative
    first = next(
        item
        for item in comparison.differences
        if item.relative is None or item.relative > case.bound
    )
    extra = f"; largest relative difference {largest:.3g}" if largest else ""
    flag = "iterative, " if case.iterative is not None else ""
    return Finding(
        command.name,
        "changed",
        (
            f"{command.name!r}, case {case.name!r}: the result changed while "
            f"computation_version stays {command.computation_version}: raise it and "
            f"record the corpus again ({len(comparison.differences)} difference(s), "
            f"at {first.path or '(root)'}: {_shown(first.recorded)} -> "
            f"{_shown(first.current)}{extra}; {flag}bound {case.bound:g})"
        ),
        case.name,
        largest,
    )


def check(
    tool: Tool,
    directory: str | os.PathLike[str],
    *,
    commands: Iterable[str] | None = None,
    exclude: Iterable[str] = DEFAULT_EXCLUDED,
    include_network: bool = False,
) -> Report:
    """Run the recorded cases and compare them with the corpus.

    Parameters
    ----------
    tool : Tool
        The tool.
    directory : str or os.PathLike
        The corpus (``tests/reference``).
    commands : iterable of str, optional
        The commands to check; by default every command but ``exclude`` and, without
        ``include_network``, those that use the network.
    exclude : iterable of str, optional
        Commands without a corpus (:data:`DEFAULT_EXCLUDED`).
    include_network : bool, optional
        Check the commands that use the network too.

    Returns
    -------
    Report
        The findings (see :class:`Finding`) and the number of cases run.
    """
    selected = _selected(tool, commands, exclude, include_network)
    findings: list[Finding] = []
    count = 0
    if commands is None:
        names = {command.name for command in tool.commands()}
        for path in sorted(Path(directory).glob("*/*.json")):
            named = load(path).command
            if named not in names:
                findings.append(
                    Finding(
                        named,
                        "unknown",
                        f"{path}: the corpus of {named!r}, which the catalog does not "
                        "have: delete it",
                    )
                )
    for command in selected:
        path = corpus_path(directory, command.name)
        if not path.exists():
            findings.append(
                Finding(
                    command.name,
                    "missing",
                    f"{command.name!r} has no reference corpus ({path}): record it",
                )
            )
            continue
        corpus = load(path)
        if corpus.computation_version != command.computation_version:
            findings.append(
                Finding(
                    command.name,
                    "version_changed",
                    (
                        f"{command.name!r}: the corpus records computation_version "
                        f"{corpus.computation_version}, the catalog has "
                        f"{command.computation_version}: record its cases again in "
                        "the commit that raised it"
                    ),
                )
            )
            continue
        files = path.with_suffix("")
        for case in corpus.cases:
            if digest(case.canonical) != case.sha256:
                findings.append(
                    Finding(
                        command.name,
                        "corrupt",
                        (
                            f"{command.name!r}, case {case.name!r}: the stored digest "
                            "is not that of the stored result; record it again"
                        ),
                        case.name,
                    )
                )
                continue
            count += 1
            current = run_case(tool, command.name, case.options, files=files)
            comparison = compare(case.canonical, current)
            if comparison.holds(case.bound):
                continue
            findings.append(_case_finding(command, case, comparison))
    return Report(tuple(findings), count)


def assert_corpus(
    tool: Tool,
    directory: str | os.PathLike[str],
    *,
    commands: Iterable[str] | None = None,
    exclude: Iterable[str] = DEFAULT_EXCLUDED,
    include_network: bool = False,
) -> Report:
    """Check the corpus and fail with every finding, each naming its command.

    Parameters
    ----------
    tool : Tool
        The tool.
    directory : str or os.PathLike
        The corpus (``tests/reference``).
    commands, exclude, include_network
        As in :func:`check`.

    Returns
    -------
    Report
        The report of a corpus that holds.

    Raises
    ------
    AssertionError
        If any finding: its message lists them.
    """
    report = check(
        tool,
        directory,
        commands=commands,
        exclude=exclude,
        include_network=include_network,
    )
    if not report.ok:
        raise AssertionError(
            f"The reference corpus of {tool.name} fails ({len(report.findings)} "
            f"finding(s)):\n{report.text()}"
        )
    return report


# --- command line ---------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    """Record or check a tool's corpus from the command line.

    ``python -m szkarpawa.testing.corpus record|check --tool <module>:<attribute>
    --directory tests/reference [--command NAME ...] [--include-network]``.

    Parameters
    ----------
    argv : sequence of str, optional
        The arguments; ``sys.argv[1:]`` by default.

    Returns
    -------
    int
        0 when recorded or when the corpus holds, 1 when the check finds failures.
    """
    from szkarpawa.tool import load_tool

    parser = argparse.ArgumentParser(
        prog="python -m szkarpawa.testing.corpus",
        description="Record or check the reference corpus of a tool (CMP-2.9).",
    )
    parser.add_argument("action", choices=("record", "check"))
    parser.add_argument("--tool", required=True, help="<module>:<attribute> of a Tool")
    parser.add_argument("--directory", required=True, help="the corpus directory")
    parser.add_argument("--command", action="append", help="a command (repeatable)")
    parser.add_argument("--include-network", action="store_true")
    arguments = parser.parse_args(argv)
    tool = load_tool(arguments.tool)
    if arguments.action == "record":
        for path in record(
            tool,
            arguments.directory,
            commands=arguments.command,
            include_network=arguments.include_network,
        ):
            print(path)
        return 0
    report = check(
        tool,
        arguments.directory,
        commands=arguments.command,
        include_network=arguments.include_network,
    )
    print(report.text() if not report.ok else f"{report.cases} case(s) hold")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
