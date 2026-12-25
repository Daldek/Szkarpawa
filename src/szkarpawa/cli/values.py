"""Conversion of command-line text into JSON-native option values.

The command line delivers text, whereas the catalog validates JSON-native values
(:mod:`szkarpawa.catalog.spec`). :func:`parse_option_value` bridges the two by
*syntax only*: ranges, choices and emptiness stay with
:meth:`~szkarpawa.Tool.validate_command`, so the CLI, the MCP server and Python
callers get the same validation errors for the same values.

====================  ==========================================================
option type           accepted text
====================  ==========================================================
``number``            decimal number with a dot: ``8.2``, ``-1e-3`` (``nan`` and
                      ``inf`` parse and are then refused by the catalog)
``integer``           whole number ``5`` (``1e3`` and ``5.0`` parse and are
                      accepted or refused by the catalog like in JSON)
``string``            the text as given
``choice``            the text as given
``path``              the text as given (the catalog resolves it)
``boolean``           no text: ``--flag`` is ``true``, ``--no-flag`` is ``false``
``number_list``       ``1.5,2,3`` (spaces around items allowed) or a JSON array
``number_or_list``    ``0.95`` (a number), ``0.95,0.68`` (a list) or a JSON array
``string_list``       ``a,b,c`` (spaces around items allowed) or a JSON array; one
                      whole text where the option is never split (``split=False``)
``years``             ``2024``, ``1991-2020``, ``1991-`` or a list of them
``object``            JSON text: ``'{"name": "A", "value": 2}'``
``object_list``       JSON array of objects
====================  ==========================================================

A list whose text starts with ``[`` is read as JSON; this is the way to give a
``string_list`` item that contains a comma. The values of a list given by its flag more
than once add up (:func:`parse_option_values`, AGI-3.12).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any, Final

from szkarpawa._inputs import parse_json
from szkarpawa.catalog.spec import Option
from szkarpawa.exceptions import InvalidParameterError

__all__ = ["LIST_TYPES", "parse_option_value", "parse_option_values"]

LIST_TYPES: Final = frozenset(
    {"number_list", "number_or_list", "string_list", "object_list", "years"}
)
"""The option types whose flag may be given again: the values add up."""

_NUMBER: Final = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_INTEGER: Final = re.compile(r"[+-]?\d+")
_NON_FINITE: Final = re.compile(r"[+-]?(?:nan|inf|infinity)", re.IGNORECASE)
_SHOWN_MAX_CHARS: Final = 200

_EXPECTED: Final = {
    "number": "number",
    "integer": "integer",
    "number_list": "array of numbers",
    "number_or_list": "number or array of numbers",
    "string_list": "array of strings",
    "object": "object",
    "object_list": "array of objects",
}
_ITEM_EXPECTED: Final = {
    "number_list": "number",
    "number_or_list": "number",
    "string_list": "string",
}
_HINTS: Final = {
    "number": "Give a decimal number with a dot, e.g. 8.2 or -1e-3.",
    "integer": "Give a whole number, e.g. 5.",
    "number_list": "Give comma-separated numbers, e.g. 1.5,2,3 (or a JSON array).",
    "number_or_list": "Give a number, e.g. 0.95, or comma-separated numbers, e.g. "
    "0.95,0.68 (or a JSON array).",
    "string_list": "Give comma-separated items, e.g. a,b,c (or a JSON array).",
    "object": 'Give a JSON object, e.g. \'{"name": "A"}\'.',
    "object_list": 'Give a JSON array of objects, e.g. \'[{"name": "A"}]\'.',
}
_WHOLE_TEXTS: Final = "Give one text per flag, or a JSON array of texts."
"""The hint of a list of texts that are never split (``Option.split`` false)."""


def _shown(text: str) -> str:
    """Bounded rendering of an offending text for messages and ``details``."""
    if len(text) <= _SHOWN_MAX_CHARS:
        return text
    return text[: _SHOWN_MAX_CHARS - 1] + "…"


def _fail(
    option: Option,
    expected: str,
    text: str,
    *,
    index: int | None = None,
    problem: str | None = None,
) -> InvalidParameterError:
    """Build the ``validation_error`` of a text that does not have the right syntax."""
    label = option.name if index is None else f"{option.name}[{index}]"
    message = f"Option {label!r}: expected {expected}, got {_shown(text)!r}"
    if problem:
        message += f" ({problem})"
    details: dict[str, object] = {
        "option": option.name,
        "reason": "wrong_type",
        "expected": expected,
        "value": _shown(text),
    }
    if index is not None:
        details["index"] = index
    hint = _HINTS.get(option.type) if option.split else _WHOLE_TEXTS
    return InvalidParameterError(message, details=details, hint=hint)


def _number(option: Option, text: str, index: int | None = None) -> float:
    token = text.strip()
    if _NUMBER.fullmatch(token) or _NON_FINITE.fullmatch(token):
        return float(token)
    raise _fail(option, _ITEM_EXPECTED.get(option.type, "number"), text, index=index)


def _integer(option: Option, text: str) -> int | float:
    token = text.strip()
    if _INTEGER.fullmatch(token):
        return int(token)
    if _NUMBER.fullmatch(token) or _NON_FINITE.fullmatch(token):
        return float(token)
    raise _fail(option, "integer", text)


def _json(option: Option, text: str) -> Any:
    """Parse JSON text; what is no JSON is a ``validation_error`` of the option."""
    try:
        return parse_json(text)
    except ValueError as exc:
        problem = (
            f"{exc.msg}, column {exc.colno}"
            if isinstance(exc, json.JSONDecodeError)
            else str(exc)
        )
        raise _fail(
            option, _EXPECTED[option.type], text, problem=f"invalid JSON: {problem}"
        ) from exc


def _items(text: str) -> list[str]:
    return [item.strip() for item in text.split(",")]


def _number_list(option: Option, text: str) -> Any:
    if text.lstrip().startswith("["):
        return _json(option, text)
    return [_number(option, item, index) for index, item in enumerate(_items(text))]


def _number_or_list(option: Option, text: str) -> Any:
    if text.lstrip().startswith("[") or "," in text:
        return _number_list(option, text)
    return _number(option, text)


def _string_list(option: Option, text: str) -> Any:
    if text.lstrip().startswith("["):
        return _json(option, text)
    items = _items(text) if option.split else [text]
    for index, item in enumerate(items):
        if not item:
            raise _fail(option, "string", item, index=index, problem="empty item")
    return items


def parse_option_value(option: Option, raw: str | bool) -> Any:
    """Convert the command-line text of one option into a JSON-native value.

    Parameters
    ----------
    option : Option
        Declaration of the option; its ``type`` selects the syntax.
    raw : str or bool
        Text given on the command line. Boolean options arrive as ``bool`` (the
        flags ``--name`` and ``--no-name`` carry no text) and are returned unchanged.

    Returns
    -------
    object
        ``float``/``int`` for numbers, ``str`` for strings, choices and paths,
        ``bool`` for booleans, ``list`` for lists and ``object`` values as parsed
        from JSON. Values are *not* checked against bounds or choices; use
        :meth:`~szkarpawa.Tool.validate_command` for that.

    Raises
    ------
    InvalidParameterError
        If the text does not have the syntax of the option type. ``details`` hold
        ``option``, ``reason="wrong_type"``, ``expected``, the (bounded) ``value`` and,
        for list items, the ``index`` -- the shape of the catalog's own type errors.

    Examples
    --------
    >>> from szkarpawa import Option
    >>> option = Option("length_km", "number", "Length [km]", "Długość [km]")
    >>> parse_option_value(option, "8.2")
    8.2
    """
    if isinstance(raw, bool):
        return raw
    kind = option.type
    if kind == "number":
        return _number(option, raw)
    if kind == "integer":
        return _integer(option, raw)
    if kind == "number_list":
        return _number_list(option, raw)
    if kind == "number_or_list":
        return _number_or_list(option, raw)
    if kind == "string_list":
        return _string_list(option, raw)
    if kind in ("object", "object_list"):
        return _json(option, raw)
    return raw


def parse_option_values(option: Option, given: Sequence[str | bool]) -> Any:
    """Convert every text a command line gives an option into its one value.

    Parameters
    ----------
    option : Option
        Declaration of the option.
    given : sequence of str or bool
        The texts in order, at least one; more than one only for :data:`LIST_TYPES`.

    Returns
    -------
    object
        The value of one text (:func:`parse_option_value`); of several, a list with
        the items of each, or for ``years`` their texts joined by commas.

    Raises
    ------
    InvalidParameterError
        As :func:`parse_option_value`.

    Examples
    --------
    >>> from szkarpawa import Option
    >>> option = Option("values", "number_list", "Values.", "Wartości.")
    >>> parse_option_values(option, ["1,2", "3"])
    [1.0, 2.0, 3.0]
    """
    if len(given) == 1:
        return parse_option_value(option, given[0])
    if option.type == "years":
        return ",".join(map(str, given))
    values: list[Any] = []
    for raw in given:
        value = parse_option_value(option, raw)
        values.extend(value if isinstance(value, list) else [value])
    return values
