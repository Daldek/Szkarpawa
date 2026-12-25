"""The declaration of a tool built on Szkarpawa: its name, catalog and texts.

A computation tool (Hydrolog, Statystyk, Meteorolog, Oceanolog) declares itself once,
as a module-level :class:`Tool`::

    TOOL = Tool(
        name="statystyk",
        title="Statystyk",
        version=__version__,
        package="statystyk",
        ref="statystyk.tool:TOOL",
        summary="General statistics of a series: ...",
        summary_pl="Statystyka ogólna szeregu: ...",
        groups=("statystyk.catalog.trend", "statystyk.catalog.frequency"),
        notices=FRAMEWORK_NOTICES.extended(OWN_NOTICES),
    )

The framework turns that declaration into every interface (AGI-1.1): the five
functions of AGI-2.1 (:meth:`Tool.run_command` and the others), the command line
(:func:`szkarpawa.cli.main`), the MCP server (:mod:`szkarpawa.mcp`), the REST server
(:mod:`szkarpawa.server`) and the agent guides (:mod:`szkarpawa.guide`). The tool
keeps its own prefix in every name it publishes: ``<tool>-result/1``, ``<tool>_``
MCP tools and operation ids, ``<TOOL>_*`` environment variables, ``[<tool>]`` of
``nogat.toml``; the routes are ``/api/v1/<group>/<verb>`` of its own server.

Groups
------
A group is a module named in :attr:`Tool.groups` that exports ``COMMANDS``, a tuple
of :class:`~szkarpawa.Command` whose names share the first word, or a function
``commands(tool: str)`` that returns them for a tool's name. The framework's own
groups work the second way: ``config`` (``config show``, DEV-18.6) and ``commands``
(``commands list|schema|guide|batch``, AGI-2.4, AGI-3.8). A tool lists them where
they belong in its order (``"szkarpawa.catalog.config"``,
``"szkarpawa.catalog.meta"``); the ones it does not list are appended, ``config``
then ``commands``.
"""

from __future__ import annotations

import contextlib
import importlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from types import ModuleType
from typing import TYPE_CHECKING, Any, Final

from szkarpawa._attribution import Attribution, AttributionFactory, AttributionLike
from szkarpawa._polish import ErrorTexts
from szkarpawa._ranges import RangeTable, TypicalRange
from szkarpawa.catalog.notices import FRAMEWORK_NOTICES, NoticeRegistry
from szkarpawa.catalog.spec import TOOL_NAME, Command

if TYPE_CHECKING:
    import os

    from szkarpawa.catalog.document import Document
    from szkarpawa.catalog.envelope import CommandResult, Notice
    from szkarpawa.catalog.lines import ParsedCommand
    from szkarpawa.guide import Guide
    from szkarpawa.nogat_formulas import FormulaSpec, TierBSpec

__all__ = [
    "CONFIG_GROUP",
    "META_GROUP",
    "Rendered",
    "Renderer",
    "ResultView",
    "Store",
    "Tool",
    "current_tool",
]

CONFIG_GROUP: Final = "szkarpawa.catalog.config"
"""The framework's group ``config``: ``config show`` (DEV-18.6)."""
META_GROUP: Final = "szkarpawa.catalog.meta"
"""The framework's group ``commands``: ``commands list|schema|guide|batch``."""
REQUIRED_COMMANDS: Final = ("commands list", "commands schema", "config show")
"""Commands every catalog has (AGI-2.4, AGI-5.9, DEV-18.6)."""


@dataclass(frozen=True)
class Rendered:
    """A tool's rendering of a result, and whether the title line precedes it.

    Parameters
    ----------
    lines : list of str
        The lines of human text that replace the generic layout of the result.
    title : bool, optional
        ``False`` prints the lines without the title line (``<command>: <summary>``),
        for a result that is a text of its own (a report's markdown); the providers'
        lines, the notices and the written files still follow.
    """

    lines: list[str]
    title: bool = True


Renderer = Callable[[Mapping[str, Any], str], list[str] | Rendered | None]
"""Writes a result document of one schema as lines of human text.

Called with the ``result`` of the envelope and the language (``"pl"`` or ``"en"``); the
CLI prints the lines instead of its generic layout (:attr:`Tool.renderers`), after the
title line unless the renderer returns :class:`Rendered` with ``title=False``. ``None``
keeps the generic layout for this result (one whose inputs it needs).
"""

ResultView = Callable[[Mapping[str, Any], str], Mapping[str, Any]]
"""Turns a result into what the generic layout of the command line shows.

Called with the ``result`` of the envelope without its ``schema`` and ``files`` and the
language; the generic layout walks its return instead (:attr:`Tool.result_view`). The
JSON output is not affected.
"""


@dataclass(frozen=True, kw_only=True)
class Store:
    """The versioned store of a tool (Nogat DEV §19).

    Its root is the setting ``root``: the option ``--root``, ``<TOOL>_ROOT``,
    ``[<tool>] root`` of ``nogat.toml``, then ``<data_dir>/<directory>`` (DEV-19.2);
    :func:`~szkarpawa.resolve_setting` gives it with its source, and ``config show``
    reports it (DEV-18.6).

    Parameters
    ----------
    directory : str
        The store's fixed name under ``data_dir`` (``"koga"``).
    marker : str
        The file that marks a store's root (``"koga-store.json"``, DEV-19.12).
    """

    directory: str
    marker: str


@dataclass(frozen=True, kw_only=True, eq=False)
class Tool:
    """A tool built on Szkarpawa: its names, its catalog and its texts.

    Parameters
    ----------
    name : str
        Lower-case name, ``[a-z][a-z0-9]*`` (``"hydrolog"``): the program, the prefix
        of every ``operation_id`` and document schema, ``<TOOL>_`` of its
        environment variables and ``[<tool>]`` of ``nogat.toml``.
    title : str
        The name as people read it (``"Hydrolog"``).
    version : str
        Version of the tool's package (``version`` of every document).
    package : str
        Import name of the tool's package (``"hydrolog"``): the logger the command
        line prints to standard error.
    ref : str
        Where the declaration is imported from, ``"<module>:<attribute>"``
        (``"hydrolog.tool:TOOL"``): the REST server's worker processes import it.
    summary, summary_pl : str
        One sentence of what the tool does (English, Polish): the top of the help, of
        the MCP instructions and of OpenAPI.
    groups : tuple of str
        The tool's group modules, in presentation order (see the module).
    notices : NoticeRegistry, optional
        Every notice code the tool emits; :data:`~szkarpawa.FRAMEWORK_NOTICES`
        extended with the tool's own.
    option_labels : Mapping of str to tuple of str, optional
        The names of the options for a person, English and Polish, a few words each:
        ``label`` and ``i18n.pl.label`` of the catalog (AGI-2.3), which a form shows in
        place of the option's name. The key is an option's name
        (``"length_km": ("Length", "Długość")``), or a command and an option whose
        name means something else there (``"stats baseflow alpha"``). The framework
        labels the options of its own commands; an option without a label has none in
        the catalog.
    ranges : tuple of TypicalRange, optional
        The tool's table of typical ranges, which :class:`~szkarpawa.RangeCheck`
        declarations name.
    formula_modules : tuple of str, optional
        The modules whose ``SPECS`` (and ``TIER_B``) declare the tool's formulas
        (Nogat CMP-2.1).
    attribution : AttributionFactory, optional
        Builds the provider lines of a product from the lines an input or option
        carries (``from_lines``); by default :meth:`Attribution.from_lines`, which
        keeps them verbatim. A tool that orders its providers' lines (DEV-20.4)
        gives its own type's.
    served_lines : AttributionLike or None, optional
        The lines of the providers whose data the tool's server fetches itself, for
        ``attribution`` and ``terms_notice`` of ``nogat-server/1``.
    removed_in : str or None, optional
        The version of the tool that removes the deprecated names of its commands and
        options, named by the notice ``deprecated``; ``None`` names none.
    credentials : tuple of str, optional
        The tool's credentials beside its server's keys, by name (``"CDSAPI_KEY"``,
        never the variable ``CDSAPI_KEY_FILE``): :func:`~szkarpawa.credential` reads
        each from its key file and ``config show`` reports where it comes from.
    port : int or None, optional
        The default port of the tool's server, the one Nogat's registry gives it
        (HUB-2.10): the default of its setting ``port``. A tool without one has no
        default: ``<tool> server`` then needs ``--port`` or the setting.
    store : Store or None, optional
        The tool's versioned store; ``None``, the default, for a tool that keeps none.
    error_texts_pl : Mapping, optional
        Polish wordings of the tool's own errors for a person at the command line, by
        ``details.reason``: a sequence of ``(message, hint)`` whose ``{fields}`` are
        the keys of ``details``, the first that finds them all taken. The framework
        words its own reasons (:mod:`szkarpawa._polish`); an error without a wording
        keeps its English text.
    guide : Guide or None, optional
        The templates and texts of the agent guides (``commands guide``).
    renderers : Mapping of str to Renderer, optional
        Human renderings of result documents by their schema, for the command line.
    interval_estimates : tuple of str, optional
        Fields of a result whose bounds its ``intervals`` hold (``"quantiles"``), in
        the order they are looked for: the command line shows the bounds of the
        first level beside the first of them present (see
        :mod:`szkarpawa.cli.render`). Empty, the default, shows ``intervals`` as any
        field.
    result_view : ResultView or None, optional
        What the generic layout of the command line shows of a result (a nested
        document as one line); ``None`` shows the result itself.
    mcp_instructions : str, optional
        English paragraphs of the MCP server's instructions that only the tool can
        say (its provenance, its inputs); within the budget of DOC-1.7 with the rest.
    batch_refused : tuple of str, optional
        Commands that ``commands batch`` never runs, besides itself.
    public_modules : tuple of str, optional
        The submodules of :attr:`package` that the tool names public beside its top
        level (Nogat AGI-7.1), each with an ``__all__`` of its own
        (``"demo.testing"``): ``library.json`` lists them and the contract suite
        imports their names.

    Raises
    ------
    ValueError
        If ``name`` is not a tool's name, ``ref`` is not ``"<module>:<attribute>"``, an
        entry of ``credentials`` names a file's variable, ``port`` is no whole number
        from 1 to 65535 or a label of ``option_labels`` is no pair of texts.

    Examples
    --------
    >>> from szkarpawa import Tool
    >>> tool = Tool(
    ...     name="toy", title="Toy", version="1.0.0", package="toy", ref="toy:TOOL",
    ...     summary="A toy.", summary_pl="Zabawka.", groups=(),
    ... )
    >>> [command.name for command in tool.commands()]
    ['config show', 'commands batch', 'commands guide', 'commands list', 'commands schema']
    """  # noqa: E501

    name: str
    title: str
    version: str
    package: str
    ref: str
    summary: str
    summary_pl: str
    groups: tuple[str, ...]
    notices: NoticeRegistry = field(default_factory=lambda: FRAMEWORK_NOTICES)
    option_labels: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    ranges: tuple[TypicalRange, ...] = ()
    formula_modules: tuple[str, ...] = ()
    attribution: AttributionFactory = Attribution.from_lines
    served_lines: AttributionLike | None = None
    removed_in: str | None = None
    credentials: tuple[str, ...] = ()
    port: int | None = None
    store: Store | None = None
    error_texts_pl: ErrorTexts = field(default_factory=dict)
    guide: Guide | None = None
    renderers: Mapping[str, Renderer] = field(default_factory=dict)
    interval_estimates: tuple[str, ...] = ()
    result_view: ResultView | None = None
    mcp_instructions: str = ""
    batch_refused: tuple[str, ...] = ()
    public_modules: tuple[str, ...] = ()
    _cache: dict[str, Any] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        """Check the names of the declaration."""
        if not isinstance(self.name, str) or not TOOL_NAME.fullmatch(self.name):
            raise ValueError(f"Tool name {self.name!r} must match [a-z][a-z0-9]*")
        module, _, attribute = str(self.ref).partition(":")
        if not module or not attribute.isidentifier():
            raise ValueError(f"Tool ref {self.ref!r} must be '<module>:<attribute>'")
        if not isinstance(self.groups, tuple):
            raise ValueError("Tool groups must be a tuple of module names")
        for credential in self.credentials:
            if credential.endswith("_FILE"):
                raise ValueError(
                    f"Tool credentials name the credential, not the variable of its "
                    f"file: {credential.removesuffix('_FILE')!r}, not {credential!r}"
                )
        for key, label in self.option_labels.items():
            if len(label) != 2 or not all(
                isinstance(text, str) and text.strip() for text in label
            ):
                raise ValueError(
                    f"The label of {key!r} must be two texts, English and Polish"
                )
        if self.port is not None and (
            type(self.port) is not int or not 1 <= self.port <= 65_535
        ):
            raise ValueError(
                f"Tool port {self.port!r} must be a whole number from 1 to 65535"
            )

    # --- names --------------------------------------------------------------------

    @property
    def env_prefix(self) -> str:
        """str: prefix of the tool's environment variables (``"HYDROLOG_"``)."""
        return f"{self.name.upper()}_"

    def env(self, key: str) -> str:
        """Return the tool's environment variable of a key (``HYDROLOG_LANG``).

        Parameters
        ----------
        key : str
            The key in lower or upper case (``"lang"``).

        Returns
        -------
        str
            ``<TOOL>_<KEY>`` (DEV-18.3).
        """
        return f"{self.env_prefix}{key.upper()}"

    def schema(self, kind: str) -> str:
        """Return the id of one of the tool's documents: ``<tool>-<kind>/1``.

        Parameters
        ----------
        kind : str
            The kind (``"result"``, ``"plan"``, ``"command-list"``).

        Returns
        -------
        str
            The schema id (AGI-4.1).
        """
        return f"{self.name}-{kind}/1"

    # --- catalog ------------------------------------------------------------------

    def commands(self) -> tuple[Command, ...]:
        """Return the catalog: every command, by group, then by name.

        The groups are read once, at the first call (see the module for the order).
        The commands that another program's command replaces
        (:attr:`~szkarpawa.Command.replaced_by`) are among them: they run, but the
        listings name only :meth:`listed_commands`.

        Returns
        -------
        tuple of Command
            The commands.

        Raises
        ------
        ValueError
            If a group is malformed (``collect_commands``), a command's prefix is not
            the tool's name, a typical range a command checks is not in
            :attr:`ranges`, a key of :attr:`option_labels` is no option of the
            catalog, or a command of :data:`REQUIRED_COMMANDS` is missing.
        """
        cached = self._cache.get("commands")
        if cached is None:
            cached = self._collect()
            self._cache["commands"] = cached
        return cached

    def listed_commands(self) -> tuple[Command, ...]:
        """Return the commands that every listing names: the catalog but the replaced.

        A command that another program's command replaces
        (:attr:`~szkarpawa.Command.replaced_by`, Nogat ECO-108) still runs by its name,
        its ``operation_id`` and its route, but ``commands list``, ``commands schema``
        of the catalog, the help of the command line, the MCP tool list, OpenAPI,
        ``nogat-server/1`` and the agent guides leave it out.

        Returns
        -------
        tuple of Command
            The commands of :meth:`commands` without ``replaced_by``, in its order.
        """
        cached = self._cache.get("listed")
        if cached is None:
            cached = tuple(c for c in self.commands() if c.replaced_by is None)
            self._cache["listed"] = cached
        return cached

    def option_label(self, command: str, option: str) -> tuple[str, str] | None:
        """Return the label of an option, English and Polish (AGI-2.3).

        Parameters
        ----------
        command : str
            The command's name.
        option : str
            The option's name.

        Returns
        -------
        tuple of str or None
            Of :attr:`option_labels`, or of the framework for an option it shares; the
            label for the command first. ``None`` for an option without one.
        """
        from szkarpawa.catalog.options import OPTION_LABELS

        for key in (f"{command} {option}", option):
            for labels in (self.option_labels, OPTION_LABELS):
                if key in labels:
                    return labels[key]
        return None

    def _collect(self) -> tuple[Command, ...]:
        from szkarpawa.catalog.groups import collect_commands

        modules = list(self.groups)
        for framework in (CONFIG_GROUP, META_GROUP):
            if framework not in modules:
                modules.append(framework)
        commands = collect_commands(modules, tool=self.name)
        table = self.range_table
        for command in commands:
            for check in command.typical_ranges:
                if (check.method, check.parameter) not in table:
                    raise ValueError(
                        f"Command {command.name!r}: no typical range "
                        f"{check.method}.{check.parameter} in the tool's table"
                    )
        known = {
            key
            for command in commands
            for option in command.options
            for key in (option.name, f"{command.name} {option.name}")
        }
        strange = sorted(set(self.option_labels) - known)
        if strange:
            raise ValueError(f"Tool {self.name!r}: labels of no option: {strange}")
        names = {command.name for command in commands}
        missing = [name for name in REQUIRED_COMMANDS if name not in names]
        if missing:
            raise ValueError(f"Tool {self.name!r}: the catalog lacks {missing}")
        return commands

    @property
    def range_table(self) -> RangeTable:
        """RangeTable: :attr:`ranges` read by ``(method, parameter)``."""
        table = self._cache.get("ranges")
        if table is None:
            table = RangeTable(self.ranges)
            self._cache["ranges"] = table
        return table

    def typical_range(self, method: str, parameter: str) -> TypicalRange:
        """Return a typical range of the tool's table.

        Parameters
        ----------
        method, parameter : str
            The key of the range.

        Returns
        -------
        TypicalRange
            The range.

        Raises
        ------
        KeyError
            If the table has no such range.
        """
        return self.range_table[method, parameter]

    def get_command(self, name_or_operation_id: str) -> Command:
        """Find a command by name or ``operation_id`` (a former or a replaced one too).

        Parameters
        ----------
        name_or_operation_id : str
            ``"tc kirpich"`` or ``"hydrolog_tc_kirpich"``.

        Returns
        -------
        Command
            The declaration.

        Raises
        ------
        InvalidParameterError
            If no command has this name (``details.reason`` ``unknown_command``);
            ``details.suggestions`` lists similar names.
        """
        from szkarpawa.catalog.dispatch import get_command

        return get_command(self, name_or_operation_id)

    def list_commands(
        self, *, limit: int | None = None, cursor: str | None = None
    ) -> Document:
        """List the catalog as a ``<tool>-command-list/1`` document (AGI-2.1).

        It lists :meth:`listed_commands`: a replaced command is left out.

        Parameters
        ----------
        limit : int, optional
            Commands per page; ``None`` (default) lists all.
        cursor : str, optional
            ``page.next_cursor`` of the previous page.

        Returns
        -------
        Document
            The command list.
        """
        from szkarpawa.catalog.dispatch import list_commands

        return list_commands(self, limit=limit, cursor=cursor)

    def command_schema(self, command: str | Command) -> Document:
        """Describe one command as a ``<tool>-commands/1`` document (AGI-2.1).

        Parameters
        ----------
        command : str or Command
            Command name, ``operation_id`` or declaration.

        Returns
        -------
        Document
            The catalog document holding that one command.
        """
        from szkarpawa.catalog.dispatch import command_schema

        return command_schema(self, command)

    def validate_command(
        self, command: str | Command, options: Mapping[str, object] | None = None
    ) -> dict[str, Any]:
        """Validate options against a command and fill the defaults (AGI-2.1).

        Parameters
        ----------
        command : str or Command
            Command name, ``operation_id`` or declaration.
        options : Mapping, optional
            Option values by name (JSON-native).

        Returns
        -------
        dict
            The normalized options in catalog order, with defaults.
        """
        from szkarpawa.catalog.dispatch import validate_command

        return validate_command(self, command, options)

    def check_command(
        self,
        command: str | Command,
        options: Mapping[str, object] | None = None,
        *,
        allowed_dirs: Sequence[str | os.PathLike[str]] | None = None,
    ) -> CommandResult:
        """Plan a writing command without effects (AGI-2.1).

        Parameters
        ----------
        command : str or Command
            Command name, ``operation_id`` or declaration.
        options : Mapping, optional
            Option values by name; ``check`` is added.
        allowed_dirs : sequence of path, optional
            As in :meth:`run_command`.

        Returns
        -------
        CommandResult
            The envelope of the plan (``<tool>-plan/1``).
        """
        from szkarpawa.catalog.dispatch import check_command

        return check_command(self, command, options, allowed_dirs=allowed_dirs)

    def run_command(
        self,
        command: str | Command,
        options: Mapping[str, object] | None = None,
        *,
        allowed_dirs: Sequence[str | os.PathLike[str]] | None = None,
    ) -> CommandResult:
        """Validate and run a command; return its ``<tool>-result/1`` envelope.

        Parameters
        ----------
        command : str or Command
            Command name, ``operation_id`` or declaration.
        options : Mapping, optional
            Option values by name (JSON-native).
        allowed_dirs : sequence of path, optional
            Directories every path option must stay inside; ``None`` allows any.

        Returns
        -------
        CommandResult
            The envelope.
        """
        from szkarpawa.catalog.dispatch import run_command

        return run_command(self, command, options, allowed_dirs=allowed_dirs)

    def format_command(
        self,
        command: str | Command,
        options: Mapping[str, object] | None = None,
        *,
        run: Mapping[str, object] | None = None,
    ) -> str:
        """Write a call as the tool's canonical command line (AGI-2.1).

        Parameters
        ----------
        command : str or Command
            Command name, ``operation_id`` or declaration.
        options : Mapping, optional
            Option values by name.
        run : Mapping, optional
            Run flags (``json``, ``lang``, ``verbose``, ``quiet``).

        Returns
        -------
        str
            ``<tool> <group> <verb> --option value ...``.
        """
        from szkarpawa.catalog.lines import format_command

        return format_command(self, command, options, run=run)

    def parse_command(self, line: str | Sequence[str]) -> ParsedCommand:
        """Read one of the tool's command lines (AGI-2.1).

        Parameters
        ----------
        line : str or sequence of str
            A line of the tool's program, or its words.

        Returns
        -------
        ParsedCommand
            The command, its options and its run flags.
        """
        from szkarpawa.catalog.lines import parse_command

        return parse_command(self, line)

    def notice(self, code: str, /, **details: Any) -> Notice:
        """Build a notice of one of the tool's codes (:attr:`notices`).

        Parameters
        ----------
        code : str
            A code of the registry that is not ``own_text``.
        **details : Any
            Exactly the detail keys of the code.

        Returns
        -------
        Notice
            The notice.
        """
        return self.notices.notice(code, **details)

    # --- formulas -----------------------------------------------------------------

    def formula_specs(self) -> tuple[FormulaSpec, ...]:
        """Return the spec of every Tier A formula of the tool (CMP-2.1).

        Returns
        -------
        tuple of FormulaSpec
            In the order of :attr:`formula_modules`.
        """
        from szkarpawa._formulas import specs

        return specs(self.formula_modules)

    def tier_b(self) -> tuple[TierBSpec, ...]:
        """Return the Tier B formulas of the tool (CMP-2.2).

        Returns
        -------
        tuple of TierBSpec
            In the order of :attr:`formula_modules`.
        """
        from szkarpawa._formulas import tier_b

        return tier_b(self.formula_modules)


def load_tool(ref: str) -> Tool:
    """Import a tool's declaration from its ``"<module>:<attribute>"``.

    Parameters
    ----------
    ref : str
        :attr:`Tool.ref` (``"hydrolog.tool:TOOL"``).

    Returns
    -------
    Tool
        The declaration.

    Raises
    ------
    TypeError
        If the attribute is not a :class:`Tool`.
    ImportError, AttributeError
        If the module or the attribute does not exist.
    """
    module_name, _, attribute = ref.partition(":")
    module: ModuleType = importlib.import_module(module_name)
    found = getattr(module, attribute)
    if not isinstance(found, Tool):
        raise TypeError(f"{ref} is not a Tool but {type(found).__name__}")
    return found


_CURRENT: ContextVar[Tool | None] = ContextVar("szkarpawa_tool", default=None)


def current_tool() -> Tool | None:
    """Return the tool whose command is running, ``None`` outside a run.

    :meth:`Tool.run_command` sets it for the time of the operation, so the framework's
    own operations (``commands list``, ``config show``...) know whose catalog to read.

    Returns
    -------
    Tool or None
        The tool of the innermost running command.
    """
    return _CURRENT.get()


@contextlib.contextmanager
def running(tool: Tool) -> Iterator[Tool]:
    """Make ``tool`` the :func:`current_tool` inside the block.

    Parameters
    ----------
    tool : Tool
        The tool whose command runs.

    Yields
    ------
    Tool
        The same tool.
    """
    token = _CURRENT.set(tool)
    try:
        yield tool
    finally:
        _CURRENT.reset(token)
