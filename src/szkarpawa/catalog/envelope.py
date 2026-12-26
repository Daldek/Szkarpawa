"""Result envelope ``<tool>-result/1`` and the return protocol of operations.

:func:`~szkarpawa.run_command` wraps what an operation returns in a
:class:`CommandResult`, the one document that the CLI (``--json``), the MCP server,
the REST server and Python callers share (Nogat ``result-1``, AGI-4.2)::

    {
      "schema": "hydrolog-result/1",
      "tool": "hydrolog",
      "version": "0.13.0",
      "command": "tc kirpich",
      "check": false,
      "status": "ok",
      "result": {"schema": "hydrolog-tc-kirpich/1", "...": "..."},
      "computation_version": 1,
      "notices": [{"level": "warning", "code": "...", "message": "..."}],
      "inputs": {"length_km": 8.2, "slope_m_per_m": 0.023}
    }

``result`` is the domain document of the command: its ``to_dict()`` plus the ``schema``
key of the catalog entry (``Command.result_schema``). A command that writes files lists
them in ``result["files"]`` as ``{path, size_bytes, sha256, status}`` (DEV-19.19, status
``written`` or ``replaced``). ``computation_version`` is the integer of the command
(``Command.computation_version``, CMP-2.9), raised whenever the result or error of the
command for the same input and options can change, so a consumer that stores results
compares it instead of the tool's version; ``formula_versions``, beside it, names the
``formula_version`` of each Tier A formula that gave the result (CMP-2.8). ``inputs``
(the normalized options of the call) is an addition of the framework; ``page`` appears
for paginated collections. A run with data of a provider whose terms bind its products
has ``attribution`` and ``terms_notice`` after ``result`` (and a batch's ``items``): the
lines the providers' terms require on every product (Nogat DEV-20.6, DEV-20.7;
:mod:`szkarpawa._attribution`), absent without such data. A run that read files has
``provenance``: its ``inputs``, each file with its option, its SHA-256 and what is known
of it, and ``files``, the ``PROVENANCE.json`` written beside a CSV (Nogat DAT-7.1;
:mod:`szkarpawa._provenance`). A failing command raises (see
:func:`szkarpawa.error_document`) and leaves no partial state, so ``status`` is
``"ok"``, except for a batch command (``commands batch``): it lists the outcome of each
of its calls in ``items`` (:class:`Item`, ``{id, status, code?, reason?, message?}``)
and its ``status`` is ``"partial"`` when some of them failed and ``"failed"`` when all
did (the outcomes of ERR §1; the command line exits with 10 and 11 and still prints the
envelope).

Return protocol of an operation
-------------------------------
An operation (the function a command names) returns either

1. **a plain result** -- a :class:`~szkarpawa.JsonResultMixin` dataclass, a
   ``dict``, a ``list`` or a scalar; the envelope gets no notices and no files,
   except the files named by the optional ``output_files()`` method below; or
2. **an** :class:`OperationOutput` -- ``OperationOutput(result, notices, files)``:
   the wrapper carries the result together with the non-fatal :class:`Notice`
   objects (short series, values removed, extrapolation...), the paths of the
   files the operation wrote, the attribution of the providers of its own data and, for
   a batch, the :class:`Item` of each unit.

A result object may additionally expose ``output_files()`` returning an iterable of
paths it wrote; these are added to ``result["files"]`` after the files of the
wrapper (duplicates removed). Every reported file must exist when the operation
returns: the envelope records its absolute ``path``, ``size_bytes`` and ``sha256``,
and a missing file is an ``io_error``. A file listed in ``OperationOutput.replaced``
has the status ``replaced`` (it existed before), every other one ``written``.

Notices are *non-fatal* observations. Anything that prevents a result is an
exception (:class:`~szkarpawa.SzkarpawaError`), not a notice. Every notice has a
stable ``code`` of the tool's :class:`~szkarpawa.NoticeRegistry` and, when its
English ``message`` holds values, those values in ``details`` (the key appears only
when there are any). An operation builds its notices with the registry's ``notice``.
A tool reports its observations as warnings of
:class:`~szkarpawa.SzkarpawaWarning` (a ``UserWarning`` whose class names the code:
a short sample, a value outside the applicability range...); :func:`capture_warnings`
turns them into notices inside an operation::

    with capture_warnings() as notices:
        result = FloodFrequencyAnalysis(maxima).fit_gev()
    return OperationOutput(result, notices)
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import warnings
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from szkarpawa._attribution import AttributionLike, merge
from szkarpawa._serialization import to_jsonable
from szkarpawa._warnings import SzkarpawaWarning, warning_code
from szkarpawa.exceptions import OutputError


def result_schema(tool: str) -> str:
    """Return the ``schema`` of the result envelope of ``tool``: ``<tool>-result/1``.

    Parameters
    ----------
    tool : str
        Name of the tool (``"hydrolog"``).

    Returns
    -------
    str
        The schema id (AGI-4.2).

    Examples
    --------
    >>> result_schema("hydrolog")
    'hydrolog-result/1'
    """
    return f"{tool}-result/1"


FileStatus = Literal["written", "replaced"]

NoticeLevel = Literal["info", "warning"]
NOTICE_LEVELS: Final[tuple[str, ...]] = ("info", "warning")

_NOTICE_CODE = re.compile(r"[a-z][a-z0-9_]*")
_HASH_CHUNK = 1 << 20
_WARNING_LOCK = threading.Lock()


@dataclass(frozen=True)
class Notice:
    """Non-fatal observation reported next to a result.

    Parameters
    ----------
    level : {"info", "warning"}
        Severity.
    code : str
        Stable machine-readable ``snake_case`` identifier, a code of the registry
        :data:`hydrolog.catalog.notices.NOTICES` (``"missing_values_removed"``).
    message : str
        Human-readable message (English).
    details : Mapping, optional
        The values that the message holds, under the keys that the registry lists for
        the code (``{"missing": 2, "total": 14, "first_date": "2023-11-08"}``);
        ``None`` when there are none. Not compared: two notices with the same level,
        code and message are equal.

    Raises
    ------
    ValueError
        If ``level`` is unknown, ``code`` is not ``snake_case`` or ``message`` is
        empty.
    """

    level: NoticeLevel
    code: str
    message: str
    details: Mapping[str, Any] | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        """Validate the field values."""
        if self.level not in NOTICE_LEVELS:
            raise ValueError(
                f"Unknown notice level {self.level!r}; "
                f"allowed: {', '.join(NOTICE_LEVELS)}"
            )
        if not _NOTICE_CODE.fullmatch(self.code):
            raise ValueError(f"Notice code {self.code!r} must be snake_case")
        if not self.message.strip():
            raise ValueError("Notice message must not be empty")

    def to_dict(self) -> dict[str, Any]:
        """Return ``{"level", "code", "message"}`` and ``details`` when there are any.

        ``details`` is JSON-native (:func:`~hydrolog._serialization.to_jsonable`).
        """
        document: dict[str, Any] = {
            "level": self.level,
            "code": self.code,
            "message": self.message,
        }
        if self.details:
            document["details"] = to_jsonable(dict(self.details))
        return document


ItemStatus = Literal["ok", "failed"]


@dataclass(frozen=True)
class Item:
    """Outcome of one unit of a batch (AGI-4.2 ``items``).

    Parameters
    ----------
    id : int or str
        The unit: for ``commands batch`` the line of its call in the input file.
    status : {"ok", "failed"}
        The outcome of the unit.
    code : str, optional
        Error code of a failed unit (a registry code).
    reason : str, optional
        ``details.reason`` of that error, when it has one.
    message : str, optional
        English message of that error.

    Raises
    ------
    ValueError
        If ``status`` is unknown, or a failed unit has no ``code``.
    """

    id: int | str
    status: ItemStatus
    code: str | None = None
    reason: str | None = None
    message: str | None = None

    def __post_init__(self) -> None:
        """Validate the field values."""
        if self.status not in ("ok", "failed"):
            raise ValueError(
                f"Unknown item status {self.status!r}; allowed: ok, failed"
            )
        if self.status == "failed" and not self.code:
            raise ValueError("A failed item needs the code of its error")

    def to_dict(self) -> dict[str, Any]:
        """Return ``{"id", "status"}`` and the given ``code``, ``reason``, ``message``.

        Returns
        -------
        dict
            The outcome of the unit, without the fields it does not have.
        """
        document: dict[str, Any] = {"id": self.id, "status": self.status}
        for key in ("code", "reason", "message"):
            value = getattr(self, key)
            if value is not None:
                document[key] = value
        return document


@dataclass(frozen=True)
class FileRecord:
    """File written by a command, as listed in ``result["files"]`` (DEV-19.19).

    Parameters
    ----------
    path : str
        Absolute path of the file.
    size_bytes : int
        Size of the file in bytes.
    sha256 : str
        Hex SHA-256 digest of the file content.
    status : {"written", "replaced"}, optional
        ``"replaced"`` when the file existed before (``force``), else ``"written"``.
    """

    path: str
    size_bytes: int
    sha256: str
    status: FileStatus = "written"

    def to_dict(self) -> dict[str, Any]:
        """Return ``{"path", "size_bytes", "sha256", "status"}``."""
        return {
            "path": self.path,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "status": self.status,
        }


@dataclass(frozen=True)
class OperationOutput:
    """Operation result together with its notices and written files.

    Parameters
    ----------
    result : object
        The result (a ``JsonResultMixin`` dataclass, ``dict``, ``list``...).
    notices : sequence of Notice, optional
        Non-fatal observations.
    files : sequence of str or os.PathLike, optional
        Paths of the files the operation wrote (absolute; they must exist).
    replaced : sequence of str or os.PathLike, optional
        The files among ``files`` that existed before and were replaced.
    check : bool, optional
        The result is the plan of a ``check`` run, nothing was written.
    page : Mapping, optional
        ``{"total", "next_cursor", "truncated"}`` of a paginated collection.
    attribution : AttributionLike or None, optional
        The lines of the providers of data the operation obtained itself (a depth it
        fetched); the lines of its input files and of its option ``attribution`` are
        collected by :func:`~szkarpawa.run_command`.
    items : sequence of Item, optional
        The outcome of each unit of a batch; ``None`` for every other command.
    """

    result: Any
    notices: Sequence[Notice] = ()
    files: Sequence[str | os.PathLike[str]] = ()
    replaced: Sequence[str | os.PathLike[str]] = ()
    check: bool = False
    page: Mapping[str, Any] | None = None
    attribution: AttributionLike | None = None
    items: Sequence[Item] | None = None


@contextlib.contextmanager
def capture_warnings(
    categories: tuple[type[Warning], ...] = (UserWarning,),
) -> Iterator[list[Notice]]:
    """Turn Python warnings raised inside the block into notices.

    A tool signals non-fatal observations (a short sample, a value outside the
    applicability range...) with ``warnings.warn`` of a
    :class:`~szkarpawa.SzkarpawaWarning`. Inside this block every warning of the
    given ``categories`` is recorded instead of printed and, when the block ends,
    appended to the yielded list as a :class:`Notice`, identical ones once:

    * a ``SzkarpawaWarning`` gives the level, code, message and details of its class
      (code ``outside_applicability`` with ``method``, ``parameter``, ``value``...);
    * any other warning (of NumPy, SciPy...) gives level ``"warning"``, its message
      and the code of the requested category that it belongs to, never a class name
      of another library: ``user_warning`` for the ``UserWarning`` family,
      ``runtime_warning`` for ``RuntimeWarning``.

    Warnings of other categories are re-issued unchanged after the block. Blocks are
    serialized by a lock because ``warnings.catch_warnings`` changes process-wide
    state; keep the block to the computation itself.

    Parameters
    ----------
    categories : tuple of type, optional
        Warning classes to capture, by default ``(UserWarning,)``.

    Yields
    ------
    list of Notice
        Empty inside the block; filled when the block ends, so read it afterwards.

    Examples
    --------
    >>> import warnings
    >>> from szkarpawa import UnreferencedFormula
    >>> with capture_warnings() as notices:
    ...     warnings.warn(
    ...         UnreferencedFormula(formula="f", title="F", formula_version=1)
    ...     )
    ...     warnings.warn("an observation of another library", UserWarning)
    >>> [n.code for n in notices]
    ['unreferenced_formula', 'user_warning']
    """
    notices: list[Notice] = []
    with _WARNING_LOCK:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            yield notices
        seen: dict[Notice, None] = {}
        for item in caught:
            matched = [c for c in categories if issubclass(item.category, c)]
            if matched:
                seen.setdefault(_captured_notice(item, matched[0]))
            else:
                warnings.warn_explicit(
                    item.message, item.category, item.filename, item.lineno
                )
        notices.extend(seen)


def notice_of(warning: SzkarpawaWarning) -> Notice:
    """Return the notice a warning of the framework or of a tool becomes."""
    return Notice(warning.level, warning.code(), str(warning), warning.details or None)


def _captured_notice(item: warnings.WarningMessage, category: type[Warning]) -> Notice:
    """Return the notice of a warning captured as one of ``category`` (see above)."""
    message = item.message
    if isinstance(message, SzkarpawaWarning):
        return notice_of(message)
    text = str(message).strip() or item.category.__name__
    return Notice("warning", warning_code(category), text)


def sha256_file(path: str | os.PathLike[str]) -> str:
    """Return the hex SHA-256 digest of a file.

    Parameters
    ----------
    path : str or os.PathLike
        File to hash.

    Returns
    -------
    str
        64-character lowercase hex digest.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(_HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _file_records(
    paths: Iterable[str | os.PathLike[str]],
    replaced: Iterable[str | os.PathLike[str]] = (),
) -> tuple[FileRecord, ...]:
    replaced_paths = {os.path.abspath(os.fspath(item)) for item in replaced}
    records: dict[str, FileRecord] = {}
    for item in paths:
        path = os.path.abspath(os.fspath(item))
        if path in records:
            continue
        if not os.path.isfile(path):
            raise OutputError(
                f"The operation reported an output file that does not exist: {path}",
                details={"path": path},
            )
        records[path] = FileRecord(
            path=path,
            size_bytes=os.path.getsize(path),
            sha256=sha256_file(path),
            status="replaced" if path in replaced_paths else "written",
        )
    return tuple(records.values())


def _beside(document: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    """Return ``document`` with ``old`` right after ``new``, with its value."""
    if new not in document:
        return document
    written: dict[str, Any] = {}
    for key, value in document.items():
        if key == old:
            continue
        written[key] = value
        if key == new:
            written[old] = value
    return written


@dataclass(frozen=True)
class CommandResult:
    """Envelope of a successful command run (``<tool>-result/1``).

    Parameters
    ----------
    command : str
        Catalog name of the command (``"tc kirpich"``).
    inputs : Mapping[str, Any]
        Normalized options the operation was called with (defaults applied, paths
        resolved to absolute).
    result : object
        What the operation returned; serialized by :meth:`to_dict`.
    result_schema : str
        Id of the domain document of the command (``"hydrolog-tc-kirpich/1"``); the
        ``schema`` key of the serialized ``result``.
    tool : str
        Name of the tool that ran the command (``"hydrolog"``): ``tool`` of the
        envelope and the prefix of its ``schema``.
    version : str
        Version of the tool's package (``version`` of the envelope).
    computation_version : int, optional
        The computation version of the command (``Command.computation_version``,
        CMP-2.9), by default 1.
    files : tuple of FileRecord, optional
        Files the command wrote, with size and SHA-256; listed in ``result["files"]``.
    notices : tuple of Notice, optional
        Non-fatal observations of the operation.
    check : bool, optional
        The run was a plan without effects.
    page : Mapping, optional
        Pagination of a collection result.
    items : tuple of Item, optional
        The outcome of each unit of a batch; ``None`` for every other command.
    attribution : tuple of str, optional
        The attribution lines the providers' terms require for the data of the run
        (``attribution`` of the envelope; Nogat DEV-20.6).
    terms_notice : tuple of str, optional
        The links to the terms that apply to the data, one line each
        (``terms_notice`` of the envelope; Nogat DEV-20.7).
    formula_versions : Mapping of str to int, optional
        The ``formula_version`` of each Tier A formula with a spec that gave the
        result, by the name of its spec (``formula_versions`` of the envelope, absent
        when none ran; Nogat CMP-2.8, :mod:`szkarpawa._formula_versions`).
    provenance : Mapping, optional
        Where the result comes from beside the program and the computation (Nogat
        DAT-7.1): ``inputs`` and ``files`` (``provenance`` of the envelope, absent when
        empty).
    deprecated_fields : tuple of (str, str), optional
        Pairs ``(old, new)`` of the command (``Command.deprecated_result_fields``):
        :meth:`to_dict` writes the field ``old`` of the result right after ``new``,
        with its value, for the readers of a former name (Nogat ECO-101).
    """

    command: str
    inputs: Mapping[str, Any]
    result: Any
    result_schema: str
    tool: str
    version: str
    computation_version: int = 1
    files: tuple[FileRecord, ...] = ()
    notices: tuple[Notice, ...] = ()
    check: bool = False
    page: Mapping[str, Any] | None = None
    items: tuple[Item, ...] | None = None
    attribution: tuple[str, ...] = ()
    terms_notice: tuple[str, ...] = ()
    formula_versions: Mapping[str, int] = field(default_factory=dict)
    provenance: Mapping[str, Any] = field(default_factory=dict)
    deprecated_fields: tuple[tuple[str, str], ...] = ()

    @property
    def status(self) -> Literal["ok", "partial", "failed"]:
        """str: ``"ok"``; for a batch with failed units ``"partial"`` or ``"failed"``.

        A failing command raises instead. A batch is ``"failed"`` when no unit
        succeeded and ``"partial"`` when some did (ERR §1).
        """
        if not self.items or all(item.status == "ok" for item in self.items):
            return "ok"
        return (
            "partial" if any(item.status == "ok" for item in self.items) else "failed"
        )

    @classmethod
    def from_output(
        cls,
        command: str,
        inputs: Mapping[str, Any],
        output: object,
        result_schema: str,
        *,
        tool: str,
        version: str,
        computation_version: int = 1,
        attribution: AttributionLike | None = None,
        formula_versions: Mapping[str, int] | None = None,
    ) -> CommandResult:
        """Build the envelope from what an operation returned.

        Parameters
        ----------
        command : str
            Catalog name of the command.
        inputs : Mapping[str, Any]
            Normalized options of the call.
        output : object
            Return value of the operation: a result or an :class:`OperationOutput`
            (see the module docstring for the protocol).
        result_schema : str
            Id of the domain document of the command.
        tool : str
            Name of the tool.
        version : str
            Version of the tool's package.
        computation_version : int, optional
            The computation version of the command, by default 1.
        attribution : AttributionLike, optional
            The lines the run collected (input files, the option ``attribution``);
            merged with those of an :class:`OperationOutput`.
        formula_versions : Mapping of str to int, optional
            The formulas the run recorded
            (:func:`szkarpawa._formula_versions.recording`).

        Returns
        -------
        CommandResult
            Envelope with the unwrapped result, the notices, the written files and the
            providers' lines.

        Raises
        ------
        OutputError
            If a reported output file does not exist.
        """
        notices: tuple[Notice, ...] = ()
        paths: list[str | os.PathLike[str]] = []
        replaced: list[str | os.PathLike[str]] = []
        check = False
        page: Mapping[str, Any] | None = None
        items: tuple[Item, ...] | None = None
        result = output
        cited = attribution
        if isinstance(output, OperationOutput):
            result = output.result
            notices = tuple(output.notices)
            paths.extend(output.files)
            replaced.extend(output.replaced)
            check = output.check
            page = output.page
            cited = merge(output.attribution, cited)
            items = None if output.items is None else tuple(output.items)
        reporter = getattr(result, "output_files", None)
        if callable(reporter):
            paths.extend(reporter())
        return cls(
            command=command,
            inputs=inputs,
            result=result,
            result_schema=result_schema,
            tool=tool,
            version=version,
            computation_version=computation_version,
            files=_file_records(paths, replaced),
            notices=notices,
            check=check,
            page=page,
            items=items,
            attribution=tuple(cited.lines) if cited else (),
            terms_notice=tuple(cited.terms_notice) if cited else (),
            formula_versions=dict(formula_versions or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the envelope to a JSON-compatible ``<tool>-result/1`` dict.

        Returns
        -------
        dict
            ``schema``, ``tool``, ``version``, ``command``, ``check``, ``status``,
            ``result`` (via :func:`~szkarpawa.to_jsonable`, a document with its
            ``schema`` first and, when files were written, ``files``),
            ``computation_version``, ``formula_versions`` when a formula with a spec
            gave the result (by the name of the spec, sorted), ``items`` for a batch,
            ``attribution`` and ``terms_notice`` when the run had a provider's data,
            ``provenance`` when it read a file,
            ``notices``, ``inputs`` and, for a collection, ``page``.

        Raises
        ------
        TypeError
            If the result holds an object that has no JSON form, or is not a
            document (a mapping).
        """
        document = to_jsonable(self.result)
        if not isinstance(document, dict):
            raise TypeError(
                f"The result of {self.command!r} must be a document (a mapping), "
                f"got {type(document).__name__}"
            )
        domain = {"schema": self.result_schema, **document}
        for old, new in self.deprecated_fields:
            domain = _beside(domain, old, new)
        if self.files:
            domain["files"] = [record.to_dict() for record in self.files]
        envelope: dict[str, Any] = {
            "schema": result_schema(self.tool),
            "tool": self.tool,
            "version": self.version,
            "command": self.command,
            "check": self.check,
            "status": self.status,
            "result": domain,
            "computation_version": self.computation_version,
        }
        if self.formula_versions:
            envelope["formula_versions"] = dict(sorted(self.formula_versions.items()))
        if self.items is not None:
            envelope["items"] = [item.to_dict() for item in self.items]
        if self.attribution:
            envelope["attribution"] = list(self.attribution)
        if self.terms_notice:
            envelope["terms_notice"] = list(self.terms_notice)
        if self.provenance:
            envelope["provenance"] = to_jsonable(dict(self.provenance))
        envelope["notices"] = [notice.to_dict() for notice in self.notices]
        envelope["inputs"] = to_jsonable(dict(self.inputs))
        if self.page is not None:
            envelope["page"] = to_jsonable(dict(self.page))
        return envelope

    def to_json(self, indent: int | None = None) -> str:
        """Serialize the envelope to JSON text.

        Parameters
        ----------
        indent : int, optional
            Indentation of the output; ``None`` gives a single line.

        Returns
        -------
        str
            UTF-8-safe JSON (``ensure_ascii=False``, no ``NaN``).
        """
        return json.dumps(
            self.to_dict(), ensure_ascii=False, allow_nan=False, indent=indent
        )
