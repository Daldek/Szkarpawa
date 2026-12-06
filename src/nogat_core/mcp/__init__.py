"""MCP server of a tool on nogat-core: its command catalog for AI agents.

The third adapter of a tool's catalog, next to the Python API and the CLI (extra
``nogat-core[mcp]``): every catalog command is one MCP tool named by its
``operation_id``, with the command's JSON Schema as input schema and the
``<tool>-result/1`` envelope as output schema. A call answers with the envelope
(``structuredContent`` plus the same JSON as text) or, with ``isError``, with the
``<tool>-error/1`` document. Without ``allowed_dirs`` the commands that take files are
refused (``forbidden``); commands that take only values work. Without
``allow_writes`` the commands that write files only plan (``check``).

* :func:`create_server` -- the SDK ``Server`` of a :class:`~nogat_core.Tool` (for
  tests and other transports);
* :func:`run_stdio` -- serve it over stdio (``<tool> mcp`` and ``<tool>-mcp``,
  ``[--allow-dir DIR]... [--allow-writes] [--tools FAMILIES]``);
* :func:`main` -- the body of a tool's console script ``<tool>-mcp``.

Importing this package does not import the SDK; the functions that serve raise
:class:`~nogat_core.exceptions.MissingDependencyError` when it is missing.

Examples
--------
A tool's console script::

    def mcp_main() -> None:
        raise SystemExit(nogat_core.mcp.main(TOOL))

Claude Code::

    claude mcp add <tool> -- <tool>-mcp --allow-dir ~/<tool>-data

Other clients (``mcpServers``)::

    {"command": "<tool>-mcp", "args": ["--allow-dir", "/path/to/data"]}
"""

from nogat_core.mcp.server import create_server, main, run_stdio

__all__ = ["create_server", "main", "run_stdio"]
