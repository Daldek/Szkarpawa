"""Guides for AI agents generated from a tool's command catalog (AGI section 8).

:func:`agent_guide` renders ``AGENTS.md`` (``format="agents"``), ``llms.txt``
(``format="llms"``) and the compact block for the ``AGENTS.md`` of a consumer
repository (``format="agents-md-block"``), always in English (AGI-9.2), from the
hand-written templates of the tool (``<format>.md`` in the directory its
:class:`Guide` names). Every marker ``<!-- <tool>:<block> -->`` of a template is
replaced by a block generated from the command catalog, the tool's error advice and
the data of its :class:`Guide`: the principles shared with the MCP server
instructions (:func:`principles`) and the typical flows, whose steps are catalog
commands rendered as CLI lines. A marker that fills a whole line takes a block of any
number of lines, a marker inside a line a one-line block; an unknown block or a block
used twice is a program error (``ValueError``).

Blocks: ``rules`` (the principles, numbered), ``python_example`` and ``cli_example``
(the guide's example call), ``index`` (one heading per group, a line per command),
``group_names``, ``errors`` (a table of the codes with exit code and advice),
``error_codes``, ``flows`` and ``block_commands`` (the lines of the compact block).

The flows are checked while they are rendered: every step names an existing command
and gives valid options (:meth:`~szkarpawa.Tool.validate_command`), so a renamed
option or command stops the generator instead of leaving a stale example in the guide.
The principles name options and commands through ``{opt:...}`` and ``{cmd:...}``
placeholders that are checked against the catalog in the same way.

The output depends only on the installed packages (no dates, no version, no local
paths), so ``AGENTS.md`` and ``llms.txt`` in a tool's repository root are derived files
that its tests compare byte for byte with the generator. The guides describe the
agent tools only: a command with ``agent_tool`` false (a GUI server a person starts)
has no line in the command index and its group is not listed.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.resources import files
from typing import TYPE_CHECKING, Final, Literal, cast

from szkarpawa.catalog.spec import Command
from szkarpawa.exceptions import ERROR_CODES

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "GUIDE_FORMATS",
    "Flow",
    "Guide",
    "GuideFormat",
    "Step",
    "agent_guide",
    "block_markers",
    "inject_block",
    "principles",
]

GuideFormat = Literal["agents", "llms", "agents-md-block"]
GUIDE_FORMATS: Final[tuple[str, ...]] = ("agents", "llms", "agents-md-block")
"""Formats of :func:`agent_guide` (AGI-3.8)."""

_PLACEHOLDER: Final = re.compile(r"\{(?P<kind>opt|cmd):(?P<name>[^{}]+)\}")


def block_markers(tool: str) -> tuple[str, str]:
    """Return the markers that delimit a tool's block in a consumer's AGENTS.md.

    Parameters
    ----------
    tool : str
        Name of the tool.

    Returns
    -------
    tuple of str
        ``("<!-- BEGIN <tool> -->", "<!-- END <tool> -->")`` (AGI-8.2).

    Examples
    --------
    >>> block_markers("hydrolog")
    ('<!-- BEGIN hydrolog -->', '<!-- END hydrolog -->')
    """
    return f"<!-- BEGIN {tool} -->", f"<!-- END {tool} -->"


@dataclass(frozen=True)
class Step:
    """One step of a flow: a catalog command or a line of another tool.

    Parameters
    ----------
    note : str
        What the step gives, Markdown.
    command : str, optional
        The catalog command of the step.
    options : Mapping, optional
        Its options, valid for the command.
    external : str, optional
        A line of another tool of the ecosystem, instead of a command.

    Raises
    ------
    ValueError
        If not exactly one of ``command`` and ``external`` is given.
    """

    note: str
    command: str | None = None
    options: Mapping[str, object] = field(default_factory=dict)
    external: str | None = None

    def __post_init__(self) -> None:
        """Check that the step is a command or an external line."""
        if (self.command is None) == (self.external is None):
            raise ValueError("A flow step needs exactly one of command and external")


@dataclass(frozen=True)
class Flow:
    """A typical task of an agent: a title, an introduction and its steps."""

    title: str
    intro: str
    steps: tuple[Step, ...]


@dataclass(frozen=True, kw_only=True)
class Guide:
    """The texts and templates of a tool's agent guides.

    Parameters
    ----------
    templates : tuple of str
        The package and the directory inside it that hold ``agents.md``, ``llms.md``
        and ``agents-md-block.md`` (``("hydrolog", "_data", "agents")``).
    group_titles : Mapping of str to str
        A title for each group of the catalog that is listed.
    principles : tuple of str
        The rules for an agent (Markdown; ``{opt:...}`` and ``{cmd:...}`` name options
        and commands of the catalog), shared with the MCP instructions.
    error_advice : Mapping of str to str
        What each error code the tool can end with means for an agent: the codes of
        the ``errors`` block, in the order of the registry. Every code a command
        declares needs one.
    example : tuple of (str, Mapping)
        The command and options of the guide's example call.
    block_commands : tuple of (str, Mapping)
        The commands and options of the compact block, discovery first.
    compact_groups : Mapping of str to str, optional
        Groups whose index entry is one line naming every command, with what they do
        in one clause (to keep AGENTS.md within its budget, DOC-1.7).
    flows : tuple of Flow, optional
        The typical flows.
    external_tools : tuple of str, optional
        The programs of other tools that a flow step may run.
    paths_url : str or None, optional
        The page the group headings of the index link (the tool's computation paths);
        ``None`` for plain headings.
    """

    templates: tuple[str, ...]
    group_titles: Mapping[str, str]
    principles: tuple[str, ...]
    error_advice: Mapping[str, str]
    example: tuple[str, Mapping[str, object]]
    block_commands: tuple[tuple[str, Mapping[str, object]], ...]
    compact_groups: Mapping[str, str] = field(default_factory=dict)
    flows: tuple[Flow, ...] = ()
    external_tools: tuple[str, ...] = ()
    paths_url: str | None = None


# --- helpers --------------------------------------------------------------------------


def _code(text: object) -> str:
    return f"`{text}`"


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    def cell(text: str) -> str:
        return text.replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(cell(text) for text in header) + " |",
        "|" + "---|" * len(header),
    ]
    lines += ["| " + " | ".join(cell(text) for text in row) + " |" for row in rows]
    return "\n".join(lines)


def _groups(commands: Sequence[Command]) -> dict[str, list[Command]]:
    """Group the agent tools among ``commands`` by group, in catalog order."""
    grouped: dict[str, list[Command]] = {}
    for command in commands:
        if command.agent_tool:
            grouped.setdefault(command.group, []).append(command)
    return grouped


def _guide(tool: Tool) -> Guide:
    if tool.guide is None:
        raise ValueError(f"Tool {tool.name!r} declares no guide (Tool.guide)")
    return tool.guide


def _checked(text: str, commands: Sequence[Command]) -> str:
    """``text`` with its ``{opt:...}``/``{cmd:...}`` placeholders checked and replaced.

    Raises
    ------
    ValueError
        If a placeholder names an option or a command that the catalog lacks.
    """
    options = {option.name for command in commands for option in command.options}
    names = {command.name for command in commands}

    def fill(match: re.Match[str]) -> str:
        known, kind = (
            (options, "option") if match["kind"] == "opt" else (names, "command")
        )
        if match["name"] not in known:
            raise ValueError(
                f"The guide names the {kind} {match['name']!r}, which the catalog "
                "does not have"
            )
        return match["name"]

    return _PLACEHOLDER.sub(fill, text)


# --- blocks ---------------------------------------------------------------------------


def principles(tool: Tool) -> tuple[str, ...]:
    """Return the rules for an agent, shared by the guides and the MCP instructions.

    Parameters
    ----------
    tool : Tool
        The tool, with its :class:`Guide`.

    Returns
    -------
    tuple of str
        The rules as English Markdown (one string per rule, without numbering); the
        options and commands they name exist in the catalog's listed commands
        (:meth:`~szkarpawa.Tool.listed_commands`). Empty for a tool without a guide.

    Raises
    ------
    ValueError
        If a rule names an option or a command the listed commands lack (a replaced
        command among them).
    """
    if tool.guide is None:
        return ()
    commands = tool.listed_commands()
    return tuple(_checked(rule, commands) for rule in tool.guide.principles)


class _Blocks:
    """The generated blocks of one tool's guide (rendered only when used)."""

    def __init__(self, tool: Tool) -> None:
        self.tool = tool
        self.guide = _guide(tool)

    def table(self) -> dict[str, Callable[[], str]]:
        return {
            "rules": self.rules,
            "python_example": self.python_example,
            "cli_example": self.cli_example,
            "index": self.index,
            "group_names": self.group_names,
            "errors": self.errors,
            "error_codes": self.error_codes,
            "flows": self.flows,
            "block_commands": self.block_commands,
        }

    def rules(self) -> str:
        return "\n".join(
            f"{number}. {rule}"
            for number, rule in enumerate(principles(self.tool), start=1)
        )

    def _compact_entry(self, group: str, commands: Sequence[Command]) -> str:
        names = ", ".join(_code(command.name) for command in commands)
        return (
            f"- {names} (tools `{self.tool.name}_{group}_<verb>`, `-` as `_`): "
            f"{self.guide.compact_groups[group]}; summaries: `commands list`."
        )

    def index(self) -> str:
        lines = []
        url = self.guide.paths_url
        for group, commands in _groups(self.tool.listed_commands()).items():
            title = f"{group}: {self.guide.group_titles.get(group, group)}"
            lines.append(f"### [{title}][paths]" if url else f"### {title}")
            if group in self.guide.compact_groups:
                lines.append(self._compact_entry(group, commands))
                continue
            lines += [
                f"- {_code(command.name)} ({_code(command.operation_id)}): "
                f"{command.summary}"
                for command in commands
            ]
        if url:
            lines += ["", f"[paths]: {url}"]
        return "\n".join(lines)

    def group_names(self) -> str:
        return ", ".join(_code(group) for group in _groups(self.tool.listed_commands()))

    def _codes(self) -> list[str]:
        advice = self.guide.error_advice
        declared = {code for c in self.tool.listed_commands() for code in c.errors}
        missing = sorted(declared - set(advice))
        if missing:
            raise ValueError(
                f"The guide has no description of the error codes {missing}"
            )
        unknown = sorted(set(advice) - set(ERROR_CODES))
        if unknown:
            raise ValueError(f"The guide describes unknown error codes {unknown}")
        return [code for code in ERROR_CODES if code in advice]

    def errors(self) -> str:
        rows = [
            (
                _code(code),
                str(ERROR_CODES[code].exit_code),
                self.guide.error_advice[code],
            )
            for code in self._codes()
        ]
        return _table(("Code", "Exit", "What to do"), rows)

    def error_codes(self) -> str:
        return ", ".join(
            f"{_code(code)} ({ERROR_CODES[code].exit_code})" for code in self._codes()
        )

    def _call(self, name: str, options: Mapping[str, object]) -> Command:
        command = self.tool.get_command(name)
        if command.replaced_by is not None:
            raise ValueError(
                f"The guide runs {command.name!r}, which {command.replaced_by!r} "
                "replaces: name the replacement's program instead"
            )
        self.tool.validate_command(command, options)
        return command

    def python_example(self) -> str:
        name, options = self.guide.example
        command = self._call(name, options)
        arguments = "".join(
            f", {key}={json.dumps(value)}" for key, value in options.items()
        )
        return _code(
            f"{self.tool.package}.run_command({json.dumps(command.name)}{arguments})"
        )

    def cli_example(self) -> str:
        name, options = self.guide.example
        command = self._call(name, options)
        return _code(f"{self.tool.format_command(command, options)} --json")

    def _external_line(self, step: Step) -> str:
        assert step.external is not None
        words = shlex.split(step.external)  # unbalanced quotes are a program error
        if words[0] not in self.guide.external_tools:
            raise ValueError(
                f"The flow step runs {words[0]!r}, an unknown tool: {step.external}"
            )
        return step.external

    def _rendered_step(self, step: Step) -> str:
        if step.external is not None:
            return self._external_line(step)
        assert step.command is not None
        command = self._call(step.command, step.options)
        return self.tool.format_command(command, step.options)

    def flows(self) -> str:
        sections = []
        for number, flow in enumerate(self.guide.flows, start=1):
            lines = [f"### {number}. {flow.title}", flow.intro]
            lines += [
                f"{index}. {_code(self._rendered_step(step))} - {step.note}"
                for index, step in enumerate(flow.steps, start=1)
            ]
            sections.append("\n".join(lines))
        return "\n".join(sections)

    def block_commands(self) -> str:
        lines = []
        for name, options in self.guide.block_commands:
            command = self._call(name, options)
            lines.append(f"{self.tool.format_command(command, options)} --json")
        return "\n".join(["```bash", *lines, "```"])


# --- templates ------------------------------------------------------------------------


def _render(
    tool: Tool, template: str, blocks: Mapping[str, Callable[[], str]]
) -> list[str]:
    """Lines of ``template``, each ending with a newline, with every marker replaced.

    Raises
    ------
    ValueError
        If a marker names an unknown block, a block is used twice or a multi-line
        block stands inside a line (program errors of a template).
    """
    marker = re.compile(rf"<!--\s*{re.escape(tool.name)}:(?P<name>[^\s>]*)\s*-->")
    used: set[str] = set()

    def block(name: str) -> str:
        if name not in blocks:
            raise ValueError(f"Unknown guide block {name!r} in a template")
        if name in used:
            raise ValueError(f"Guide block {name!r} is used twice in a template")
        used.add(name)
        return blocks[name]()

    def inline(match: re.Match[str]) -> str:
        text = block(match["name"])
        if "\n" in text:
            raise ValueError(
                f"Guide block {match['name']!r} has several lines but its marker "
                "stands inside a line of the template"
            )
        return text

    lines: list[str] = []
    for line in template.removesuffix("\n").split("\n"):
        whole = marker.fullmatch(line.strip())
        if whole is not None:
            lines += block(whole["name"]).split("\n")
        else:
            lines.append(marker.sub(inline, line))
    return [f"{line}\n" for line in lines]


def inject_block(tool: Tool, existing: str, block: str) -> str:
    """Return ``existing`` with the tool's block replaced by ``block``.

    The block runs from ``<!-- BEGIN <tool> -->`` to ``<!-- END <tool> -->``
    (:func:`block_markers`); ``block`` carries both markers. A text without the block
    gets it appended after a blank line, so injecting the same block again returns the
    same text (AGI-8.2).

    Parameters
    ----------
    tool : Tool
        The tool whose block it is.
    existing : str
        Current text of the consumer's ``AGENTS.md`` (may be empty).
    block : str
        The block to put in, markers included.

    Returns
    -------
    str
        The new text, ending with a newline.
    """
    begin, end_marker = block_markers(tool.name)
    start = existing.find(begin)
    end = existing.find(end_marker, start) if start >= 0 else -1
    wanted = block.strip("\n")
    if start >= 0 and end >= 0:
        tail = existing[end + len(end_marker) :]
        return existing[:start] + wanted + (tail if tail.strip() else "\n")
    if not existing.strip():
        return wanted + "\n"
    return existing.rstrip("\n") + "\n\n" + wanted + "\n"


def _template(guide: Guide, format: GuideFormat) -> str:
    package, *parts = guide.templates
    resource = files(package).joinpath(*parts, f"{format}.md")
    return resource.read_text(encoding="utf-8")


def agent_guide(tool: Tool, format: GuideFormat) -> str:
    r"""Generate a tool's English guide for AI agents from its command catalog.

    ``format="agents"`` gives ``AGENTS.md`` (at most 200 lines and 16 KiB, DOC-1.7):
    purpose and scope, install, interfaces, the discover-check-run-read workflow, the
    result envelope, the error codes, the command index, typical flows and what not to
    do, as the tool's template arranges them. ``format="llms"`` gives ``llms.txt`` in
    the llmstxt.org layout. ``format="agents-md-block"`` gives the compact block (at
    most 60 lines) between the markers of :func:`block_markers` for the ``AGENTS.md``
    of a repository that uses the tool (see :func:`inject_block`).

    Parameters
    ----------
    tool : Tool
        The tool, with its :class:`Guide`.
    format : {"agents", "llms", "agents-md-block"}
        Guide to generate.

    Returns
    -------
    str
        UTF-8 Markdown with ``"\n"`` line ends, ending with a newline.

    Raises
    ------
    InvalidParameterError
        If ``format`` is not allowed (``details.option`` names it).
    ValueError
        If the tool has no guide, or a template or a flow is inconsistent with the
        catalog (a program error that the tool's tests catch).
    """
    options = tool.validate_command("commands guide", {"format": format})
    guide = cast(GuideFormat, options["format"])
    return "".join(_render(tool, _template(_guide(tool), guide), _Blocks(tool).table()))
