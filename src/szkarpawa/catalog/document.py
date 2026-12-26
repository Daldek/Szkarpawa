"""Serialization of a tool's command catalog: documents and JSON Schemas of options.

The catalog is published in three forms, all generated from the declarations of the
tool's groups (:meth:`szkarpawa.Tool.commands`):

* :func:`catalog_document` -- the ``<tool>-commands/1`` document (Nogat
  ``commands-1``, AGI-2.4): every command with its options, result, computation
  version, effects, rules, examples, errors and Polish texts (``i18n.pl``), and in the
  document of one command the typical ranges it checks (``typical_ranges``);
* :func:`command_list` -- the ``<tool>-command-list/1`` summary of ``commands list``
  (AGI-1.5: summary first, schema on demand), each command with its computation
  version;
* :func:`input_schema` -- the JSON Schema (2020-12) of the options of one command,
  the ``inputSchema`` of its MCP tool.

Documents are plain dictionaries; :class:`Document` wraps one for the library API
(``to_dict()``/``to_json()``, AGI-4.4).
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from szkarpawa._serialization import to_jsonable
from szkarpawa._years import YEARS_PATTERN
from szkarpawa.catalog.spec import Command, Lang, Option, RangeCheck
from szkarpawa.exceptions import InvalidParameterError

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "SCHEMA_DIALECT",
    "Document",
    "catalog_document",
    "command_entry",
    "command_list",
    "input_schema",
    "paginate",
]

SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"
"""JSON Schema dialect of every ``input_schema``."""

_STANDARD_TYPES: Final[Mapping[str, str]] = {
    "number": "number",
    "integer": "integer",
    "string": "string",
    "boolean": "boolean",
    "choice": "string",
    "number_list": "array",
    # commands-1 gives one JSON type per option: a number or a list is described by
    # its scalar form; the list form is in the description and in the JSON Schema
    # (``anyOf``) of input_schema.
    "number_or_list": "number",
    "string_list": "array",
    "object_list": "array",
    "years": "string",
    "path": "string",
    "object": "object",
}
_ITEM_TYPES: Final[Mapping[str, str]] = {
    "number_list": "number",
    "string_list": "string",
    "object_list": "object",
}
_ALTERNATIVES: Final = "alternatives"
"""``one_of`` identifier of the options that are alternatives (see :func:`_option`)."""


def _groups(command: Command) -> dict[str, str]:
    """Return the ``one_of`` identifier of each option of a group (AGI-2.3)."""
    groups = {name: _ALTERNATIVES for group in command.one_of for name in group}
    for group in command.exclusive:
        groups.update(dict.fromkeys(group, "target" if "root" in group else group[0]))
    return groups


_EXAMPLE_VALUES: Final = 3


@dataclass(frozen=True)
class Document:
    """A JSON document of the catalog with ``to_dict()`` and ``to_json()``.

    Parameters
    ----------
    data : Mapping
        The document; it is JSON-compatible and has a ``schema`` key.
    """

    data: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Return a deep copy of the document as a dictionary."""
        copied: dict[str, Any] = json.loads(json.dumps(self.data, allow_nan=False))
        return copied

    def to_json(self, indent: int | None = None) -> str:
        """Return the document as JSON text (UTF-8 characters are not escaped)."""
        return json.dumps(self.data, ensure_ascii=False, allow_nan=False, indent=indent)


# --- pagination -----------------------------------------------------------------------


def _decode_cursor(cursor: str | None, total: int) -> int:
    if cursor is None:
        return 0
    try:
        offset = int(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("ascii"))
    except (ValueError, binascii.Error, UnicodeError):
        offset = -1
    if not 0 <= offset <= total:
        raise InvalidParameterError(
            f"Option 'cursor': {cursor!r} is not a cursor of this collection",
            details={"option": "cursor", "reason": "invalid_cursor", "value": cursor},
            hint="Pass the next_cursor of the previous page unchanged.",
        )
    return offset


def paginate[T](
    items: Sequence[T], limit: int, cursor: str | None
) -> tuple[Sequence[T], dict[str, Any]]:
    """Return one page of ``items`` and its ``page`` document.

    Parameters
    ----------
    items : sequence
        The whole collection.
    limit : int
        Items per page (at least 1).
    cursor : str or None
        ``next_cursor`` of the previous page; ``None`` starts at the beginning.

    Returns
    -------
    tuple
        The page and ``{"total", "next_cursor", "truncated"}``.

    Raises
    ------
    InvalidParameterError
        If ``cursor`` was not produced by this function for this collection.
    """
    total = len(items)
    start = _decode_cursor(cursor, total)
    end = start + limit
    page: dict[str, Any] = {"total": total, "truncated": end < total}
    if end < total:
        page["next_cursor"] = base64.urlsafe_b64encode(str(end).encode()).decode()
    else:
        page["next_cursor"] = None
    return items[start:end], page


# --- options --------------------------------------------------------------------------


def _example_values(command: Command, option: Option) -> list[Any]:
    values: list[Any] = []
    for example in command.examples:
        value = example.get(option.name)
        if value is None:
            continue
        converted = to_jsonable(value)
        if converted not in values:
            values.append(converted)
    return values[:_EXAMPLE_VALUES]


def _option(
    tool: Tool, command: Command, option: Option, groups: Mapping[str, str]
) -> dict[str, Any]:
    """One entry of ``options`` (AGI-2.3)."""
    entry: dict[str, Any] = {
        "name": option.name,
        "type": _STANDARD_TYPES[option.type],
    }
    if option.type in _ITEM_TYPES:
        entry["items"] = _ITEM_TYPES[option.type]
    if option.unit is not None:
        entry["unit"] = option.unit
    entry["required"] = option.required
    if option.default is not None:
        entry["default"] = to_jsonable(option.normalize(option.default))
    if option.type == "choice":
        entry["enum"] = [
            {"value": value, "meaning": option.meanings.get(value, "")}
            for value in option.choices
        ]
    if option.minimum is not None:
        entry["min"] = option.minimum
    if option.maximum is not None:
        entry["max"] = option.maximum
    if option.exclusive_minimum is not None:
        entry["exclusive_minimum"] = option.exclusive_minimum
    if option.exclusive_maximum is not None:
        entry["exclusive_maximum"] = option.exclusive_maximum
    if option.type == "years":
        entry["pattern"] = YEARS_PATTERN
    if option.format is not None:
        entry["format"] = option.format
    examples = _example_values(command, option)
    if examples:
        entry["examples"] = examples
    label = tool.option_label(command.name, option.name)
    if label is not None:
        entry["label"] = label[0]
    entry["description"] = option.description
    if option.name in groups:
        entry["one_of"] = groups[option.name]
    if option.path_role is not None:
        entry["path_role"] = option.path_role
    polish: dict[str, Any] = {} if label is None else {"label": label[1]}
    polish["description"] = option.description_pl
    if option.meanings_pl:
        polish["enum"] = dict(option.meanings_pl)
    entry["i18n"] = {"pl": polish}
    return entry


def _range_entry(tool: Tool, check: RangeCheck) -> dict[str, Any]:
    """One entry of ``typical_ranges``: the declaration with the range of the table."""
    found = tool.typical_range(check.method, check.parameter)
    entry: dict[str, Any] = {
        "method": check.method,
        "parameter": check.parameter,
        "inputs": list(check.inputs),
    }
    if check.result is not None:
        entry["result"] = check.result
    entry.update(minimum=found.minimum, maximum=found.maximum, unit=found.unit)
    if found.relative_to is not None:
        entry["relative_to"] = found.relative_to
    entry["notice"] = found.notice
    entry["verified"] = found.verified
    entry["source"] = found.source
    entry["i18n"] = {"pl": {"source": found.source_pl}}
    return entry


def _effects(command: Command) -> dict[str, Any]:
    """Return the ``effects`` of a command as commands-1 writes them (AGI-2.2)."""
    effects = command.effects
    return {
        "read_only": effects.read_only,
        "writes": effects.writes,
        "idempotent": effects.idempotent,
        "network": effects.network,
        "destructive": effects.destructive,
    }


def _rest(command: Command) -> dict[str, Any] | None:
    """Return the ``rest`` of a command: its route on the tool's server or None."""
    route = command.rest
    return None if route is None else route.to_dict()


def command_entry(
    tool: Tool, command: Command, *, typical_ranges: bool = False
) -> dict[str, Any]:
    """Return the catalog entry of one command (Nogat ``commands-1`` ``command``).

    Parameters
    ----------
    tool : Tool
        The tool whose command it is.
    command : Command
        The declaration.
    typical_ranges : bool, optional
        Add the ``typical_ranges`` of a command that checks typical ranges; only the
        document of one command carries them (:func:`catalog_document`).

    Returns
    -------
    dict
        ``name``, ``operation_id``, ``function``, ``summary``, ``description``,
        ``options``, ``result``, ``computation_version`` (CMP-2.9), ``effects``,
        ``check``, ``rest``, ``families``, ``rules``, ``examples`` (``call``, the
        canonical line of :func:`~szkarpawa.catalog.lines.format_command`, and a
        ``result`` excerpt), ``errors``, ``i18n``, ``long`` for a long command, and two
        additions of the framework: for alternative option groups, ``one_of`` (the
        groups, each a list of option names, exactly one of which must be given
        completely), and with ``typical_ranges`` for a command that checks typical
        ranges, ``typical_ranges``: each ``method``, ``parameter``, ``inputs`` (the
        options or record fields the value is taken from, first choice first),
        ``result`` (the result field that holds a value that is not an input),
        ``minimum`` and ``maximum`` (``null`` for none; shares of the result field
        ``relative_to`` when it is given), ``unit``, ``notice`` (the code a value
        outside gives), ``verified``, ``source`` and ``i18n.pl.source`` (the tool's
        table of typical ranges).
    """
    from szkarpawa.catalog.lines import format_command

    groups = _groups(command)
    entry: dict[str, Any] = {
        "name": command.name,
        "operation_id": command.operation_id,
        "function": command.function,
        "summary": command.summary,
        "description": command.description,
        "options": [_option(tool, command, item, groups) for item in command.options],
        "result": {
            "schema": command.result_schema,
            "cardinality": command.cardinality,
        },
        "computation_version": command.computation_version,
        "effects": _effects(command),
        "check": command.check,
        "rest": _rest(command),
        "families": list(command.families),
        "rules": list(command.rules),
        "examples": [
            {
                "call": format_command(tool, command, example),
                "result": to_jsonable(dict(command.example_results[number])),
            }
            for number, example in enumerate(command.examples)
        ],
        "errors": list(command.errors),
        "i18n": {
            "pl": {
                "summary": command.summary_pl,
                "description": command.description_pl,
                "rules": list(command.rules_pl),
            }
        },
    }
    if command.long:
        entry["long"] = True
    if command.one_of:
        entry["one_of"] = [list(group) for group in command.one_of]
    if typical_ranges and command.typical_ranges:
        entry["typical_ranges"] = [
            _range_entry(tool, check) for check in command.typical_ranges
        ]
    return entry


def catalog_document(
    tool: Tool, commands: Iterable[Command], *, typical_ranges: bool = False
) -> dict[str, Any]:
    """Return the ``<tool>-commands/1`` document of ``commands``.

    Parameters
    ----------
    tool : Tool
        The tool whose catalog it is.
    commands : iterable of Command
        The commands to describe, in catalog order.
    typical_ranges : bool, optional
        Give each command its ``typical_ranges`` (:func:`command_entry`). True for
        the document of one command (``commands schema --command``,
        ``<tool> <group> <command> --schema``, :meth:`~szkarpawa.Tool.command_schema`);
        the pages of ``commands schema`` and the documents of a group or of the whole
        catalog leave them out, so a default page stays within its budget (DOC-1.7).

    Returns
    -------
    dict
        ``{"schema", "tool", "version", "commands"}``.
    """
    return {
        "schema": tool.schema("commands"),
        "tool": tool.name,
        "version": tool.version,
        "commands": [
            command_entry(tool, command, typical_ranges=typical_ranges)
            for command in commands
        ],
    }


def command_list(
    tool: Tool, commands: Iterable[Command], lang: Lang = "en"
) -> dict[str, Any]:
    """Return the ``<tool>-command-list/1`` document of ``commands``.

    Parameters
    ----------
    tool : Tool
        The tool whose catalog it is.
    commands : iterable of Command
        The commands to list, in catalog order.
    lang : {"pl", "en"}, optional
        Language of the summaries; machine output uses English (AGI-9.2).

    Returns
    -------
    dict
        ``{"schema", "tool", "version", "commands"}`` with, per command, ``name``,
        ``operation_id``, ``summary``, ``families``, ``read_only``,
        ``computation_version`` (CMP-2.9), ``check`` and ``rest``, its route on the
        tool's server, which answers this list at ``/api/v1/commands/list`` (AGI-6.7,
        AGI-6.8). ``effects``, which a list MAY carry, stays in ``commands schema``:
        the whole list keeps within the page of DOC-1.7.
    """
    return {
        "schema": tool.schema("command-list"),
        "tool": tool.name,
        "version": tool.version,
        "commands": [
            {
                "name": command.name,
                "operation_id": command.operation_id,
                "summary": command.summarize(lang),
                "families": list(command.families),
                "read_only": command.effects.read_only,
                "computation_version": command.computation_version,
                "check": command.check,
                "rest": _rest(command),
            }
            for command in commands
        ],
    }


# --- JSON Schema of the options -------------------------------------------------------


def input_schema(command: Command, lang: Lang = "en") -> dict[str, Any]:
    """Describe the options of ``command`` as a JSON Schema (2020-12) object.

    Parameters
    ----------
    command : Command
        The declaration.
    lang : {"pl", "en"}, optional
        Language of the option descriptions.

    Returns
    -------
    dict
        ``{"$schema", "type": "object", "properties", "required", "oneOf",
        "additionalProperties": false, "examples"}``; ``properties`` come from
        :meth:`szkarpawa.Option.json_schema`, ``oneOf`` holds one ``required`` group
        per ``one_of`` alternative.
    """
    schema: dict[str, Any] = {
        "$schema": SCHEMA_DIALECT,
        "type": "object",
        "properties": {
            option.name: option.json_schema(lang, tool=command.tool)
            for option in command.options
        },
    }
    required = [option.name for option in command.options if option.required]
    if required:
        schema["required"] = required
    if command.one_of:
        schema["oneOf"] = [{"required": list(group)} for group in command.one_of]
    schema["additionalProperties"] = False
    if command.examples:
        schema["examples"] = [to_jsonable(dict(item)) for item in command.examples]
    return schema
