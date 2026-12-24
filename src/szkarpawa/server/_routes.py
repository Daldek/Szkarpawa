"""The routes of a tool's server, read from its command catalog (AGI-6.1).

Every command whose catalog entry has a ``rest`` is served at its path,
``/api/v1/<group>/<verb>``, with its method: a ``GET`` takes its options from the query
(each a scalar: a number, a whole number, ``true`` or ``false``, a text), a ``POST``
from a JSON object. An option with a ``path_role`` names a file on the computer that
runs the command: the server refuses it (``forbidden``, reason ``local_option``) and
takes the option's inline form, which the error names. A command whose ``rest`` is
``null`` (``served=False``: its inputs are files with no inline form, or it starts a
server itself) is not served: its path answers ``forbidden``, reason ``not_served``.
The commands of each tool are read once (:func:`served_commands`). Nothing here
imports Starlette.
"""

from __future__ import annotations

import math
import re
import weakref
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from szkarpawa.catalog.spec import API_BASE, Command, RestRoute
from szkarpawa.exceptions import (
    ForbiddenPathError,
    InvalidParameterError,
    SzkarpawaError,
)

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "API_BASE",
    "Served",
    "not_served",
    "not_served_error",
    "query_options",
    "refuse_paths",
    "served_commands",
]

_INTEGER: Final = re.compile(r"[+-]?[0-9]+")
_TRUE: Final = frozenset({"true", "1"})
_FALSE: Final = frozenset({"false", "0"})


@dataclass(frozen=True)
class Served:
    """A command the server serves, with what its route needs of the declaration.

    Attributes
    ----------
    command : Command
        The declaration.
    rest : RestRoute
        Its route: ``method``, ``path`` and ``key``.
    types : Mapping
        The type of each option, also under each of its former names.
    paths : frozenset of str
        The options with a ``path_role`` (refused), their former names too.
    """

    command: Command
    rest: RestRoute
    types: Mapping[str, str]
    paths: frozenset[str]


_SERVED: weakref.WeakKeyDictionary[Tool, tuple[Served, ...]] = (
    weakref.WeakKeyDictionary()
)
_NOT_SERVED: weakref.WeakKeyDictionary[Tool, tuple[Command, ...]] = (
    weakref.WeakKeyDictionary()
)


def served_commands(tool: Tool) -> tuple[Served, ...]:
    """Return the commands a tool's server serves, in the order of its catalog.

    Parameters
    ----------
    tool : Tool
        The tool; its catalog is read once.

    Returns
    -------
    tuple of Served
        Every command whose ``rest`` is not ``None``.
    """
    found = _SERVED.get(tool)
    if found is not None:
        return found
    served = []
    for command in tool.commands():
        rest = command.rest
        if rest is None:
            continue
        served.append(
            Served(
                command=command,
                rest=rest,
                types={
                    declared.name: declared.type
                    for option in command.options
                    for declared in (option, *option.former)
                },
                paths=frozenset(
                    name
                    for option in command.options
                    if option.path_role is not None
                    for name in option.names
                ),
            )
        )
    found = _SERVED[tool] = tuple(served)
    return found


def not_served(tool: Tool) -> tuple[Command, ...]:
    """Return the commands of a tool's catalog that its server does not serve.

    Parameters
    ----------
    tool : Tool
        The tool; its catalog is read once.

    Returns
    -------
    tuple of Command
        Every command whose ``rest`` is ``None``, in the order of the catalog.
    """
    found = _NOT_SERVED.get(tool)
    if found is None:
        found = _NOT_SERVED[tool] = tuple(
            command for command in tool.commands() if command.rest is None
        )
    return found


def not_served_error(tool: Tool, command: Command) -> SzkarpawaError:
    """Return the ``forbidden`` error of a command the server does not serve.

    Parameters
    ----------
    tool : Tool
        The tool whose command it is (its program in the hint).
    command : Command
        The command.

    Returns
    -------
    SzkarpawaError
        ``forbidden`` with the reason ``not_served`` and the command.
    """
    return SzkarpawaError(
        f"The server does not serve {command.name!r}: it runs only on the computer "
        "of its user (its inputs are files without an inline form, or it starts a "
        "server itself)",
        code="forbidden",
        details={"reason": "not_served", "command": command.name},
        hint=f"Run '{tool.name} {command.name}' or the Python API on your computer.",
    )


def _inline_groups(command: Command, option: str) -> list[list[str]]:
    """Return the alternatives of ``option`` in ``one_of`` without a path option."""
    paths = {item.name for item in command.options if item.path_role is not None}
    if not any(option in group for group in command.one_of):
        return []
    return [
        list(group)
        for group in command.one_of
        if option not in group and not paths.intersection(group)
    ]


def refuse_paths(served: Served, options: Mapping[str, object]) -> None:
    """Refuse every option with a ``path_role`` among ``options`` (AGI-6.1).

    Parameters
    ----------
    served : Served
        The served command.
    options : Mapping
        The options of the request.

    Raises
    ------
    ForbiddenPathError
        ``forbidden``, reason ``local_option``, with ``inline``: the alternatives
        that give the same data inline (input files), or the hint that the server
        answers inline (output files).
    """
    for option in served.command.options:
        given = next((n for n in option.names if options.get(n) is not None), None)
        if option.path_role is None or given is None:
            continue
        details: dict[str, object] = {
            "reason": "local_option",
            "option": given,
            "path_role": option.path_role,
        }
        if option.path_role == "output":
            hint = (
                "Leave the option out: the server writes no file and answers the "
                "result inline."
            )
        else:
            groups = _inline_groups(served.command, option.name)
            details["inline"] = groups
            hint = (
                "Give the data inline instead: "
                + " or ".join(" + ".join(group) for group in groups)
                + "."
                if groups
                else "Give the data inline instead (see the options of "
                f"'{served.command.name}')."
            )
        raise ForbiddenPathError(
            f"The option {given!r} names a file on the computer that runs the "
            "command; the server takes no path",
            details=details,
            hint=hint,
        )


def query_options(
    served: Served, items: Sequence[tuple[str, str]]
) -> dict[str, object]:
    """Return the options of a ``GET`` from its query, in their JSON form.

    A number of a ``number`` option, a whole number of an ``integer`` one, ``true``
    or ``false`` (also ``1`` and ``0``) of a ``boolean`` one, the text of the others.
    A text that is not of its type stays a text, and a name that is no option stays
    too: the check of the call refuses both with the catalog's messages.

    Parameters
    ----------
    served : Served
        The served command.
    items : sequence of (str, str)
        The names and values of the query, in order.

    Returns
    -------
    dict
        The options.

    Raises
    ------
    InvalidParameterError
        A name given more than once (reason ``repeated_option``).
    """
    counts = Counter(name for name, _ in items)
    options: dict[str, object] = {}
    for name, text in items:
        if counts[name] > 1:
            raise InvalidParameterError(
                f"The query gives {name!r} {counts[name]} times; give it once",
                details={
                    "option": name,
                    "reason": "repeated_option",
                    "count": counts[name],
                },
            )
        options[name] = _query_value(served.types.get(name), text)
    return options


def _query_value(kind: str | None, text: str) -> object:
    """Return a value of the query in the JSON form of its type (see above)."""
    match kind:
        case "integer":
            return int(text) if _INTEGER.fullmatch(text.strip()) else text
        case "number":
            try:
                number = float(text.strip().replace(",", "."))
            except ValueError:
                return text
            if not math.isfinite(number):
                return text
            return int(number) if _INTEGER.fullmatch(text.strip()) else number
        case "boolean":
            word = text.strip().lower()
            return True if word in _TRUE else False if word in _FALSE else text
        case _:
            return text
