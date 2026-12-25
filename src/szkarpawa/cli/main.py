"""Entry point of a tool's command line: :func:`main`.

A tool's console script runs the command line of its declaration
(:class:`~szkarpawa.Tool`)::

    def main() -> None:
        raise SystemExit(szkarpawa.cli.main(TOOL))

The command line is generated from the tool's catalog (:meth:`Tool.commands`)::

    <tool> <group> <command> --option VALUE ... [--json] [--schema] [--lang pl|en]
                                                [-v | -q]
    <tool> mcp [--allow-dir DIR]... [--allow-writes] [--tools FAMILIES]
    <tool> server [--host HOST] [--port PORT]
    <tool> [--version]

``main`` returns the exit status instead of exiting: ``0`` on success, the exit code of
the error (:data:`szkarpawa.exceptions.ERROR_CODES`) on failure -- ``2`` for an unknown
command, an invalid command line or option value, ``3`` for a missing file, ``4`` for
an output file that already exists (``conflict``), ``6`` for a missing optional extra,
``7`` for malformed input data, ``9`` for an unwritable output, ``12`` for a forbidden
path, ``13`` for an impossible calculation and ``1`` for a bug -- ``130`` after Ctrl-C
and ``143`` after ``SIGTERM``. A batch (``commands batch``) with failed calls ends with
the exit code of its outcome (ERR §1): ``10`` (``partial``) or ``11`` (``failed``), its
envelope printed as for success. A reader that closes the pipe early (``... | head``)
ends the command quietly with ``0``.

Output
------
Without ``--json`` the result is a short summary in the language of ``--lang``
(:mod:`szkarpawa.cli.render`); with ``--json`` it is the ``<tool>-result/1`` envelope,
the only thing on stdout (AGI-3.2). ``--schema`` prints the ``<tool>-commands/1``
description of the command instead of running it. The notices of a result are in the
envelope with ``--json`` and on stderr without it; the progress of a call of many units
goes to stderr in both modes, a line ``[i/n] <unit>`` as each begins (AGI-3.18).
``--quiet`` leaves both out.

On an error stdout stays empty and the **last line of stderr** is the compact
``<tool>-error/1`` document, in English, with and without ``--json`` (AGI-3.3).
Without ``--json`` a readable explanation in the language of ``--lang`` comes before
it, and in both modes first a line for each former name the call used (the notice
``deprecated``, AGI-3.20) and for a ``nogat.toml`` that cannot be read
(``settings_file_ignored``), which the envelope carries on success. Ctrl-C prints only
a short text (an outcome, not an error).

Logs
----
``-v/--verbose`` and ``-q/--quiet`` set the level of the loggers of the tool's package
(:attr:`Tool.package`) and of ``szkarpawa`` to ``debug`` and ``error``; otherwise
``<TOOL>_LOG_LEVEL`` (or ``NOGAT_LOG_LEVEL``, ``nogat.toml``) decides, ``warning`` by
default; an unknown level is a ``validation_error``. The handler writes to
stderr and lives only while :func:`main` runs (DEV-12.2).
"""

from __future__ import annotations

import contextlib
import difflib
import json
import logging
import os
import shutil
import signal
import sys
import types
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, NoReturn, TextIO

from szkarpawa._errors import OUTCOMES
from szkarpawa._progress import reporting as progress_to
from szkarpawa._settings import resolve_setting, settings_file_problem
from szkarpawa.catalog.dispatch import replaced_notice, run_command
from szkarpawa.catalog.document import catalog_document
from szkarpawa.catalog.spec import Command, Lang
from szkarpawa.cli.args import (
    MCP_WORD,
    SERVER_WORD,
    Invocation,
    peek,
    resolve_lang,
    split_arguments,
)
from szkarpawa.cli.parser import (
    CatalogParser,
    UsageError,
    build_command_parser,
    build_group_parser,
    build_mcp_parser,
    build_root_parser,
    build_server_parser,
    by_group,
    general_flags,
    option_name,
    parse_command_line,
    tcp_port,
    with_flag,
)
from szkarpawa.cli.render import render_error, render_notices, render_result
from szkarpawa.cli.texts import env_lang, text
from szkarpawa.exceptions import (
    InvalidParameterError,
    SzkarpawaError,
    error_document,
)

if TYPE_CHECKING:
    from szkarpawa.catalog.envelope import Notice
    from szkarpawa.tool import Tool

__all__ = ["EXIT_INTERRUPTED", "main"]

EXIT_INTERRUPTED: Final = 130
"""Exit status after Ctrl-C (128 + SIGINT)."""

_DEFAULT_WIDTH: Final = 100
_FRAMEWORK_LOGGER: Final = "szkarpawa"
"""The framework's logger, configured with the tool's (the library never does it)."""
_LEVELS: Final = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}

LOG = logging.getLogger(__name__)


class _Terminated(BaseException):
    """Raised by the ``SIGTERM`` handler; reported as the error ``terminated``."""


@dataclass
class _Reporting:
    """How a failure is reported, in which language, for what; the log setup."""

    json: bool
    lang: Lang
    command: str | None = None
    told: list[Notice] = field(default_factory=list)
    log_handler: logging.Handler | None = None
    log_levels: dict[str, int] = field(default_factory=dict)


def _raise_terminated(signum: int, frame: types.FrameType | None) -> NoReturn:
    raise _Terminated


@contextlib.contextmanager
def _sigterm_as_error() -> Iterator[None]:
    """Make ``SIGTERM`` raise :class:`_Terminated`; restore the old handler after."""
    try:
        previous = signal.signal(signal.SIGTERM, _raise_terminated)
    except ValueError:  # not the main thread: the signal cannot be handled here
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL if previous is None else previous)


def _loggers(tool: Tool) -> list[str]:
    """Return the loggers the command line configures: the tool's and the framework's.

    A logger inside the other one is left out: its records reach the handler through
    its parent.
    """
    names = list(dict.fromkeys((tool.package, _FRAMEWORK_LOGGER)))
    return [
        name
        for name in names
        if not any(name.startswith(f"{other}.") for other in names if other != name)
    ]


def _start_logging(
    reporting: _Reporting, tool: Tool, verbose: bool, quiet: bool
) -> None:
    """Send the log of the tool and the framework to stderr at the level of the flags.

    ``-v`` is ``debug`` and ``-q`` is ``error``; without them ``<TOOL>_LOG_LEVEL`` and
    the other settings decide (default ``warning``, DEV-12.2).
    """
    if verbose and quiet:
        raise UsageError(
            "The options --verbose and --quiet exclude each other",
            prog=tool.name,
            details={"reason": "exclusive_options", "options": ["verbose", "quiet"]},
            hint="Give only one of -v and -q.",
        )
    explicit = "debug" if verbose else "error" if quiet else None
    level = resolve_setting("log_level", tool=tool.name, explicit=explicit).value
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    reporting.log_handler = handler
    for name in _loggers(tool):
        logger = logging.getLogger(name)
        reporting.log_levels[name] = logger.level
        logger.addHandler(handler)
        logger.setLevel(_LEVELS[level])


def _stop_logging(reporting: _Reporting) -> None:
    """Remove the handler of :func:`_start_logging` and restore the loggers' levels."""
    handler = reporting.log_handler
    if handler is None:
        return
    for name, level in reporting.log_levels.items():
        logger = logging.getLogger(name)
        logger.removeHandler(handler)
        logger.setLevel(level)
    reporting.log_handler = None
    reporting.log_levels.clear()


# --- output ---------------------------------------------------------------------------


def _encodable(value: str, stream: TextIO) -> bool:
    encoding = getattr(stream, "encoding", None)
    if not encoding:
        return True
    try:
        value.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def _json_text(document: object, stream: TextIO, indent: int | None = None) -> str:
    r"""JSON text of ``document``; escaped (``\uXXXX``) only if ``stream`` needs it.

    Compact, one line without a space after ``,`` and ``:`` (AGI-3.3), unless indented.
    """
    separators = (",", ":") if indent is None else None

    def dumps(ensure_ascii: bool) -> str:
        return json.dumps(
            document,
            ensure_ascii=ensure_ascii,
            allow_nan=False,
            indent=indent,
            separators=separators,
        )

    rendered = dumps(False)
    return rendered if _encodable(rendered, stream) else dumps(True)


def _write(stream: TextIO, value: str) -> None:
    stream.write(value)
    stream.flush()


def _harden_stdout() -> None:
    """Print a character that stdout cannot encode as ``?`` instead of failing."""
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(errors="replace")


def _print_help(parser: CatalogParser) -> int:
    _harden_stdout()
    _write(sys.stdout, parser.format_help())
    return 0


def _print_version(tool: Tool) -> int:
    _write(sys.stdout, f"{tool.name} {tool.version}\n")
    return 0


def _print_schema(document: Mapping[str, Any]) -> int:
    _write(sys.stdout, _json_text(document, sys.stdout, indent=2) + "\n")
    return 0


def _terminal_width() -> int:
    return shutil.get_terminal_size((_DEFAULT_WIDTH, 24)).columns


# --- lookup ---------------------------------------------------------------------------


def _unknown_command(
    name: str, suggestions: Sequence[str], what: str, hint: str
) -> InvalidParameterError:
    """Return the error of a group or a command that does not exist (AGI-3.3)."""
    if suggestions:
        hint = f"Did you mean: {', '.join(suggestions)}? " + hint
    return InvalidParameterError(
        f"Unknown {what} {name!r}",
        details={
            "reason": "unknown_command",
            "command": name,
            "suggestions": list(suggestions),
        },
        hint=hint,
    )


def _unknown_group(
    tool: Tool, word: str, commands: Sequence[Command]
) -> InvalidParameterError:
    """Error for a first word that is no group; suggests groups and operation ids."""
    by_operation = {command.operation_id: command.name for command in commands}
    suggestions: list[str] = []
    if word in by_operation:
        suggestions.append(by_operation[word])
    else:
        groups = [*by_group(commands), MCP_WORD, SERVER_WORD]
        suggestions += difflib.get_close_matches(word, groups, n=3, cutoff=0.6)
        close = difflib.get_close_matches(word, list(by_operation), n=3, cutoff=0.6)
        suggestions += [by_operation[item] for item in close]
        suggestions = list(dict.fromkeys(suggestions))[:3]
    return _unknown_command(
        word,
        suggestions,
        "command group",
        f"Run '{tool.name} --help' to see the command groups.",
    )


def _find_command(
    tool: Tool, group: str, word: str, members: Sequence[Command]
) -> tuple[Command, str | None]:
    """Return the command of the group named ``word``, and its former name if used.

    ``members`` are every command of the group, a replaced one too; the suggestions
    for an unknown word name only the listed ones.
    """
    name = f"{group} {word}"
    for command in members:
        if command.subcommand == word:
            return command, None
        if name in command.deprecated_names:
            return command, name
    close = difflib.get_close_matches(
        name,
        [command.name for command in members if command.replaced_by is None],
        n=3,
        cutoff=0.6,
    )
    raise _unknown_command(
        name,
        close,
        "command",
        f"Run '{tool.name} {group} --help' to see the commands of the group.",
    )


def _settings_notices(tool: Tool) -> list[Notice]:
    """Return the notice of a ``nogat.toml`` that cannot be read, if it is one."""
    problem = settings_file_problem()
    if problem is None:
        return []
    return [tool.notice("settings_file_ignored", problem=problem)]


def _deprecations(
    tool: Tool, command: Command, former: str | None, words: Sequence[str]
) -> list[Notice]:
    """Return the notice of each former name a command line uses, as it is typed."""
    replaced = replaced_notice(tool, command)
    found = [] if replaced is None else [replaced]
    if former is not None:
        found.append(tool.notices.deprecated(former, command.name, tool.removed_in))
    flags = {
        old.flag: option.flag for option in command.options for old in option.former
    }
    typed = dict.fromkeys(word.partition("=")[0] for word in words)
    found.extend(
        tool.notices.deprecated(flag, flags[flag], tool.removed_in)
        for flag in typed
        if flag in flags
    )
    return found


# --- execution ------------------------------------------------------------------------


def _print_progress(done: int, total: int | None, unit: str | None) -> None:
    """Print a line of a unit that begins on stderr: ``[i/n] <unit>`` (AGI-3.18)."""
    if unit is not None:
        of = "?" if total is None else total
        _write(sys.stderr, f"[{done + 1}/{of}] {unit}\n")


def _run_command(
    tool: Tool,
    command: Command,
    invocation: Invocation,
    reporting: _Reporting,
    former: str | None = None,
) -> int:
    flags = invocation.flags
    lang = reporting.lang
    if flags.help:
        return _print_help(build_command_parser(command, lang, tool.removed_in))
    settings = _settings_notices(tool)
    reporting.told = [
        *settings,
        *_deprecations(tool, command, former, invocation.rest),
    ]
    line = parse_command_line(command, invocation.rest, lang, tool.removed_in)
    if line.version:
        return _print_version(tool)
    reporting.json = flags.json or line.json
    if flags.schema or line.schema:
        # Only the document of one command carries its typical ranges (ADR-0017).
        document = catalog_document(tool, (command,), typical_ranges=True)
        return _print_schema(document)
    _start_logging(
        reporting, tool, flags.verbose or line.verbose, flags.quiet or line.quiet
    )
    quiet = flags.quiet or line.quiet
    options = dict(line.options)
    LOG.debug("Running %s; options: %s", command.name, ", ".join(options) or "none")
    # a former name runs as the command, with the notice deprecated (ADR-0077)
    try:
        with progress_to(None if quiet else _print_progress):
            data = run_command(tool, former or command, options).to_dict()
    except SzkarpawaError as exc:
        with_flag(exc, line.flags)
        raise
    LOG.debug("Finished %s", command.name)
    # a run that reads a setting says it itself
    known = {notice["code"] for notice in data["notices"]}
    data["notices"][:0] = [n.to_dict() for n in settings if n.code not in known]
    _harden_stdout()
    if reporting.json:
        _write(sys.stdout, _json_text(data, sys.stdout) + "\n")
    else:
        summary = render_result(tool, data, command, lang, _terminal_width())
        _write(sys.stdout, summary + "\n")
        notices = render_notices(tool, data, lang)
        if notices and not quiet:
            _write(sys.stderr, notices + "\n")
    return OUTCOMES[data["status"]]


def _lifecycle(
    tool: Tool, parser: CatalogParser, invocation: Invocation, reporting: _Reporting
) -> dict[str, Any] | None:
    """Read the words after ``mcp`` or ``server`` and start the log (AGI-3.10).

    The general flags are those of every command; ``--lang`` is the language of what
    the program prints, never of what the server answers, which is English (AGI-9.2).

    Returns
    -------
    dict or None
        The values of the server's options; ``None`` after the help or the version.
    """
    flags = invocation.flags
    if flags.help:
        _print_help(parser)
        return None
    namespace, extras = parser.parse_known_args(invocation.rest)
    values = vars(namespace)
    line = general_flags(values)
    if line["version"]:
        _print_version(tool)
        return None
    if extras:
        unknown = extras[0]
        raise UsageError(
            f"Unrecognized arguments: {' '.join(extras)}",
            prog=parser.prog,
            details={
                "reason": "unknown_option",
                "option": option_name(unknown),
                "flag": unknown.partition("=")[0],
            }
            if unknown.startswith("-")
            else {"reason": "unexpected_argument", "value": unknown},
        )
    _start_logging(
        reporting, tool, flags.verbose or line["verbose"], flags.quiet or line["quiet"]
    )
    return values


def _run_mcp(tool: Tool, invocation: Invocation, reporting: _Reporting) -> int:
    """Run ``<tool> mcp`` until the client closes the connection."""
    parser = build_mcp_parser(tool, reporting.lang)
    values = _lifecycle(tool, parser, invocation, reporting)
    if values is None:
        return 0
    # Imported here: the server is optional and stdout belongs to its protocol.
    from szkarpawa.mcp.server import run_values

    return run_values(tool, values)


def _run_server(tool: Tool, invocation: Invocation, reporting: _Reporting) -> int:
    """Run ``<tool> server`` until Ctrl+C or ``SIGTERM``; 0 after the stop."""
    parser = build_server_parser(tool, reporting.lang)
    values = _lifecycle(tool, parser, invocation, reporting)
    if values is None:
        return 0
    from szkarpawa._settings import (
        credential_source,
        server_credentials,
        server_port,
    )
    from szkarpawa.server import loopback, serve, url_of

    host = str(values["host"])
    given = values["port"]
    port = server_port(tool) if given is None else tcp_port(given, parser.prog)
    warnings = [(notice.code, notice.message) for notice in _settings_notices(tool)]
    front = server_credentials(tool.name)[0]
    if not loopback(host) and credential_source(tool.name, front).source is None:
        exposed = tool.notice("exposed_without_auth", host=host, url=url_of(host, port))
        warnings.append((exposed.code, exposed.message))
    serve(tool, host=host, port=port, warnings=warnings)
    return 0


def _execute(
    tool: Tool,
    arguments: Sequence[str],
    reporting: _Reporting,
    lang_text: Sequence[str],
) -> int:
    invocation = split_arguments(arguments, prog=tool.name)
    flags = invocation.flags
    lang = resolve_lang(lang_text, tool.name)
    reporting.lang = lang
    if flags.version:
        return _print_version(tool)
    commands = tool.commands()
    listed = tool.listed_commands()
    words = invocation.words
    if not words:
        if flags.schema:
            return _print_schema(catalog_document(tool, listed))
        return _print_help(build_root_parser(tool, lang))
    group = words[0]
    if group == SERVER_WORD:
        return _run_server(tool, invocation, reporting)
    if group == MCP_WORD:
        return _run_mcp(tool, invocation, reporting)
    # a replaced command runs by its name, but no listing names it (Nogat ECO-108)
    groups = by_group(commands)
    if group not in groups:
        raise _unknown_group(tool, group, listed)
    if len(words) == 1:
        if flags.schema:
            # Like the whole catalog, a group leaves out typical ranges (ADR-0017)
            # and the commands another program replaces.
            return _print_schema(
                catalog_document(tool, by_group(listed).get(group, ()))
            )
        return _print_help(build_group_parser(tool, group, lang))
    command, former = _find_command(tool, group, words[1], groups[group])
    reporting.command = command.name
    return _run_command(tool, command, invocation, reporting, former)


# --- failures -------------------------------------------------------------------------


def _fail(tool: Tool, exc: BaseException, reporting: _Reporting) -> int:
    """Report an error on stderr and return its exit status (AGI-3.3).

    Without ``--json`` a readable explanation in the language of ``--lang`` comes
    first; in both modes the last line is the compact ``<tool>-error/1`` document, in
    English.
    """
    command = reporting.command
    if isinstance(exc, UsageError) and exc.command:
        command = exc.command
    LOG.debug("The command failed", exc_info=exc)
    document = error_document(exc, command, "en", tool=tool.name)
    if reporting.told:
        used = {"notices": [notice.to_dict() for notice in reporting.told]}
        shown: Lang = "en" if reporting.json else reporting.lang
        _write(sys.stderr, render_notices(tool, used, shown) + "\n")
    if not reporting.json:
        localized = error_document(exc, command, reporting.lang, tool=tool.name)
        _write(sys.stderr, render_error(localized, reporting.lang, tool) + "\n")
    _write(sys.stderr, _json_text(document, sys.stderr) + "\n")
    return int(document["exit_code"])


def _silence_stdout() -> None:
    """Point stdout at ``/dev/null`` so that the flush at exit cannot fail again."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (OSError, ValueError):
        pass


def main(tool: Tool, argv: Sequence[str] | None = None) -> int:
    """Run the command line of a tool.

    While it runs, ``SIGTERM`` is turned into the ``terminated`` error and the loggers
    of the tool and of the framework write to stderr; both are put back when it
    returns.

    Parameters
    ----------
    tool : Tool
        The tool whose command line it is: its name is the program, its catalog the
        commands.
    argv : sequence of str, optional
        Command-line words without the program name; defaults to ``sys.argv[1:]``.

    Returns
    -------
    int
        Exit status: ``0`` on success (also after ``--help``, ``--version`` and a closed
        output pipe), the exit code of the outcome of a batch (``10``, ``11``), the
        ``exit_code`` of the error otherwise (see the module docstring), ``130`` after
        Ctrl-C.

    Examples
    --------
    The console script of a tool::

        def main() -> None:
            raise SystemExit(szkarpawa.cli.main(TOOL))
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    json_requested, lang_text = peek(arguments)
    try:
        lang = resolve_lang(lang_text, tool.name)
    except InvalidParameterError:
        lang = env_lang(tool.name)
    reporting = _Reporting(json=json_requested, lang=lang)
    with _sigterm_as_error():
        try:
            return _execute(tool, arguments, reporting, lang_text)
        except SystemExit as exit_request:
            code = exit_request.code
            return code if isinstance(code, int) else 0
        except KeyboardInterrupt:
            _write(sys.stderr, text("interrupted", reporting.lang) + "\n")
            return EXIT_INTERRUPTED
        except _Terminated:
            return _fail(
                tool,
                SzkarpawaError(
                    "The command was terminated by the signal SIGTERM",
                    code="terminated",
                ),
                reporting,
            )
        except BrokenPipeError:
            _silence_stdout()
            return 0
        except Exception as exc:
            return _fail(tool, exc, reporting)
        finally:
            _stop_logging(reporting)
