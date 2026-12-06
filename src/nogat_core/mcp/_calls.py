"""Calls of the MCP tools (AGI-5.5, AGI-5.7, AGI-5.8).

A call runs the catalog command through
:func:`nogat_core.catalog.dispatch.run_command` -- the only validator and the only
place of the path policy -- in a worker thread, so a long computation does not stop
the other requests of the connection. The path policy gets the directories of the
server; an empty list refuses every path option (``forbidden``), while commands
without files work.

Modes
-----
On a server started without ``--allow-writes`` a writing command never writes: the
call runs with ``check`` true and ``force`` dropped, so its result is the
``<tool>-plan/1`` document of the targets (``write``, ``replace`` or ``conflict``).

Answers
-------
* Success: ``structuredContent`` is the ``<tool>-result/1`` envelope and the only
  text content is the same document as compact JSON (clients that ignore structured
  content still get it).
* Failure: ``isError`` with the ``<tool>-error/1`` document (English), in the same
  two forms. A :class:`~nogat_core.exceptions.NogatCoreError` keeps its code; an
  ``OSError`` is an ``io_error``; any other exception is an ``internal_error`` (its
  traceback goes to the log of the server, i.e. to stderr, never to the client).

A request cancelled by the client waits for its worker thread: a command that writes a
file is never cut off halfway, and its answer is dropped.
"""

from __future__ import annotations

import functools
import json
import logging
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import anyio.to_thread
import mcp.types as types

from nogat_core.catalog.dispatch import run_command
from nogat_core.exceptions import error_document
from nogat_core.mcp._tools import CatalogTool

if TYPE_CHECKING:
    from nogat_core.tool import Tool

__all__ = ["call_tool", "execute"]

_LOG = logging.getLogger(__name__)


def _json(document: Mapping[str, Any]) -> str:
    """Compact JSON of a document (UTF-8 text, no ``NaN``)."""
    return json.dumps(
        document, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def _answer(
    document: Mapping[str, Any], *, is_error: bool = False
) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(text=_json(document))],
        structured_content=dict(document),
        is_error=is_error,
    )


def execute(
    tool: Tool,
    entry: CatalogTool,
    arguments: Mapping[str, Any],
    *,
    allowed_dirs: Sequence[str],
    former: str | None = None,
) -> types.CallToolResult:
    """Run the command of an MCP tool and describe the outcome as a tool result.

    Parameters
    ----------
    tool : Tool
        The tool whose catalog the server serves.
    entry : CatalogTool
        The called MCP tool.
    arguments : Mapping[str, Any]
        Arguments of the call: the options of the command. A plan-only MCP tool
        (:attr:`CatalogTool.plan_only`) takes ``check`` as true whatever is given and
        ignores ``force``.
    allowed_dirs : sequence of str
        Directories every path option must lie in; empty refuses every path.
    former : str, optional
        The former name of the MCP tool that the call gave
        (``Command.deprecated_operation_ids``): the envelope then carries the notice
        ``deprecated``.

    Returns
    -------
    mcp.types.CallToolResult
        The envelope on success, the error document with ``isError`` otherwise;
        raises no ``Exception``.
    """
    options = dict(arguments)
    if entry.plan_only:
        options.pop("force", None)
        options["check"] = True
    try:
        outcome = run_command(
            tool, former or entry.command, options, allowed_dirs=allowed_dirs
        )
        return _answer(outcome.to_dict())
    except Exception as exc:
        document = error_document(exc, entry.command.name, tool=tool.name)
        if document["code"] == "internal_error":
            _LOG.error(
                "MCP tool %s failed with an internal error",
                entry.definition.name,
                exc_info=exc,
            )
        return _answer(document, is_error=True)


async def call_tool(
    tool: Tool,
    entry: CatalogTool,
    arguments: Mapping[str, Any],
    *,
    allowed_dirs: Sequence[str],
    former: str | None = None,
) -> types.CallToolResult:
    """Run :func:`execute` in a worker thread (parameters and result as there)."""
    return await anyio.to_thread.run_sync(
        functools.partial(
            execute, tool, entry, arguments, allowed_dirs=allowed_dirs, former=former
        )
    )
