"""Instructions of the MCP server (AGI-5.10): how the tools fit together, in short.

The text is the ``instructions`` field of the server; clients load it at the start of
every session and truncate it at 4,096 characters (DOC-1.7, :data:`MAX_CHARS`). It
states what the tool descriptions cannot: what the tool does (``Tool.summary``), the
relations between the tools and the order discover -> check -> run -> read, the rules
of the tool's agent guide (:func:`nogat_core.guide.principles`, the same text as in
its ``AGENTS.md`` and ``llms.txt``), what only the tool can say
(``Tool.mcp_instructions``: where its input data come from, its providers) and the
limits of this server (files only in the allowed directories, write mode, active
families). The names of the tools are read from the catalog, never typed here.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING, Final

from nogat_core.guide import principles

if TYPE_CHECKING:
    from nogat_core.tool import Tool

__all__ = ["MAX_CHARS", "build_instructions"]

MAX_CHARS: Final = 4096
"""Upper bound of the length of the instructions in characters (DOC-1.7)."""

_FLOW: Final = (
    "Tools are the commands of the {title} catalog, named `{name}_<group>_<verb>`: "
    "{summary} Work in this order: discover (`{list_tool}`, then `{schema_tool}` for "
    "one command) -> check (a tool that writes a file plans with `check`) -> run -> "
    "read (`result`, `notices`, `result.files`)."
)
_RULES: Final = "Rules:"
_DIRS: Final = "Allowed directories (`--allow-dir`): {dirs}."
_COUNTED_DIRS: Final = (
    "{count} allowed directories (`--allow-dir`); a `forbidden` error lists them in "
    "`details.allowed_dirs`."
)
_NO_DIRS: Final = (
    "No allowed directory (`--allow-dir`): every path option is refused (`forbidden`); "
    "commands that take values work."
)
_WRITES: Final = (
    "Writes are enabled (`--allow-writes`): a writing tool writes inside the allowed "
    "directories; an existing file is replaced only with `force`."
)
_READ_ONLY: Final = (
    "Read-only (no `--allow-writes`): tools that write files run as `check` "
    "(`check` is forced to true, `force` is ignored) and return a plan; nothing is "
    "written."
)
_FAMILIES: Final = (
    "Exposed families (`--tools`): {families}; other tools are not listed."
)


def _directories(allowed_dirs: Sequence[str]) -> Iterator[str]:
    """Yield the lines that can state the directories, the most complete first."""
    if not allowed_dirs:
        yield _NO_DIRS
        return
    yield _DIRS.format(dirs=", ".join(allowed_dirs))
    yield _COUNTED_DIRS.format(count=len(allowed_dirs))


def build_instructions(
    tool: Tool,
    *,
    allowed_dirs: Sequence[str],
    allow_writes: bool,
    families: Sequence[str] | None = None,
) -> str:
    """Build the ``instructions`` text of a tool's server.

    Parameters
    ----------
    tool : Tool
        The tool whose catalog the server serves.
    allowed_dirs : sequence of str
        Absolute directories the server allows for files; empty when it allows none.
        When their paths would take the text over :data:`MAX_CHARS`, only their
        number is stated.
    allow_writes : bool
        Whether the server writes files.
    families : sequence of str, optional
        The families selected with ``--tools``; ``None`` when all tools are exposed.

    Returns
    -------
    str
        The workflow, the rules of the tool's agent guide, the tool's own
        paragraphs and the lines of this server's state (directories, write mode,
        families); at most :data:`MAX_CHARS` characters.

    Raises
    ------
    ValueError
        If the texts of the tool take the instructions over :data:`MAX_CHARS`
        characters even without the paths of the directories, or a rule of its
        guide names an option or a command that its catalog lacks.
    """
    head = [
        _FLOW.format(
            title=tool.title,
            name=tool.name,
            summary=tool.summary,
            list_tool=tool.get_command("commands list").operation_id,
            schema_tool=tool.get_command("commands schema").operation_id,
        )
    ]
    rules = principles(tool)
    if rules:
        head.append(_RULES)
        head += [f"{number}. {rule}" for number, rule in enumerate(rules, start=1)]
    if tool.mcp_instructions.strip():
        head.append(tool.mcp_instructions.strip())
    tail = [_WRITES if allow_writes else _READ_ONLY]
    if families is not None:
        tail.append(_FAMILIES.format(families=", ".join(dict.fromkeys(families))))
    text = ""
    for directories in _directories(allowed_dirs):
        text = "\n".join([*head, directories, *tail])
        if len(text) <= MAX_CHARS:
            return text
    raise ValueError(
        f"The MCP instructions of {tool.name!r} take {len(text)} characters, more "
        f"than {MAX_CHARS}: shorten Tool.mcp_instructions or the guide's principles"
    )
