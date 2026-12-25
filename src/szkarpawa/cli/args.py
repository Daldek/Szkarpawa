"""The outer layer of the command line: general flags, command words and the rest.

``<tool> [--json] [--schema] [--lang pl|en] [-v | -q] [-V] [-h] <group> <command>``

The general flags may stand before the group, between the words or (read again by the
command parser) after the command. :func:`split_arguments` peels them off the front and
returns the up to two command words and the remaining words; the command parser
(:mod:`szkarpawa.cli.parser`) reads those. The entry point looks the group and the
command up, not argparse, so that the error of an unknown one suggests similar names.

The language is the one thing that must be known *before* parsing (the help is printed
while the command line is being parsed), so it is taken from the last ``--lang``
anywhere in the command line (:func:`peek`) and validated by :func:`resolve_lang`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from szkarpawa.catalog.spec import LANGUAGES, Lang
from szkarpawa.cli.parser import (
    UsageError,
    missing_value,
    option_name,
    repeated_option,
)
from szkarpawa.cli.texts import env_lang
from szkarpawa.exceptions import InvalidParameterError

__all__ = [
    "MCP_WORD",
    "SERVER_WORD",
    "Flags",
    "Invocation",
    "peek",
    "resolve_lang",
    "split_arguments",
]

MCP_WORD = "mcp"
"""First word of ``<tool> mcp``, a subcommand that is not a catalog command."""
SERVER_WORD = "server"
"""First word of ``<tool> server``, not a catalog command (AGI-6.1 reserves it)."""

_SWITCHES = {
    "--json": "json",
    "--schema": "schema",
    "-V": "version",
    "--version": "version",
    "-v": "verbose",
    "--verbose": "verbose",
    "-q": "quiet",
    "--quiet": "quiet",
    "-h": "help",
    "--help": "help",
}


@dataclass
class Flags:
    """Switches found before the command word(s).

    Attributes
    ----------
    json, schema, version, help, verbose, quiet : bool
        The corresponding flag was given.
    """

    json: bool = False
    schema: bool = False
    version: bool = False
    help: bool = False
    verbose: bool = False
    quiet: bool = False


@dataclass
class Invocation:
    """The command line split into general flags, command words and the rest.

    Attributes
    ----------
    flags : Flags
        Switches found before the last command word.
    words : list of str
        The command words: ``[]``, ``["calc"]``, ``["calc", "add"]`` or ``["mcp"]``.
    rest : list of str
        Everything after the last command word, for the command parser.
    """

    flags: Flags = field(default_factory=Flags)
    words: list[str] = field(default_factory=list)
    rest: list[str] = field(default_factory=list)


def split_arguments(arguments: Sequence[str], prog: str | None = None) -> Invocation:
    """Split a command line into general flags, command words and the rest.

    Parameters
    ----------
    arguments : sequence of str
        The command line without the program name.
    prog : str, optional
        The program (the tool's name), named by the hint of a usage error.

    Returns
    -------
    Invocation
        The switches found before the command words, the words (``mcp`` or ``server``
        alone, or group and command) and the remaining words. The value of a leading
        ``--lang`` is skipped, not recorded (see :func:`peek`).

    Raises
    ------
    UsageError
        If ``--lang`` has no value or an unknown option stands before the command
        (options follow the command).
    """
    invocation = Invocation()
    flags = invocation.flags
    index = 0
    while index < len(arguments):
        word = arguments[index]
        if word in _SWITCHES:
            setattr(flags, _SWITCHES[word], True)
        elif word == "--lang":
            if index + 1 >= len(arguments):
                raise missing_value("--lang", prog=prog)
            index += 1
        elif word.startswith("--lang="):
            pass
        elif word.startswith("-") and len(word) > 1:
            program = f"{prog} " if prog else ""
            hint = (
                f"Options follow the command: {program}<group> <command> "
                "--option VALUE."
            )
            if prog:
                hint += f" See '{prog} --help'."
            raise UsageError(
                f"Unknown option {word!r} before the command name",
                prog=prog,
                details={
                    "reason": "unknown_option",
                    "option": option_name(word),
                    "flag": word.partition("=")[0],
                },
                hint=hint,
            )
        else:
            invocation.words.append(word)
            if len(invocation.words) == 2 or word in (MCP_WORD, SERVER_WORD):
                index += 1
                break
        index += 1
    invocation.rest = list(arguments[index:])
    return invocation


def peek(arguments: Sequence[str]) -> tuple[bool, list[str]]:
    """Find ``--json`` and each ``--lang`` anywhere in a command line.

    The help is printed while the command line is parsed and a failure may occur before
    it is parsed, so both the language and the format of an error must be known first.

    Parameters
    ----------
    arguments : sequence of str
        The command line without the program name.

    Returns
    -------
    tuple
        ``(json_requested, languages)``: the text of each ``--lang``, in order.
    """
    json_requested = False
    languages: list[str] = []
    for index, word in enumerate(arguments):
        if word == "--json":
            json_requested = True
        elif word == "--lang" and index + 1 < len(arguments):
            languages.append(arguments[index + 1])
        elif word.startswith("--lang="):
            languages.append(word.partition("=")[2])
    return json_requested, languages


def resolve_lang(given: Sequence[str], tool: str | None = None) -> Lang:
    """Return the language of help and messages.

    Parameters
    ----------
    given : sequence of str
        The texts of ``--lang`` (:func:`peek`); without one the settings decide
        (:func:`env_lang`: ``<TOOL>_LANG``, ``NOGAT_LANG``, ``nogat.toml``), then
        Polish.
    tool : str, optional
        Name of the tool whose settings are read when none is given; without it only
        the shared ones are.

    Returns
    -------
    {"pl", "en"}
        The language.

    Raises
    ------
    InvalidParameterError
        If one is neither ``pl`` nor ``en`` (``reason="not_allowed"``), or
        ``--lang`` is given twice (``repeated_option``).
    """
    if not given:
        return env_lang(tool)
    if len(given) > 1:
        raise repeated_option("lang", "--lang")
    if given[0] == "pl":
        return "pl"
    if given[0] == "en":
        return "en"
    allowed = ", ".join(LANGUAGES)
    raise InvalidParameterError(
        f"Option 'lang': {given[0]!r} is not one of: {allowed}",
        details={
            "option": "lang",
            "flag": "--lang",
            "reason": "not_allowed",
            "allowed": list(LANGUAGES),
            "value": given[0],
        },
        hint=f"Allowed values: {allowed}.",
    )
