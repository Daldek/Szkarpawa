"""Lookup, validation, catalog documents and execution of a tool's commands.

The functions take the :class:`~szkarpawa.Tool` first; the tool exposes them as its
methods, the five of AGI-2.1 among them (:meth:`~szkarpawa.Tool.run_command`...):

* :func:`get_command` -- a command of the catalog by name or ``operation_id``;
* :func:`list_commands` and :func:`command_schema` -- the command list and the
  ``<tool>-commands/1`` document of one command;
* :func:`validate_command` -- validation and normalization of option values;
* :func:`check_command` and :func:`run_command` -- the plan of a writing command, and
  validation, path policy, execution and the result envelope.

Validation errors
-----------------
All validation failures are :class:`~szkarpawa.InvalidParameterError`
(``validation_error``) whose ``details`` hold ``option`` and a machine-readable
``reason``:

=====================  ============================================================
reason                 meaning (extra ``details`` keys)
=====================  ============================================================
``unknown_option``     option not declared by the command (``allowed``)
``unknown_command``    no command has the name (``command``, ``suggestions``)
``missing_option``     required option missing, or no complete ``one_of`` group
                       (``groups``, ``given``, ``missing``)
``one_of``             several complete ``one_of`` groups (``groups``, ``given``), or
                       two options of ``Command.exclusive`` (``given``)
``wrong_type``         wrong JSON type (``expected``, ``value``, ``got``; ``index``
                       inside lists)
``not_finite``         NaN or infinity where a finite number is required
``out_of_range``       bound violated (``minimum``/``maximum``/``exclusive_minimum``/
                       ``exclusive_maximum``, ``value``)
``not_allowed``        value not among the choices (``allowed``, ``value``)
``empty``              empty string, path or list
``invalid_path``       path that cannot be used (NUL character, unresolvable)
``conflict``           a deprecated name of an option given beside the option, with
                       another value (``replacement``: the option)
=====================  ============================================================

The first seven are the reasons every tool shares (Nogat AGI-3.3). A path outside
``allowed_dirs`` is a :class:`~szkarpawa.ForbiddenPathError`.

A former name of a command or of an option (``Command.deprecated_names``,
``Option.former``; Nogat ECO-101) is taken as the current one:
:func:`get_command` finds the command by it, :func:`validate_command` takes the option
under its current name, and :func:`run_command` adds the notice ``deprecated`` to the
envelope for each former name of the call.

A command that another program's command replaces (``Command.replaced_by``; Nogat
ECO-108) runs as before, and :func:`run_command` puts the notice ``deprecated`` naming
the replacement first among the notices of every envelope (:func:`replaced_notice`);
:func:`list_commands` leaves it out, and so do the suggestions for an unknown name.

While an operation runs, :func:`~szkarpawa.current_tool` gives its tool and
:func:`call_allowed_dirs` the ``allowed_dirs`` of its call, so that ``commands batch``
applies the same path policy to the calls it runs.
"""

from __future__ import annotations

import dataclasses
import difflib
import importlib
import itertools
import os
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from szkarpawa._attribution import collecting
from szkarpawa._formula_versions import recording
from szkarpawa._provenance import describing, input_entries, write_provenance
from szkarpawa._warnings import noting
from szkarpawa.catalog.document import (
    Document,
    catalog_document,
    command_list,
    paginate,
)
from szkarpawa.catalog.envelope import CommandResult, Notice, notice_of
from szkarpawa.catalog.spec import Command
from szkarpawa.exceptions import (
    ForbiddenPathError,
    InvalidParameterError,
    SzkarpawaError,
)

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "call_allowed_dirs",
    "check_command",
    "command_schema",
    "get_command",
    "list_commands",
    "replaced_notice",
    "resolve_command",
    "run_command",
    "validate_command",
]

_ALLOWED_DIRS: ContextVar[tuple[str, ...] | None] = ContextVar(
    "szkarpawa_allowed_dirs", default=None
)
"""The ``allowed_dirs`` of the call whose operation is running (``None``: any path)."""

# --- catalog --------------------------------------------------------------------------


def get_command(tool: Tool, name_or_operation_id: str) -> Command:
    """Find a command of a tool by name or by ``operation_id``.

    Parameters
    ----------
    tool : Tool
        The tool whose catalog is searched.
    name_or_operation_id : str
        ``"tc kirpich"`` or ``"hydrolog_tc_kirpich"``, or a former name or
        ``operation_id`` of the command (``Command.deprecated_names``); surrounding and
        repeated whitespace is ignored.

    Returns
    -------
    Command
        The declaration.

    Raises
    ------
    InvalidParameterError
        If no command has this name (``details.reason`` ``unknown_command``;
        ``details.suggestions`` lists similar names) or the argument is not a string.
    """
    return resolve_command(tool, name_or_operation_id)[0]


def resolve_command(
    tool: Tool, name_or_operation_id: str
) -> tuple[Command, Notice | None]:
    """Find a command as :func:`get_command` does; tell a former name by a notice.

    Returns
    -------
    tuple of (Command, Notice or None)
        The declaration, and the notice ``deprecated`` when the argument is a former
        name of the command or a former ``operation_id``, which it names beside the
        current one of the same kind.

    Raises
    ------
    InvalidParameterError
        As :func:`get_command`.
    """
    if not isinstance(name_or_operation_id, str):
        raise InvalidParameterError(
            f"Command name must be a string, got {type(name_or_operation_id).__name__}",
            details={"option": "command", "reason": "wrong_type", "expected": "string"},
        )
    key = " ".join(name_or_operation_id.split())
    commands = tool.commands()
    for command in commands:
        if key in (command.name, command.operation_id):
            return command, None
        if key in command.deprecated_names:
            return command, tool.notices.deprecated(key, command.name, tool.removed_in)
        if key in command.deprecated_operation_ids:
            return command, tool.notices.deprecated(
                key, command.operation_id, tool.removed_in
            )
    candidates = {
        label: command.name
        for command in tool.listed_commands()
        for label in (command.name, command.operation_id)
    }
    close = difflib.get_close_matches(key, list(candidates), n=5, cutoff=0.6)
    suggestions = list(dict.fromkeys(candidates[label] for label in close))[:3]
    hint = "Run 'commands list' to see all commands."
    if suggestions:
        hint = f"Did you mean: {', '.join(suggestions)}? " + hint
    raise InvalidParameterError(
        f"Unknown command {name_or_operation_id!r}",
        details={
            "option": "command",
            "reason": "unknown_command",
            "command": name_or_operation_id,
            "suggestions": suggestions,
        },
        hint=hint,
    )


def replaced_notice(tool: Tool, command: Command) -> Notice | None:
    """Return the notice ``deprecated`` of a replaced command, or None.

    Parameters
    ----------
    tool : Tool
        The tool whose command it is: its ``removed_in`` is the version named.
    command : Command
        The declaration.

    Returns
    -------
    Notice or None
        ``deprecated`` with ``name`` the command's name, ``replacement`` its
        ``replaced_by`` and ``removed_in`` the tool's (Nogat ECO-108); ``None`` for a
        command of the tool's own (``replaced_by`` is ``None``).
    """
    if command.replaced_by is None:
        return None
    return tool.notices.deprecated(command.name, command.replaced_by, tool.removed_in)


def _resolve(tool: Tool, command: str | Command) -> Command:
    return command if isinstance(command, Command) else get_command(tool, command)


# --- validation -----------------------------------------------------------------------


def _check_one_of(command: Command, given: set[str]) -> None:
    if not command.one_of:
        return
    complete = [group for group in command.one_of if given.issuperset(group)]
    if len(complete) == 1:
        return
    groups = [list(group) for group in command.one_of]
    pretty = " or ".join("+".join(group) for group in command.one_of)
    details: dict[str, Any] = {
        "reason": "one_of",
        "groups": groups,
        "given": [
            name
            for name in dict.fromkeys(itertools.chain.from_iterable(command.one_of))
            if name in given
        ],
    }
    if complete:
        raise InvalidParameterError(
            f"Command {command.name!r} takes exactly one group of options "
            f"({pretty}), but several are given",
            details={"option": complete[1][0], **details},
            hint=f"Give only one of: {pretty}.",
        )
    closest = max(command.one_of, key=lambda group: len(given.intersection(group)))
    missing = [name for name in closest if name not in given]
    message = (
        f"Command {command.name!r} needs exactly one complete group of options: "
        f"{pretty}"
    )
    if given.intersection(closest):
        message += f"; missing for the closest group: {', '.join(missing)}"
    details["missing"] = missing
    raise InvalidParameterError(
        message,
        details={"option": missing[0], **details, "reason": "missing_option"},
        hint=f"Give one complete group: {pretty}.",
    )


def _check_at_most_one(command: Command, given: set[str]) -> None:
    for group in command.exclusive:
        both = [name for name in group if name in given]
        if len(both) > 1:
            raise InvalidParameterError(
                f"Options {' and '.join(both)} of command {command.name!r} exclude "
                "each other",
                details={"option": both[-1], "reason": "one_of", "given": both},
                hint=f"Give one of: {', '.join(group)}.",
            )


def validate_command(
    tool: Tool, name: str | Command, options: Mapping[str, object] | None = None
) -> dict[str, Any]:
    """Validate option values against the declaration of a command.

    Values must be JSON-native (numbers, strings, booleans, lists, objects); text
    such as ``"12.5"`` is not converted to a number -- the CLI does that before
    calling. ``None`` counts as "not given". Defaults are applied for the options
    that are not given; paths are kept as given (``run_command`` resolves them). A
    value given under a former name of an option (``Option.deprecated_names``) is
    taken under its current name.

    Parameters
    ----------
    tool : Tool
        The tool whose command it is.
    name : str or Command
        Command name or ``operation_id`` (or a :class:`Command` instance).
    options : Mapping[str, object], optional
        Option values by option name.

    Returns
    -------
    dict
        Normalized options in catalog order, including defaults, under their current
        names.

    Raises
    ------
    InvalidParameterError
        If the command does not exist, ``options`` is not a mapping, an option is
        unknown, required but
        missing, of the wrong type or outside its bounds/choices, or the ``one_of``
        groups are not satisfied, or a former name of an option is given beside it
        with another value (``conflict``); see the module docstring for ``details``.
    """
    return _validated(tool, _resolve(tool, name), options)[0]


def _validated(
    tool: Tool, command: Command, options: Mapping[str, object] | None
) -> tuple[dict[str, Any], list[Notice]]:
    """Return the normalized options and the notices of the former names they use."""
    given_options: Mapping[str, object] = {} if options is None else options
    if not isinstance(given_options, Mapping):
        raise InvalidParameterError(
            f"Options of command {command.name!r} must be a mapping name -> value, "
            f"got {type(given_options).__name__}",
            details={"option": "options", "reason": "wrong_type", "expected": "object"},
        )
    given_options, former = command.current_options(given_options)
    notices = [
        tool.notices.deprecated(old, new, tool.removed_in) for old, new in former
    ]
    known = [option.name for option in command.options]
    for key in given_options:
        if key not in known:
            close = difflib.get_close_matches(str(key), known, n=1, cutoff=0.6)
            hint = f"Allowed options: {', '.join(known)}." if known else None
            if close:
                hint = f"Did you mean {close[0]!r}? " + (hint or "")
            raise InvalidParameterError(
                f"Unknown option {str(key)!r} for command {command.name!r}",
                details={
                    "option": str(key),
                    "reason": "unknown_option",
                    "allowed": known,
                },
                hint=hint or "This command takes no options.",
            )
    normalized: dict[str, Any] = {}
    given: set[str] = set()
    for option in command.options:
        raw = given_options.get(option.name)
        if raw is None:
            continue
        normalized[option.name] = option.normalize(raw)
        given.add(option.name)
    for option in command.options:
        if option.required and option.name not in given:
            raise InvalidParameterError(
                f"Option {option.name!r} is required by command {command.name!r}",
                details={"option": option.name, "reason": "missing_option"},
                hint=(
                    f"Give '{option.name}' (CLI: {option.flag}); "
                    "'commands schema' lists all options."
                ),
            )
    _check_one_of(command, given)
    _check_at_most_one(command, given)
    result: dict[str, Any] = {}
    for option in command.options:
        if option.name in normalized:
            result[option.name] = normalized[option.name]
        elif option.default is not None:
            result[option.name] = option.normalize(option.default)
    return result, notices


# --- catalog documents ----------------------------------------------------------------


def command_schema(tool: Tool, command: str | Command) -> Document:
    """Describe one command as a ``<tool>-commands/1`` document (AGI-2.1).

    Parameters
    ----------
    tool : Tool
        The tool whose command it is.
    command : str or Command
        Command name (``"tc kirpich"``) or ``operation_id``
        (``"hydrolog_tc_kirpich"``), or a :class:`Command` instance.

    Returns
    -------
    Document
        The catalog document holding that one command: options with types, units,
        bounds, enum meanings and ``path_role``, result schema, computation version,
        effects, rules, examples, errors, the Polish texts (``i18n.pl``) and the
        typical ranges the command checks (``typical_ranges``, with their sources).

    Raises
    ------
    InvalidParameterError
        If ``command`` does not exist.
    """
    return Document(
        catalog_document(tool, (_resolve(tool, command),), typical_ranges=True)
    )


def list_commands(
    tool: Tool, *, limit: int | None = None, cursor: str | None = None
) -> Document:
    """List a tool's commands as a ``<tool>-command-list/1`` document (AGI-2.1).

    Parameters
    ----------
    tool : Tool
        The tool whose catalog is listed.
    limit : int, optional
        Commands per page; ``None`` (default) lists all.
    cursor : str, optional
        ``page.next_cursor`` of the previous page.

    Returns
    -------
    Document
        ``commands`` with ``name``, ``operation_id``, ``summary``, ``families``,
        ``read_only``, ``computation_version``, ``check`` and ``rest`` of each
        command of :meth:`~szkarpawa.Tool.listed_commands` (a replaced command is
        left out); with ``limit`` also ``page``.

    Raises
    ------
    InvalidParameterError
        If ``limit`` is not positive or ``cursor`` is invalid.
    """
    commands = tool.listed_commands()
    if limit is None:
        return Document(command_list(tool, commands))
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise InvalidParameterError(
            f"Option 'limit': must be an integer >= 1, got {limit!r}",
            details={"option": "limit", "reason": "out_of_range", "minimum": 1},
        )
    selected, page = paginate(commands, limit, cursor)
    return Document({**command_list(tool, selected), "page": page})


# --- execution ------------------------------------------------------------------------


def _resolve_path(text: str, option: str) -> Path:
    """Absolute path: ``~`` expanded, CWD-relative, symlinks resolved."""
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        return path.resolve()
    except (OSError, RuntimeError) as exc:
        raise InvalidParameterError(
            f"Option {option!r}: cannot resolve the path {text!r}: {exc}",
            details={"option": option, "reason": "invalid_path", "value": text},
        ) from exc


def _apply_path_policy(
    command: Command,
    options: dict[str, Any],
    allowed_dirs: Sequence[str | os.PathLike[str]] | None,
) -> dict[str, Any]:
    """Resolve every ``path`` option and check it against ``allowed_dirs``."""
    roots: tuple[Path, ...] | None = None
    if allowed_dirs is not None:
        if isinstance(allowed_dirs, str | os.PathLike):
            allowed_dirs = [allowed_dirs]
        roots = tuple(
            _resolve_path(os.fspath(item), "allowed_dirs") for item in allowed_dirs
        )
    resolved = dict(options)
    for option in command.options:
        if option.type != "path" or option.name not in resolved:
            continue
        path = _resolve_path(resolved[option.name], option.name)
        if roots is not None and not any(path.is_relative_to(root) for root in roots):
            hint = (
                "Use a path inside an allowed directory."
                if roots
                else "No directory is allowed for file access "
                "(MCP: start the server with --allow-dir DIR)."
            )
            raise ForbiddenPathError(
                f"Path {str(path)!r} of option {option.name!r} is outside the allowed "
                "directories",
                details={
                    "option": option.name,
                    "path": str(path),
                    "allowed_dirs": [str(root) for root in roots],
                },
                hint=hint,
            )
        resolved[option.name] = str(path)
    return resolved


def _load_function(path: str) -> Callable[..., Any]:
    """Import the function at the dotted path ``"package.module.function"``."""
    module_name, _, attribute = path.rpartition(".")
    try:
        function = getattr(importlib.import_module(module_name), attribute)
    except (ImportError, AttributeError) as exc:
        raise SzkarpawaError(
            f"Operation {path!r} cannot be imported: {exc}",
            details={"function": path},
        ) from exc
    if not callable(function):
        raise SzkarpawaError(
            f"Operation {path!r} is not callable", details={"function": path}
        )
    return cast(Callable[..., Any], function)


def load_function(command: Command) -> Callable[..., Any]:
    """Import the operation of a command (its ``function``).

    Parameters
    ----------
    command : Command
        The declaration.

    Returns
    -------
    callable
        The operation.

    Raises
    ------
    SzkarpawaError
        An ``internal_error`` if it cannot be imported or is not callable.
    """
    return _load_function(command.function)


def check_command(
    tool: Tool,
    name: str | Command,
    options: Mapping[str, object] | None = None,
    *,
    allowed_dirs: Sequence[str | os.PathLike[str]] | None = None,
) -> CommandResult:
    """Plan a command without effects: :func:`run_command` with ``check`` (AGI-2.1).

    Parameters
    ----------
    tool : Tool
        The tool whose command it is.
    name : str or Command
        Command name or ``operation_id`` (or a :class:`Command` instance).
    options : Mapping[str, object], optional
        Option values by option name; ``check`` is added.
    allowed_dirs : sequence of str or os.PathLike, optional
        As in :func:`run_command`.

    Returns
    -------
    CommandResult
        Envelope with ``check`` true whose ``result`` is the ``<tool>-plan/1``
        document: each target file with its action (``write``, ``replace`` or
        ``conflict``). A plan that lists a conflict is a successful result.

    Raises
    ------
    InvalidParameterError
        If the command does not exist or is read-only (it has no ``check`` mode,
        ``details.reason`` ``no_check``), or the options are invalid.
    """
    command = _resolve(tool, name)
    if command.check is None:
        raise InvalidParameterError(
            f"Command {command.name!r} has no check mode: it is read-only",
            details={"option": "check", "reason": "no_check", "command": command.name},
            hint="Run it directly; only commands that write files have a plan.",
        )
    return run_command(
        tool, name, {**(options or {}), "check": True}, allowed_dirs=allowed_dirs
    )


def run_command(
    tool: Tool,
    name: str | Command,
    options: Mapping[str, object] | None = None,
    *,
    allowed_dirs: Sequence[str | os.PathLike[str]] | None = None,
) -> CommandResult:
    """Validate and run a catalog command of a tool.

    The steps are: validate and normalize the options (:func:`validate_command`);
    resolve every ``path`` option to an absolute path (``~`` expanded, relative paths
    against the working directory, symlinks resolved) and, when ``allowed_dirs`` is
    given, require it to lie inside one of the directories; import the operation
    lazily from ``Command.function`` and call it with the normalized options as
    keyword arguments, with the tool as :func:`~szkarpawa.current_tool`, collecting
    the providers' lines its inputs carry (:func:`szkarpawa._attribution.collecting`
    with the tool's ``attribution``) and the versions of the formulas that give its
    result (:func:`szkarpawa._formula_versions.recording`, Nogat CMP-2.8); wrap its
    return value in a :class:`~szkarpawa.CommandResult` with the command's
    ``computation_version`` (CMP-2.9; see :mod:`szkarpawa.catalog.envelope` for the
    return protocol: notices, written files with SHA-256, the lines ``attribution`` and
    ``terms_notice``, the ``formula_versions`` and the ``provenance``). A former name of
    the command or of an option gives the notice ``deprecated``, first among the
    notices, then come those of the readers of its inputs (:func:`~szkarpawa.notify`),
    and the result document carries the command's ``deprecated_result_fields``; a
    command that another program's command replaces gives the notice ``deprecated``
    naming it before them (:func:`replaced_notice`).

    Parameters
    ----------
    tool : Tool
        The tool whose command it is.
    name : str or Command
        Command name or ``operation_id`` (or a :class:`Command` instance, e.g. a
        private declaration in a test).
    options : Mapping[str, object], optional
        Option values by option name (JSON-native).
    allowed_dirs : sequence of str or os.PathLike, optional
        Directories that all path options must stay inside. ``None`` (default) applies
        no restriction; an empty sequence forbids every path (pure-input commands
        still run).

    Returns
    -------
    CommandResult
        Envelope with the normalized ``inputs`` (paths absolute), the operation
        ``result``, written ``files`` and ``notices``.

    Raises
    ------
    InvalidParameterError
        If the command does not exist or the options are invalid (see
        :func:`validate_command`).
    ForbiddenPathError
        If a path option lies outside ``allowed_dirs``.
    SzkarpawaError
        Any error of the operation itself is propagated unchanged; an operation
        that cannot be imported is an ``internal_error``.
    """
    from szkarpawa.tool import running

    if isinstance(name, Command):
        command, renamed = name, None
    else:
        command, renamed = resolve_command(tool, name)
    normalized, deprecations = _validated(tool, command, options)
    if renamed is not None:
        deprecations.insert(0, renamed)
    replaced = replaced_notice(tool, command)
    if replaced is not None:
        deprecations.insert(0, replaced)
    resolved = _apply_path_policy(command, normalized, allowed_dirs)
    function = _load_function(command.function)
    if isinstance(allowed_dirs, str | os.PathLike):
        allowed_dirs = [allowed_dirs]
    token = _ALLOWED_DIRS.set(
        None
        if allowed_dirs is None
        else tuple(os.fspath(item) for item in allowed_dirs)
    )
    try:
        with (
            running(tool),
            collecting(tool.attribution) as cited,
            recording() as formulas,
            noting() as noted,
            describing() as described,
        ):
            output = function(**resolved)
    finally:
        _ALLOWED_DIRS.reset(token)
    result = CommandResult.from_output(
        command.name,
        resolved,
        output,
        command.result_schema,
        tool=tool.name,
        version=tool.version,
        computation_version=command.computation_version,
        attribution=cited.value,
        formula_versions=formulas,
    )
    if provenance := _provenance(tool, command, resolved, result, described):
        result = dataclasses.replace(result, provenance=provenance)
    said = [*deprecations, *dict.fromkeys(map(notice_of, noted))]
    if not said and not command.deprecated_result_fields:
        return result
    return dataclasses.replace(
        result,
        notices=(*said, *result.notices),
        deprecated_fields=command.deprecated_result_fields,
    )


def _provenance(
    tool: Tool,
    command: Command,
    options: Mapping[str, Any],
    result: CommandResult,
    described: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Return ``provenance`` of the envelope, and write that of a CSV beside it."""
    if result.check:
        return {}
    given = {
        option.name: options[option.name]
        for option in command.options
        if option.path_role == "input" and options.get(option.name) is not None
    }
    inputs = input_entries(given, described)
    block = {
        "producer": {"tool": tool.name, "version": tool.version},
        "computation": {
            "command": command.name,
            "computation_version": command.computation_version,
            "formula_versions": dict(sorted(result.formula_versions.items())),
        },
        "inputs": inputs,
    }
    written = write_provenance((record.path for record in result.files), block)
    provenance: dict[str, Any] = {"inputs": inputs} if inputs else {}
    if written:
        provenance["files"] = [str(path) for path in written]
    return provenance


def call_allowed_dirs() -> tuple[str, ...] | None:
    """Return the ``allowed_dirs`` of the call whose operation is running.

    :func:`run_command` sets them for the time of the operation; an operation that
    runs other commands (``commands batch``) passes them on, so the path policy of
    MCP's ``--allow-dir`` covers those calls too.

    Returns
    -------
    tuple of str or None
        The directories (as given to :func:`run_command`), or ``None`` outside an
        operation and for a call without a restriction.
    """
    return _ALLOWED_DIRS.get()
