"""MCP tools generated from a tool's catalog (AGI-5.2 to AGI-5.5, AGI-5.8, AGI-5.12).

Every catalog command that is an agent tool (``Command.agent_tool``; not a command
that a person starts and that serves until it is stopped) is one MCP tool, in catalog
order (deterministic):

* ``name`` -- the ``operation_id`` (``<tool>_<group>_<verb>``), at most 48
  characters;
* ``description`` -- the catalog ``summary``, ``description`` and ``rules``, English,
  at most 600 characters together (the catalog enforces it); nothing is appended;
* ``inputSchema`` -- :func:`nogat_core.catalog.input_schema` in English (2020-12,
  ``additionalProperties: false``, a ``description`` on every property) without the
  top-level ``oneOf`` of the ``one_of`` groups, which clients that pass the schema on
  to a model API reject. The alternatives are named in the ``description`` of each
  option that belongs to one, and :meth:`nogat_core.Tool.validate_command` still
  enforces them (``details.reason = "one_of"``);
* ``outputSchema`` -- the ``<tool>-result/1`` envelope (:mod:`nogat_core.mcp._output`);
* annotations ``title``, ``readOnlyHint``, ``destructiveHint``, ``idempotentHint`` and
  ``openWorldHint``, derived from ``Command.effects`` and the mode of the server.

Modes
-----
A writing command (``Command.writes``) runs on a server started with
``--allow-writes`` as the catalog declares it. Without it the server turns every call
into a plan (``check`` true, ``force`` ignored, see :mod:`nogat_core.mcp._calls`), so
the tool is read-only: ``readOnlyHint`` true, ``destructiveHint`` false, and the
descriptions of its ``check``, ``force`` and output options say so.

The selection of commands by family (``--tools``) is :mod:`nogat_core.mcp._families`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

import mcp.types as types

from nogat_core.catalog import Command, input_schema
from nogat_core.mcp._output import output_schema

if TYPE_CHECKING:
    from nogat_core.tool import Tool

__all__ = [
    "ALWAYS_LOAD_COMMANDS",
    "ALWAYS_LOAD_KEY",
    "CatalogTool",
    "catalog_tools",
]

ALWAYS_LOAD_KEY: Final = "anthropic/alwaysLoad"
"""Key of ``_meta`` that tells Claude Code to load a tool's definition up front."""
ALWAYS_LOAD_COMMANDS: Final = ("commands list", "commands schema")
"""The discovery commands (AGI-5.9): the only tools marked :data:`ALWAYS_LOAD_KEY`."""

_DROPPED_KEYWORDS: Final = ("oneOf",)


@dataclass(frozen=True)
class CatalogTool:
    """MCP tool of one catalog command.

    Attributes
    ----------
    definition : mcp.types.Tool
        The tool announced by ``tools/list``.
    command : Command
        The catalog command the tool runs.
    plan_only : bool
        The command writes files but the server is read-only: every call is a plan.
    """

    definition: types.Tool
    command: Command
    plan_only: bool


# --- tool definitions -----------------------------------------------------------------


def _alternatives(command: Command) -> dict[str, str]:
    """Return the suffix of the ``description`` of each option of a ``one_of`` group."""
    groups = " or ".join(
        " + ".join(f"`{name}`" for name in group) for group in command.one_of
    )
    suffix = f" Give exactly one of these alternatives: {groups}."
    return {name: suffix for group in command.one_of for name in group}


def _write_notes(command: Command, *, plan_only: bool) -> dict[str, str]:
    """Return the suffixes of the ``description`` of the options that concern writes."""
    notes: dict[str, str] = {}
    for option in command.options:
        if option.writes:
            notes[option.name] = (
                " The server is read-only (started without `--allow-writes`): "
                "nothing is written, the call only plans."
                if plan_only
                else " The server writes only inside its allowed directories."
            )
    if plan_only:
        notes["check"] = " Always true on this read-only server."
        notes["force"] = " Ignored on this read-only server."
    return notes


def _input_schema(command: Command, *, plan_only: bool) -> dict[str, Any]:
    """Return the catalog ``input_schema`` as the tool schema (module docstring)."""
    schema = {
        keyword: value
        for keyword, value in input_schema(command, "en").items()
        if keyword not in _DROPPED_KEYWORDS
    }
    notes = _write_notes(command, plan_only=plan_only)
    if command.one_of:
        for name, suffix in _alternatives(command).items():
            notes[name] = notes.get(name, "") + suffix
    properties: dict[str, Any] = {}
    for name, definition in schema["properties"].items():
        entry = dict(definition)
        if name in notes:
            entry["description"] = entry["description"] + notes[name]
        if plan_only and name == "check":
            entry["default"] = True
        properties[name] = entry
    schema["properties"] = properties
    return schema


def _description(command: Command) -> str:
    """Return ``summary``, ``description`` and ``rules`` of the command as one text."""
    parts = [command.summary, command.description]
    if command.rules:
        parts.append(" ".join(command.rules))
    return "\n\n".join(parts)


def _catalog_tool(
    command: Command, *, allow_writes: bool, envelope: dict[str, Any]
) -> CatalogTool:
    """Build the MCP tool of one command for a server in the given mode."""
    effects = command.effects
    plan_only = command.writes and not allow_writes
    read_only = effects.read_only or plan_only
    definition = types.Tool(
        name=command.operation_id,
        title=command.summary,
        description=_description(command),
        input_schema=_input_schema(command, plan_only=plan_only),
        output_schema=envelope,
        annotations=types.ToolAnnotations(
            title=command.summary,
            read_only_hint=read_only,
            destructive_hint=effects.destructive and not read_only,
            idempotent_hint=effects.idempotent,
            open_world_hint=effects.network,
        ),
        _meta=(
            {ALWAYS_LOAD_KEY: True} if command.name in ALWAYS_LOAD_COMMANDS else None
        ),
    )
    return CatalogTool(definition=definition, command=command, plan_only=plan_only)


def catalog_tools(
    tool: Tool, commands: Sequence[Command], *, allow_writes: bool
) -> dict[str, CatalogTool]:
    """Build the MCP tools of the given catalog commands of a tool.

    Parameters
    ----------
    tool : Tool
        The tool whose commands they are: its envelope is the ``outputSchema``.
    commands : sequence of Command
        Catalog commands of the tool, normally the result of
        :func:`~nogat_core.mcp._families.select_commands`; a command that is not an
        agent tool (``Command.agent_tool`` false) gets no MCP tool.
    allow_writes : bool
        Whether the server writes files (``--allow-writes``); without it a writing
        command is a plan-only, read-only MCP tool.

    Returns
    -------
    dict of {str : CatalogTool}
        MCP tools by name (``operation_id``), in the order of ``commands``.
    """
    envelope = output_schema(tool.name)
    tools: dict[str, CatalogTool] = {}
    for command in commands:
        if not command.agent_tool:
            continue
        entry = _catalog_tool(command, allow_writes=allow_writes, envelope=envelope)
        tools[entry.definition.name] = entry
    return tools
