"""The argparse parsers of a tool's command line, generated from its catalog.

Every catalog command gets one parser (:func:`build_command_parser`): each
:class:`~szkarpawa.Option` becomes a ``--kebab-case`` flag whose text is converted to
a JSON-native value by :func:`~szkarpawa.cli.values.parse_option_value`. Required
options, ``one_of`` groups, bounds and choices are *not* enforced by argparse but by the
catalog (:meth:`~szkarpawa.Tool.validate_command`), so that the CLI, the MCP server and
Python callers fail the same way. The parsers of the root (``<tool> --help``), of a
group (``<tool> <group> --help``), of ``<tool> mcp`` and of ``<tool> server``
complete the set.

A command's parser needs nothing but the command: the program is the name of its tool,
which the command carries (:attr:`~szkarpawa.Command.tool`), and its examples are
written as canonical lines (:mod:`szkarpawa.catalog.lines`). The version is the
tool's, so a ``--version`` after the command is reported
(:attr:`CommandLine.version`) for the entry point to print.

Conventions of the command line
-------------------------------
* Options are flags only (``--length-km 8.2`` or ``--length-km=8.2``); there are no
  positional arguments and abbreviations are not accepted (a growing catalog must not
  change what a script means).
* A ``boolean`` option is the pair ``--flag`` (true) and ``--no-flag`` (false); it
  takes no value. ``--check``, ``--force`` and ``--yes`` are given or not: the help
  has no ``--no-`` form of them, which is still read.
* A list is given with commas, by its flag again, or both, and the values add up; an
  option of one value is given once (AGI-3.12), a switch as often as one likes.
* A former name of an option is a flag that the help names below its options, with the
  name to use (AGI-3.20).
* A negative number is accepted after a flag (``--offset -5``, ``--values -1,2``).
* The global flags ``--json``, ``--schema``, ``--lang``, ``-v/--verbose``,
  ``-q/--quiet`` and ``-V/--version`` are accepted before the group and after the
  command; a command option may not use their names.
"""

from __future__ import annotations

import argparse
import difflib
import re
import shlex
import shutil
import textwrap
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NoReturn

from szkarpawa.catalog.lines import option_arguments
from szkarpawa.catalog.spec import SWITCHES, Command, Lang, Option
from szkarpawa.cli.texts import lang_variable, text
from szkarpawa.cli.values import LIST_TYPES, parse_option_values
from szkarpawa.exceptions import InvalidParameterError, SzkarpawaError

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "GLOBAL_FLAGS",
    "CatalogParser",
    "CommandLine",
    "UsageError",
    "build_command_parser",
    "build_group_parser",
    "build_mcp_parser",
    "build_root_parser",
    "build_server_parser",
    "by_group",
    "general_flags",
    "join_negative_values",
    "missing_value",
    "option_name",
    "parse_command_line",
    "repeated_option",
    "tcp_port",
    "with_flag",
]

GLOBAL_FLAGS: Final = (
    "--help",
    "--json",
    "--schema",
    "--lang",
    "--verbose",
    "--quiet",
    "--version",
)
"""Flags of every command line; a command option may not use them."""

DEST_JSON: Final = "global:json"
DEST_SCHEMA: Final = "global:schema"
DEST_LANG: Final = "global:lang"
DEST_VERBOSE: Final = "global:verbose"
DEST_QUIET: Final = "global:quiet"
DEST_VERSION: Final = "global:version"
"""Namespace attributes of the flags that are not options of a command."""

_MCP_USAGE: Final = "mcp [--allow-dir DIR]... [--allow-writes] [--tools FAMILIES]"
_SERVER_USAGE: Final = "server [--host HOST] [--port PORT]"
_NEGATIVE_VALUE: Final = re.compile(r"-[0-9.]")
_METAVARS: Final = {
    "number": "NUMBER",
    "integer": "INT",
    "string": "TEXT",
    "path": "PATH",
    "number_list": "N1,N2,...",
    "number_or_list": "N[,N2,...]",
    "string_list": "S1,S2,...",
    "years": "YEARS",
    "object": "JSON",
    "object_list": "JSON",
}
_NUMERIC: Final = ("number", "integer", "number_list", "number_or_list")
_HELP_EXAMPLES: Final = 3
"""Commands with an example at the end of the help of the program and of a group."""
_VALUE_INDENT: Final = 4
_USAGE_HANG: Final = 4


class UsageError(InvalidParameterError):
    """A command line that argparse or the CLI cannot interpret (``validation_error``).

    Parameters
    ----------
    message : str
        What is wrong (English).
    prog : str, optional
        Program name of the parser that reported it (``"<tool> <group> <command>"``);
        ``None`` when the line was read without a program (a line of
        :func:`~szkarpawa.catalog.lines.parse_command`).
    command : str, optional
        Catalog name of the command being parsed, if known.
    details : Mapping[str, object], optional
        Machine-readable context added to ``reason="usage"``.
    hint : str, optional
        Remediation; defaults to a pointer to ``<prog> --help``.

    Attributes
    ----------
    prog : str or None
        Program name of the parser that reported the error.
    command : str or None
        Catalog name of the command being parsed.
    """

    def __init__(
        self,
        message: str,
        *,
        prog: str | None = None,
        command: str | None = None,
        details: Mapping[str, object] | None = None,
        hint: str | None = None,
    ) -> None:
        default = (
            f"Run '{prog} --help' to see the usage."
            if prog
            else "Run the command with --help to see the usage."
        )
        super().__init__(
            message,
            details={"reason": "usage", **(details or {})},
            hint=hint or default,
        )
        self.prog = prog
        self.command = command


def option_name(flag: str) -> str:
    """Return the option a flag names: ``no_such`` of ``--no-such=5``."""
    return flag.partition("=")[0].lstrip("-").replace("-", "_")


def missing_value(
    flag: str, *, prog: str | None = None, command: str | None = None
) -> UsageError:
    """Return the error of a flag without the value it takes (``missing_value``)."""
    return UsageError(
        f"The option {flag} needs a value",
        prog=prog,
        command=command,
        details={
            "option": option_name(flag),
            "flag": flag,
            "reason": "missing_value",
        },
    )


def repeated_option(
    name: str, flag: str, *, prog: str | None = None, command: str | None = None
) -> UsageError:
    """Return the error of an option of one value given twice (``repeated_option``)."""
    return UsageError(
        f"The option {flag} takes one value and is given more than once",
        prog=prog,
        command=command,
        details={"option": name, "flag": flag, "reason": "repeated_option"},
        hint=f"Give {flag} once.",
    )


def with_flag(error: SzkarpawaError, flags: Mapping[str, str]) -> None:
    """Name the flag as typed beside ``details.option`` of an error (AGI-3.3).

    Parameters
    ----------
    error : SzkarpawaError
        The error; its details get ``flag`` where a flag gave the option.
    flags : Mapping[str, str]
        The flags of a command line by option (:attr:`CommandLine.flags`).
    """
    flag = flags.get(str(error.details.get("option")))
    if flag is not None:
        error.details.setdefault("flag", flag)


def not_a_call(flag: str) -> UsageError:
    """Return the error of a line that asks for a description where a call is read."""
    return UsageError(
        f"The line asks for {flag}, which describes a command instead of calling it",
        details={"option": flag},
        hint="Leave out --help, --version and --schema.",
    )


class CatalogParser(argparse.ArgumentParser):
    """``ArgumentParser`` that reports usage errors as :class:`UsageError`.

    The standard parser prints to stderr and exits with status 2; this one raises, so
    that the entry point reports the error as ``--json`` or as readable text, with the
    exit code of ``validation_error``.

    Parameters
    ----------
    *args, **kwargs
        Passed to :class:`argparse.ArgumentParser`.
    command : Command, optional
        The catalog command this parser reads (``None`` for the root, a group,
        ``mcp`` and ``server``).
    headline : str, optional
        One sentence printed before the usage line (AGI-3.7): what the command does.

    Attributes
    ----------
    reads_call : bool
        The words come from a caller of the library, not from a terminal: ``--help``
        is a usage error; nothing is printed and the process goes on.
    """

    reads_call: bool = False

    def __init__(
        self,
        *args: Any,
        command: Command | None = None,
        headline: str | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs["exit_on_error"] = False  # parse_known_args words those errors
        super().__init__(*args, **kwargs)
        self.command = command
        self.headline = headline

    def print_help(self, file: Any = None) -> None:
        """Print the help; refuse it where a call is read."""
        if self.reads_call:
            raise not_a_call("--help")
        super().print_help(file)

    def format_help(self) -> str:
        """Return the help text; it starts with the headline, if there is one."""
        body = super().format_help()
        return f"{self.headline}\n\n{body}" if self.headline else body

    def parse_known_args(  # type: ignore[override]
        self,
        args: Sequence[str] | None = None,
        namespace: argparse.Namespace | None = None,
    ) -> tuple[argparse.Namespace, list[str]]:
        """Parse the words; a flag with a wrong number of values is a usage error."""
        command = self.command.name if self.command else None
        try:
            return super().parse_known_args(args, namespace)
        except argparse.ArgumentError as exc:
            flag = str(exc.argument_name).rpartition("/")[2]
            if "explicit argument" not in exc.message:
                raise missing_value(flag, prog=self.prog, command=command) from None
            flag = str(exc.argument_name).partition("/")[0]
            raise UsageError(
                f"The option {flag} takes no value",
                prog=self.prog,
                command=command,
                details={
                    "option": option_name(flag),
                    "flag": flag,
                    "reason": "wrong_type",
                    "expected": "no value",
                },
            ) from None

    def error(self, message: str) -> NoReturn:
        """Raise :class:`UsageError` instead of printing and exiting."""
        raise UsageError(
            message,
            prog=self.prog,
            command=self.command.name if self.command else None,
        )


# --- help formatting ------------------------------------------------------------------


class _Formatter(argparse.HelpFormatter):
    """Help formatter: wraps paragraphs, keeps indented lines verbatim."""

    usage_prefix = "usage: "

    def __init__(self, prog: str) -> None:
        super().__init__(prog, max_help_position=30)

    def add_usage(
        self,
        usage: str | None,
        actions: Iterable[argparse.Action],
        groups: Iterable[Any],
        prefix: str | None = None,
    ) -> None:
        super().add_usage(usage, actions, groups, self.usage_prefix)

    def _format_action_invocation(self, action: argparse.Action) -> str:
        if isinstance(action, _BooleanAction):
            return ", ".join(action.listed)
        return super()._format_action_invocation(action)

    def _split_lines(self, text: str, width: int) -> list[str]:
        return textwrap.wrap(
            " ".join(text.split()),
            width,
            break_long_words=False,
            break_on_hyphens=False,
        )

    def _fill_text(self, text: str, width: int, indent: str) -> str:
        lines: list[str] = []
        paragraph: list[str] = []

        def flush() -> None:
            if paragraph:
                joined = " ".join(" ".join(paragraph).split())
                lines.append(
                    textwrap.fill(
                        joined,
                        width,
                        initial_indent=indent,
                        subsequent_indent=indent,
                        break_long_words=False,
                        break_on_hyphens=False,
                    )
                )
                paragraph.clear()

        for line in text.splitlines():
            if not line.strip():
                flush()
                lines.append("")
            elif line[0].isspace():
                flush()
                lines.append(indent + line)
            else:
                paragraph.append(line)
        flush()
        return "\n".join(lines)


def _formatter_for(lang: Lang) -> type[argparse.HelpFormatter]:
    """Formatter class whose ``usage:`` prefix is in ``lang``."""
    return type(
        "Formatter", (_Formatter,), {"usage_prefix": text("usage_prefix", lang)}
    )


def _escape(value: str) -> str:
    """Escape ``%``: argparse applies ``%``-formatting to help and usage strings."""
    return value.replace("%", "%%")


def _wrap_usage(words: Sequence[str], lang: Lang) -> str:
    """Wrap a usage line with a hanging indent (hyphenated flags stay whole)."""
    lead = text("usage_prefix", lang)
    wrapped = textwrap.fill(
        lead + " ".join(words),
        max(shutil.get_terminal_size().columns - 2, 40),
        subsequent_indent=" " * (len(lead) + _USAGE_HANG),
        break_long_words=False,
        break_on_hyphens=False,
    )
    return wrapped[len(lead) :]


def _example_line(command: Command, example: Mapping[str, object]) -> str:
    """Return the canonical line of an example of ``command`` for its help.

    The catalog's examples run in the tool's repository; a reader has files of their
    own, so an input file is written by its name alone.
    """
    shown = {
        option.name: Path(str(example[option.name])).name
        for option in command.options
        if option.path_role == "input" and example.get(option.name) is not None
    }
    words = option_arguments(command, {**example, **shown})
    return shlex.join([command.tool, *command.name.split(), *words])


# --- general flags --------------------------------------------------------------------


def _collect(
    namespace: argparse.Namespace, dest: str, flag: str | None, value: str | bool
) -> None:
    """Add a value to those of an option, each with the flag that gave it."""
    setattr(namespace, dest, [*getattr(namespace, dest, ()), (flag, value)])


class _ValueAction(argparse.Action):
    """An option that takes a text; each time it is given is kept.

    ``old_names`` maps a former flag to the one that replaces it, for the readers of
    the parser (:mod:`szkarpawa.nogat_interface`).
    """

    def __init__(
        self,
        option_strings: Sequence[str],
        dest: str,
        old_names: Mapping[str, str] | None = None,
        **kwargs: Any,
    ) -> None:
        self.old_names = dict(old_names or {})
        super().__init__(option_strings, dest, **kwargs)

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        _collect(namespace, self.dest, option_string, values)


class _BooleanAction(argparse.BooleanOptionalAction):
    """The pair ``--flag`` / ``--no-flag`` that stores ``True`` / ``False``.

    The negative spelling is the one this action adds, not any flag that starts with
    ``--no-``: ``--no-browser`` is the flag of ``no_browser`` and stores ``True``.
    ``listed`` are the spellings the help shows, ``old_names`` as in
    :class:`_ValueAction`.
    """

    def __init__(
        self,
        option_strings: Sequence[str],
        dest: str,
        old_names: Mapping[str, str] | None = None,
        **kwargs: Any,
    ) -> None:
        (flag,) = option_strings
        negative = "--no-" + flag[2:]
        self.negative = negative
        self.listed = (flag,) if option_name(flag) in SWITCHES else (flag, negative)
        self.old_names = dict(old_names or {})
        argparse.Action.__init__(self, (flag, negative), dest, nargs=0, **kwargs)

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        _collect(namespace, self.dest, option_string, option_string != self.negative)


def _add_general_arguments(
    group: argparse._ArgumentGroup, tool: str, lang: Lang, *, schema: bool = True
) -> None:
    """Add ``-h``, ``-V``, ``--json``, ``--schema``, ``--lang``, ``-v`` and ``-q``.

    ``mcp`` and ``server`` are in no catalog, so they have no ``--schema``.

    ``-V`` is a switch: the entry point prints the version of the tool ``tool``.
    """
    group.add_argument("-h", "--help", action="help", help=text("help_help", lang))
    group.add_argument(
        "-V",
        "--version",
        dest=DEST_VERSION,
        action="store_true",
        default=argparse.SUPPRESS,
        help=text("help_version", lang),
    )
    group.add_argument(
        "--json",
        dest=DEST_JSON,
        action="store_true",
        default=argparse.SUPPRESS,
        help=text("help_json", lang, tool=tool),
    )
    if schema:
        group.add_argument(
            "--schema",
            dest=DEST_SCHEMA,
            action="store_true",
            default=argparse.SUPPRESS,
            help=text("help_schema", lang, tool=tool),
        )
    group.add_argument(
        "--lang",
        dest=DEST_LANG,
        metavar="{pl,en}",
        default=argparse.SUPPRESS,
        help=_escape(text("help_lang", lang, env=lang_variable(tool))),
    )
    group.add_argument(
        "-v",
        "--verbose",
        dest=DEST_VERBOSE,
        action="store_true",
        default=argparse.SUPPRESS,
        help=text("help_verbose", lang),
    )
    group.add_argument(
        "-q",
        "--quiet",
        dest=DEST_QUIET,
        action="store_true",
        default=argparse.SUPPRESS,
        help=text("help_quiet", lang),
    )


def general_flags(given: Mapping[str, Any]) -> dict[str, bool]:
    """Return which general switches a parsed line gives, by name."""
    return {
        "json": bool(given.get(DEST_JSON, False)),
        "schema": bool(given.get(DEST_SCHEMA, False)),
        "verbose": bool(given.get(DEST_VERBOSE, False)),
        "quiet": bool(given.get(DEST_QUIET, False)),
        "version": bool(given.get(DEST_VERSION, False)),
    }


# --- command parser -------------------------------------------------------------------


def _option_dest(option: Option) -> str:
    """Namespace attribute of an option; the prefix avoids clashes with argparse."""
    return f"option:{option.name}"


def _metavar(option: Option) -> str:
    if option.type == "choice":
        return "{" + ",".join(option.choices) + "}"
    if not option.split:
        return "TEXT"
    return _METAVARS[option.type]


def _spell(option: Option) -> str:
    """``--flag METAVAR`` (just ``--flag`` for a boolean)."""
    if option.type == "boolean":
        return option.flag
    return f"{option.flag} {_metavar(option)}"


def _default_text(option: Option, lang: Lang) -> str:
    value = option.default
    if isinstance(value, bool):
        return text("yes" if value else "no", lang)
    if isinstance(value, list | tuple):
        return ",".join(str(item) for item in value)
    return str(value)


def _option_help(command: Command, option: Option, lang: Lang) -> str:
    """Return the description with its unit and its default, as shown in ``--help``."""
    description = str(option.json_schema(lang, tool=command.tool)["description"])
    if option.default is not None:
        note = text("default_note", lang, value=_default_text(option, lang))
        description = f"{description} ({note})"
    return _escape(description)


def _command_usage(command: Command, lang: Lang) -> str:
    """Usage line: required options spelled out, the rest as ``[options]``."""
    by_name = {option.name: option for option in command.options}
    words = [command.tool, *command.name.split()]
    words.extend(_spell(option) for option in command.options if option.required)
    if command.one_of:
        alternatives = (
            " ".join(_spell(by_name[name]) for name in group)
            for group in command.one_of
        )
        words.append("(" + " | ".join(alternatives) + ")")
    words.append("[" + text("options", lang) + "]")
    return _escape(_wrap_usage(words, lang))


def _values_block(command: Command, lang: Lang) -> str:
    """Return the values of the choice options with their meanings (AGI-3.7)."""
    width = max(shutil.get_terminal_size().columns - 2, 40)
    lines = [text("values_title", lang)]
    for option in command.options:
        if option.type != "choice":
            continue
        meanings = option.meanings_pl if lang == "pl" else option.meanings
        lines.append(f"  {option.flag}:")
        pad = max(len(value) for value in option.choices)
        for value in option.choices:
            lead = " " * _VALUE_INDENT + value.ljust(pad) + "  "
            lines.extend(
                textwrap.wrap(
                    meanings[value],
                    width,
                    initial_indent=lead,
                    subsequent_indent=" " * len(lead),
                    break_long_words=False,
                    break_on_hyphens=False,
                )
            )
    return "\n".join(lines)


def _former_block(
    names: Sequence[tuple[str, str]], lang: Lang, removed_in: str | None
) -> str:
    """Return the former names with the names to use (AGI-3.20), empty without one."""
    if not names:
        return ""
    key = "former_name" if removed_in is None else "former_name_removed"
    lines = [text("former_title", lang)]
    lines.extend(
        "  " + text(key, lang, old=old, new=new, version=removed_in)
        for old, new in names
    )
    return "\n".join(lines)


def _former_commands(commands: Iterable[Command]) -> list[tuple[str, str]]:
    """Return the former names of commands and those another program replaces."""
    names: list[tuple[str, str]] = []
    for command in commands:
        if command.replaced_by is not None:
            names.append((command.name, command.replaced_by))
        names.extend((old, command.name) for old in command.deprecated_names)
    return names


def _command_epilog(command: Command, lang: Lang, removed_in: str | None) -> str:
    """Return the notes after the options; the examples come last (AGI-3.7)."""
    blocks: list[str] = []
    if command.one_of:
        by_name = {option.name: option for option in command.options}
        lines = [text("one_of_title", lang)]
        lines.extend(
            "  " + " ".join(_spell(by_name[name]) for name in group)
            for group in command.one_of
        )
        blocks.append("\n".join(lines))
    if any(option.type == "choice" for option in command.options):
        blocks.append(_values_block(command, lang))
    if any(option.type in _NUMERIC for option in command.options):
        blocks.append(text("negative_values", lang))
    former = _former_commands((command,)) + [
        (old.flag, option.flag) for option in command.options for old in option.former
    ]
    if former:
        blocks.append(_former_block(former, lang, removed_in))
    if command.examples:
        lines = [text("examples", lang)]
        lines.extend("  " + _example_line(command, item) for item in command.examples)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def build_command_parser(
    command: Command, lang: Lang = "pl", removed_in: str | None = None
) -> CatalogParser:
    """Build the parser of one catalog command.

    Parameters
    ----------
    command : Command
        The command; each option becomes a flag (``--length-km``), a ``boolean``
        option the pair ``--flag``/``--no-flag``. A former name of an option
        (``Option.former``) is a flag too, which the help names after the options. The
        program is the name of the command's tool (``<tool> <group> <command>``).
    lang : {"pl", "en"}, optional
        Language of the help.
    removed_in : str or None, optional
        The version that removes the former names (``Tool.removed_in``), for the help.

    Returns
    -------
    CatalogParser
        A parser whose namespace holds the *text* of the options that were given; use
        :func:`parse_command_line` to read it.

    Raises
    ------
    ValueError
        If an option name collides with a global flag (``json``, ``schema``,
        ``help``, ``version``, ``lang``, ``verbose``, ``quiet``) or with another
        option of the command.
    """
    parser = CatalogParser(
        prog=f"{command.tool} {command.name}",
        usage=_command_usage(command, lang),
        description=command.describe(lang),
        epilog=_command_epilog(command, lang, removed_in),
        formatter_class=_formatter_for(lang),
        add_help=False,
        allow_abbrev=False,
        command=command,
        headline=command.summarize(lang),
    )
    required = parser.add_argument_group(text("required_options", lang))
    optional = parser.add_argument_group(text("options", lang))
    taken: set[str] = set(GLOBAL_FLAGS)
    for option in command.options:
        spellings = {option.flag}
        if option.short_flag is not None:
            spellings.add(option.short_flag)
        if option.type == "boolean":
            spellings.add("--no-" + option.flag[2:])
        clash = sorted(spellings & taken)
        if clash:
            raise ValueError(
                f"Option {option.name!r} of command {command.name!r} collides with "
                f"the flag {clash[0]} (global flags: {', '.join(GLOBAL_FLAGS)})"
            )
        taken |= spellings
        target = required if option.required else optional
        if option.type == "boolean":
            target.add_argument(
                option.flag,
                dest=_option_dest(option),
                action=_BooleanAction,
                default=argparse.SUPPRESS,
                help=_option_help(command, option, lang),
            )
        else:
            target.add_argument(
                *([option.short_flag] if option.short_flag else []),
                option.flag,
                dest=_option_dest(option),
                action=_ValueAction,
                metavar=_metavar(option),
                default=argparse.SUPPRESS,
                help=_option_help(command, option, lang),
            )
        for old in option.former:
            if old.flag in taken:
                raise ValueError(
                    f"The former name {old.name!r} of option {option.name!r} of "
                    f"command {command.name!r} collides with the flag {old.flag}"
                )
            taken.add(old.flag)
            target.add_argument(
                old.flag,
                dest=_option_dest(old),
                old_names={old.flag: option.flag},
                **(
                    {"action": _BooleanAction}
                    if old.type == "boolean"
                    else {"action": _ValueAction, "metavar": _metavar(old)}
                ),
                default=argparse.SUPPRESS,
                help=argparse.SUPPRESS,
            )
    general = parser.add_argument_group(text("general_options", lang))
    _add_general_arguments(general, command.tool, lang)
    return parser


@dataclass(frozen=True)
class CommandLine:
    """What the words after ``<tool> <group> <command>`` say.

    Attributes
    ----------
    options : dict
        JSON-native values of the command options that were given (not validated).
    json : bool
        ``--json`` was given.
    schema : bool
        ``--schema`` was given.
    verbose, quiet : bool
        ``-v/--verbose`` and ``-q/--quiet`` were given.
    version : bool
        ``-V/--version`` was given: the caller prints the tool's version, and
        ``options`` is empty (nothing else was read).
    flags : dict
        The flag as typed of each option that was given, by the option's name and by
        the former name it was given under (:func:`with_flag`).

    Notes
    -----
    ``--lang`` is accepted here but not reported: the language is needed before the
    command line is parsed (see :func:`szkarpawa.cli.args.peek`).
    """

    options: dict[str, Any]
    json: bool
    schema: bool
    verbose: bool = False
    quiet: bool = False
    version: bool = False
    flags: dict[str, str] = field(default_factory=dict)


def join_negative_values(arguments: Sequence[str], command: Command) -> list[str]:
    """Glue ``--flag -5`` into ``--flag=-5``.

    This applies to the flags of ``command`` that take values.

    argparse reads a word that starts with ``-`` as an option unless it is a plain
    negative number, so ``--values -1,2`` and ``--x -1e-3`` would fail. The word after a
    value-taking flag that starts with ``-`` and a digit or a dot is such a value.

    Parameters
    ----------
    arguments : sequence of str
        Words after the command name.
    command : Command
        The command whose flags take values.

    Returns
    -------
    list of str
        The words with each such pair joined by ``=``.
    """
    value_flags = {"--lang"} | {
        flag
        for option in command.options
        if option.type != "boolean"
        for flag in (option.flag, *option.deprecated_flags)
    }
    joined: list[str] = []
    index = 0
    while index < len(arguments):
        word = arguments[index]
        following = arguments[index + 1] if index + 1 < len(arguments) else ""
        if word in value_flags and _NEGATIVE_VALUE.match(following):
            joined.append(f"{word}={following}")
            index += 2
        else:
            joined.append(word)
            index += 1
    return joined


def _unrecognized(
    parser: CatalogParser, command: Command, extras: Sequence[str]
) -> UsageError:
    """Build the error for words the parser did not recognize, with a spelling hint."""
    word = extras[0]
    if not word.startswith("-"):
        return UsageError(
            f"Unexpected argument {word!r} for command {command.name!r}",
            prog=parser.prog,
            command=command.name,
            details={"reason": "unexpected_argument", "value": word},
            hint=f"Options start with '--'; see '{parser.prog} --help'.",
        )
    flag = word.split("=", 1)[0]
    known = sorted({option.flag for option in command.options} | set(GLOBAL_FLAGS))
    kebab = flag.replace("_", "-")
    close = [kebab] if kebab in known else difflib.get_close_matches(kebab, known, n=1)
    hint = f"See '{parser.prog} --help'."
    if close:
        hint = f"Did you mean {close[0]}? " + hint
    return UsageError(
        f"Unknown option {flag!r} for command {command.name!r}",
        prog=parser.prog,
        command=command.name,
        details={
            "reason": "unknown_option",
            "option": option_name(flag),
            "flag": flag,
            "allowed": [option.flag for option in command.options],
        },
        hint=hint,
    )


def parse_command_line(
    command: Command,
    arguments: Sequence[str],
    lang: Lang = "pl",
    removed_in: str | None = None,
    *,
    reads_call: bool = False,
) -> CommandLine:
    """Parse the words after ``<tool> <group> <command>``.

    Parameters
    ----------
    command : Command
        The command.
    arguments : sequence of str
        Command-line words, e.g. ``["--length-km", "8.2", "--json"]``.
    lang : {"pl", "en"}, optional
        Language of the help that ``--help`` prints.
    removed_in : str or None, optional
        The version that removes the former names, for that help.
    reads_call : bool, optional
        The words are a call that a caller of the library gave: ``--help``,
        ``--version`` and ``--schema`` are a usage error, also joined to another
        short flag (``-qh``).

    Returns
    -------
    CommandLine
        Option values converted to JSON-native types, and the general flags; a
        former name of an option keeps its name (the catalog takes it as the
        option's, with the notice ``deprecated``). After ``--version`` only the
        flags: the caller prints the version, whatever else the words say.

    Raises
    ------
    UsageError
        For an unknown option, a flag without its value, an option of one value given
        twice (``repeated_option``) or an unexpected word.
    InvalidParameterError
        If the text of an option does not have the syntax of its type
        (``reason="wrong_type"``).
    SystemExit
        After ``--help``, which prints the help to stdout (status 0); never with
        ``reads_call``.
    """
    parser = build_command_parser(command, lang, removed_in)
    parser.reads_call = reads_call
    namespace, extras = parser.parse_known_args(
        join_negative_values(arguments, command)
    )
    given = vars(namespace)
    flags = general_flags(given)
    if flags["version"]:
        if reads_call:
            raise not_a_call("--version")
        return CommandLine(options={}, flags={}, **flags)
    if extras:
        raise _unrecognized(parser, command, extras)
    options: dict[str, Any] = {}
    typed: dict[str, str] = {}
    for option in command.options:
        for declared in (option, *option.former):
            found = given.get(_option_dest(declared))
            if found is None:
                continue
            flag = found[0][0]
            typed[declared.name] = flag
            typed.setdefault(option.name, flag)
            values = [value for _, value in found]
            switch = declared.type == "boolean" and len(set(values)) == 1
            if len(found) > 1 and declared.type not in LIST_TYPES and not switch:
                raise repeated_option(
                    declared.name, flag, prog=parser.prog, command=command.name
                )
            try:
                value = parse_option_values(declared, values[:1] if switch else values)
            except InvalidParameterError as exc:
                with_flag(exc, typed)
                raise
            options[declared.name] = value
    return CommandLine(options=options, flags=typed, **flags)


# --- root, group, mcp and server parsers ----------------------------------------------


def _help_parser(
    prog: str,
    usage: str,
    description: str,
    epilog: str,
    lang: Lang,
    *,
    headline: str | None = None,
) -> CatalogParser:
    """Return a parser that only prints help (``usage`` is escaped, texts are not).

    Without ``headline`` the first sentence of ``description`` becomes it (AGI-3.7);
    the rest, if any, stays the description.
    """
    if headline is None:
        first, _, rest = description.strip().partition(". ")
        headline = first.rstrip(".") + "." if first else None
        description = rest
    return CatalogParser(
        prog=prog,
        usage=_escape(usage),
        description=description or None,
        epilog=epilog or None,
        formatter_class=_formatter_for(lang),
        add_help=False,
        allow_abbrev=False,
        headline=headline,
    )


def _lines_block(lines: Iterable[str], lang: Lang) -> str:
    """Return the block of examples that ends a help (AGI-3.7)."""
    return "\n".join((text("examples", lang), *(f"  {line}" for line in lines)))


def _examples_block(commands: Sequence[Command], lang: Lang) -> str:
    """Examples of a few commands: a call each, one that needs no file where it can."""
    lines = []
    for command in commands[:_HELP_EXAMPLES]:
        reads = {o.name for o in command.options if o.path_role == "input"}
        example = min(command.examples, key=lambda item: len(reads & item.keys()))
        lines.append(_example_line(command, example))
    return _lines_block(lines, lang) if lines else ""


def by_group(commands: Sequence[Command]) -> dict[str, list[Command]]:
    """Group commands by their group, keeping the catalog order.

    Parameters
    ----------
    commands : sequence of Command
        The commands, in catalog order.

    Returns
    -------
    dict
        The commands of each group by its name, the groups in the order of their
        first command.
    """
    groups: dict[str, list[Command]] = defaultdict(list)
    for command in commands:
        groups[command.group].append(command)
    return dict(groups)


def build_root_parser(tool: Tool, lang: Lang = "pl") -> CatalogParser:
    """Build the parser that prints ``<tool> --help`` (it parses nothing).

    Parameters
    ----------
    tool : Tool
        The tool: its title and summary head the help, its groups are listed in
        catalog order, followed by ``mcp`` and ``server``.
    lang : {"pl", "en"}, optional
        Language of the help.

    Returns
    -------
    CatalogParser
        Parser whose help lists the general flags and the command groups of the
        listed commands (a replaced command is left out, Nogat ECO-108).
    """
    commands = tool.listed_commands()
    name = tool.name
    lead = " " * len(text("usage_prefix", lang))
    usage = (
        f"{name} {text('root_usage_suffix', lang)}\n"
        f"{lead}{name} {_MCP_USAGE}\n"
        f"{lead}{name} {_SERVER_USAGE}"
    )
    first = [members[0] for members in by_group(commands).values()]
    epilog = _joined(text("root_footer", lang, tool=name), _examples_block(first, lang))
    summary = tool.summary_pl if lang == "pl" else tool.summary
    parser = _help_parser(
        name,
        usage,
        text("root_description", lang),
        epilog,
        lang,
        headline=f"{tool.title}: {summary}",
    )
    groups = parser.add_argument_group(text("groups_title", lang))
    for group, members in by_group(commands).items():
        names = ", ".join(member.subcommand for member in members)
        groups.add_argument(group, metavar=group, help=_escape(names))
    groups.add_argument("mcp", metavar="mcp", help=text("mcp_group_line", lang))
    groups.add_argument(
        "server", metavar="server", help=text("server_group_line", lang)
    )
    general = parser.add_argument_group(text("general_options", lang))
    _add_general_arguments(general, name, lang)
    return parser


def _joined(*blocks: str) -> str:
    """Return the blocks that are not empty, a blank line apart."""
    return "\n\n".join(block for block in blocks if block)


def build_group_parser(tool: Tool, group: str, lang: Lang = "pl") -> CatalogParser:
    """Build the parser that prints ``<tool> <group> --help`` (it parses nothing).

    Parameters
    ----------
    tool : Tool
        The tool whose catalog holds the group.
    group : str
        Group name (``"calc"``).
    lang : {"pl", "en"}, optional
        Language of the help.

    Returns
    -------
    CatalogParser
        Parser whose help lists the commands of the group with their summaries and,
        below, the former names that still work and the commands another program
        replaces, each with the name to use (AGI-3.20).
    """
    name = tool.name
    listed = [c for c in tool.listed_commands() if c.group == group]
    former = _former_commands(c for c in tool.commands() if c.group == group)
    parser = _help_parser(
        f"{name} {group}",
        f"{name} {group} {text('group_usage_suffix', lang)}",
        "",
        _joined(
            text("group_footer", lang, tool=name, group=group),
            _former_block(former, lang, tool.removed_in),
            _examples_block(listed, lang),
        ),
        lang,
        headline=text("group_description", lang, group=group, title=tool.title),
    )
    listing = parser.add_argument_group(text("group_title", lang, group=group))
    for command in listed:
        listing.add_argument(
            command.subcommand,
            metavar=command.subcommand,
            help=_escape(command.summarize(lang)),
        )
    general = parser.add_argument_group(text("general_options", lang))
    _add_general_arguments(general, name, lang)
    return parser


def build_mcp_parser(tool: Tool, lang: Lang = "pl") -> CatalogParser:
    """Build the parser of ``<tool> mcp``.

    Parameters
    ----------
    tool : Tool
        The tool whose MCP server it starts.
    lang : {"pl", "en"}, optional
        Language of the help.

    Returns
    -------
    CatalogParser
        Parser of the server options (:func:`szkarpawa.mcp.server.add_arguments`:
        ``--allow-dir DIR`` (repeatable), ``--allow-writes``, ``--tools FAMILIES``)
        and the general flags; ``--lang`` is the language of this help and of an error
        on stderr, never of the protocol, which is English.
    """
    from szkarpawa.mcp.server import add_arguments

    parser = _help_parser(
        f"{tool.name} mcp",
        f"{tool.name} {_MCP_USAGE}",
        text("mcp_description", lang),
        _lines_block(
            (
                f"{tool.name} mcp",
                f"{tool.name} mcp --tools core",
                f"{tool.name} mcp --allow-dir . --allow-writes",
            ),
            lang,
        ),
        lang,
    )
    group = parser.add_argument_group(text("options", lang))
    add_arguments(
        group,
        {
            "allow_dir": text("mcp_allow_dir", lang),
            "allow_writes": text("mcp_allow_writes", lang),
            "tools": text("mcp_tools", lang),
        },
    )
    general = parser.add_argument_group(text("general_options", lang))
    _add_general_arguments(general, tool.name, lang, schema=False)
    return parser


def tcp_port(value: str, prog: str) -> int:
    """Return the port of ``--port``: a whole number from 0 to 65535.

    Raises
    ------
    UsageError
        ``wrong_type`` for another text, ``out_of_range`` for a larger number.
    """
    if value.isdigit() and int(value) <= 65535:
        return int(value)
    raise UsageError(
        f"The port {value!r} is no whole number from 0 to 65535",
        prog=prog,
        details={
            "option": "port",
            "flag": "--port",
            "reason": "out_of_range" if value.isdigit() else "wrong_type",
            "value": value,
        },
    )


def build_server_parser(tool: Tool, lang: Lang = "pl") -> CatalogParser:
    """Build the parser of ``<tool> server``.

    Parameters
    ----------
    tool : Tool
        The tool whose REST server it starts; its help names the file of the server's
        key.
    lang : {"pl", "en"}, optional
        Language of the help.

    Returns
    -------
    CatalogParser
        Parser of ``--host`` (``szkarpawa.server.DEFAULT_HOST``), ``--port`` (the
        setting ``port``, ``None`` where the tool has none) and the general flags;
        ``--lang`` is the language of this help and of an error on stderr, never of the
        server's documents, whose titles follow ``Accept-Language``.
    """
    from szkarpawa._settings import resolve_setting, server_credentials
    from szkarpawa.server import DEFAULT_HOST

    port = resolve_setting("port", tool=tool).value
    variable = f"{server_credentials(tool.name)[1]}_FILE"
    parser = _help_parser(
        f"{tool.name} server",
        f"{tool.name} {_SERVER_USAGE}",
        text("server_description", lang, tool=tool.name, variable=variable),
        _lines_block(
            (
                f"{tool.name} server --port {port or 8080}",
                f"{tool.name} server --port 0",
            ),
            lang,
        ),
        lang,
    )
    group = parser.add_argument_group(text("options", lang))
    group.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=text("server_host", lang, host=DEFAULT_HOST),
    )
    group.add_argument(
        "--port",
        default=port or None,
        help=text("server_port" if port else "server_port_none", lang, port=port),
    )
    general = parser.add_argument_group(text("general_options", lang))
    _add_general_arguments(general, tool.name, lang, schema=False)
    return parser
