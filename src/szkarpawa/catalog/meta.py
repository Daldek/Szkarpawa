"""Group ``commands``: a tool's catalog describing itself (AGI-2.4, AGI-3.8).

``commands list`` gives the names and summaries of all commands, ``commands schema``
the ``<tool>-commands/1`` description of one command or a page of the whole catalog,
``commands guide`` the guide for AI agents generated from the catalog
(:mod:`szkarpawa.guide`; with ``output`` it also writes the file, which is how a
tool's ``AGENTS.md`` and ``llms.txt`` are made), and ``commands batch`` runs catalog
calls, of a JSON Lines file or given inline, in one process.

The group is the framework's: :func:`commands` returns its declarations for a tool's
name, and its operations read the catalog of the running tool
(:func:`~szkarpawa.current_tool`).
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NoReturn

from szkarpawa import _progress
from szkarpawa._atomic import atomic_output
from szkarpawa._inputs import read_json_lines
from szkarpawa._outputs import (
    conflict_error,
    plan_output,
    plan_outputs,
    refuse_input_as_output,
)
from szkarpawa._remote import current_client
from szkarpawa._serialization import JsonResultMixin
from szkarpawa.catalog.dispatch import (
    call_allowed_dirs,
    get_command,
    replaced_notice,
    resolve_command,
    run_command,
)
from szkarpawa.catalog.document import (
    catalog_document,
    command_list,
    paginate,
)
from szkarpawa.catalog.envelope import Item, OperationOutput
from szkarpawa.catalog.options import CHECK, FORCE
from szkarpawa.catalog.spec import Command, Option, operation_id_of
from szkarpawa.exceptions import InvalidParameterError, OutputError, error_document
from szkarpawa.guide import GUIDE_FORMATS, GuideFormat, agent_guide, inject_block

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "BATCH_REFUSED",
    "PAGE_MAX_CHARS",
    "BatchFailure",
    "BatchResult",
    "GuideDocument",
    "commands",
    "commands_batch",
    "commands_guide",
    "commands_list",
    "commands_schema",
]

_LOG = logging.getLogger(__name__)

_LIMIT = "Number of commands on one page."
_LIMIT_PL = "Liczba poleceń na jednej stronie."
_CURSOR = (
    "The `page.next_cursor` of the previous page, unchanged; omitted for the first "
    "page."
)
_CURSOR_PL = (
    "`page.next_cursor` poprzedniej strony, bez zmian; pominięty dla pierwszej strony."
)
PAGE_MAX_CHARS: Final = 20_000
"""The longest page of ``commands schema`` in characters (DOC-1.7)."""
_ENVELOPE_CHARS: Final = 1_000
"""What a page leaves for the envelope around its commands."""
_EXAMPLE_CALLS: Final = (
    {"command": "commands list", "options": {"limit": 1}},
    {"command": "config show", "options": {}},
)

BATCH_REFUSED: Final = frozenset({"commands batch"})
"""Commands that a batch never runs: itself (a tool adds ``Tool.batch_refused``).

A batch also refuses a call that would go online or write a file (an output option
given, :func:`_refusal`): its plan is then the one file it writes and its effects those
of its catalog entry (offline, one ``output``).
"""


def commands(tool: str) -> tuple[Command, ...]:
    """Return the group ``commands`` of a tool: list, schema, guide and batch.

    Parameters
    ----------
    tool : str
        Name of the tool, the prefix of the commands' ``operation_id`` and schemas.

    Returns
    -------
    tuple of Command
        The four commands.
    """
    return (
        Command(
            name="commands batch",
            operation_id=operation_id_of(tool, "commands batch"),
            long=True,
            rest_key=True,
            summary="Run catalog calls (a JSON Lines file or inline) in one process.",
            summary_pl=(
                "Uruchom wywołania katalogu (plik JSON Lines albo podane wprost) w "
                "jednym procesie."
            ),
            description=(
                'Runs each call, {"command": ..., "options": {...}}, of `input_file` '
                "or `calls` in one process; result i is the envelope of call i or its "
                "error document, as `--json` prints them: line i of `output`, or "
                "item i of `results` without `output`. A failed call does not stop "
                "the rest."
            ),
            description_pl=(
                'Uruchamia każde wywołanie, {"command": ..., "options": {...}}, z '
                "`input_file` albo `calls` w jednym procesie; wynik i to koperta "
                "wywołania i albo dokument jego błędu, tak jak drukuje je `--json`: "
                "wiersz i `output` albo, bez `output`, element i `results`. Nieudane "
                "wywołanie nie zatrzymuje pozostałych."
            ),
            function="szkarpawa.catalog.meta.commands_batch",
            options=(
                Option(
                    name="input_file",
                    type="path",
                    description=(
                        'The calls: a UTF-8 JSON Lines file, one {"command": "<name '
                        'or operation_id>", "options": {...}} per line, no blank '
                        "lines. Relative paths in the options are taken from its "
                        "directory."
                    ),
                    description_pl=(
                        'Wywołania: plik JSON Lines w UTF-8, jedno {"command": '
                        '"<nazwa albo operation_id>", "options": {...}} w wierszu, '
                        "bez pustych wierszy. Ścieżki względne w opcjach liczą się od "
                        "jego katalogu."
                    ),
                    path_role="input",
                ),
                Option(
                    name="calls",
                    type="object_list",
                    description=(
                        "The calls inline instead of `input_file`: a list of what its "
                        'lines hold, {"command": "<name or operation_id>", "options": '
                        "{...}}. Relative paths in the options are taken from the "
                        "working directory."
                    ),
                    description_pl=(
                        "Wywołania podane wprost zamiast `input_file`: lista tego, co "
                        'zawierają jego wiersze, {"command": "<nazwa albo '
                        'operation_id>", "options": {...}}. Ścieżki względne w '
                        "opcjach liczą się od katalogu roboczego."
                    ),
                ),
                Option(
                    name="output",
                    type="path",
                    description=(
                        "JSON Lines file of the results, line i for call i, written "
                        "when the last call is done; missing directories are "
                        "created. An existing file is replaced only with `force`. "
                        "Without it nothing is written and the result carries "
                        "`results`."
                    ),
                    description_pl=(
                        "Plik JSON Lines z wynikami, wiersz i dla wywołania i, "
                        "zapisywany po ostatnim wywołaniu; brakujące katalogi są "
                        "tworzone. Istniejący plik jest zastępowany tylko z `force`. "
                        "Bez niego nic nie jest zapisywane, a wynik zawiera "
                        "`results`."
                    ),
                    path_role="output",
                ),
                FORCE,
                CHECK,
            ),
            one_of=(("input_file",), ("calls",)),
            examples=(
                {"calls": list(_EXAMPLE_CALLS)},
                {
                    "calls": list(_EXAMPLE_CALLS),
                    "output": "results.jsonl",
                    "check": True,
                },
            ),
            result_schema=f"{tool}-commands-batch/1",
            computation_version=3,
            cardinality="bounded",
            rules=(
                "Read `status`: `partial` or `failed` lists the failed calls in "
                "`items`.",
                "Paths of a line are relative to `input_file`; the path policy "
                "applies.",
                "A call that writes a file or goes online is refused (`not_in_batch`).",
                "Run with `check` before writing a file.",
            ),
            rules_pl=(
                "Czytaj `status`: `partial` albo `failed` wskazuje nieudane "
                "wywołania w `items`.",
                "Ścieżki wiersza są względne do `input_file`; obowiązuje polityka "
                "ścieżek.",
                "Wywołanie, które zapisuje plik albo korzysta z sieci, jest odrzucane "
                "(`not_in_batch`).",
                "Przed zapisem pliku uruchom z `check`.",
            ),
            errors=(
                "validation_error",
                "not_found",
                "data_error",
                "forbidden",
                "io_error",
                "conflict",
            ),
            example_results=(
                {"n_calls": 2, "n_ok": 2, "n_failed": 0, "failed": []},
                {"targets": [{"option": "output", "action": "write"}]},
            ),
        ),
        Command(
            name="commands list",
            operation_id=operation_id_of(tool, "commands list"),
            summary="List the catalog commands: name, operation id and summary.",
            summary_pl="Wymień polecenia katalogu: nazwa, operation_id i opis.",
            description=(
                "Lists every command of the tool with name, `operation_id`, summary, "
                "MCP families, whether it is read-only and its computation version. "
                "Use it first to find a command; use `commands schema` for the "
                "options of one command and `commands guide` for the whole guide."
            ),
            description_pl=(
                "Wymienia polecenia narzędzia: nazwę, `operation_id`, opis, rodziny "
                "narzędzi MCP, informację, czy polecenie tylko czyta, i jego wersję "
                "obliczeń. Użyj go najpierw, by znaleźć polecenie; opcje jednego "
                "polecenia daje `commands schema`, cały przewodnik `commands guide`."
            ),
            function="szkarpawa.catalog.meta.commands_list",
            options=(
                Option(
                    name="limit",
                    type="integer",
                    description=_LIMIT,
                    description_pl=_LIMIT_PL,
                    default=100,
                    minimum=1,
                    maximum=500,
                ),
                Option(
                    name="cursor",
                    type="string",
                    description=_CURSOR,
                    description_pl=_CURSOR_PL,
                ),
            ),
            examples=({}, {"limit": 5}),
            result_schema=f"{tool}-command-list/1",
            cardinality="bounded",
            rules=(
                "Call it first to pick a command.",
                "Then call `commands schema` with `command` for its options.",
                "Follow `page.next_cursor` while `page.truncated` is true.",
            ),
            rules_pl=(
                "Wywołaj je najpierw, by wybrać polecenie.",
                "Potem wywołaj `commands schema` z `command`, by poznać opcje.",
                "Idź za `page.next_cursor`, dopóki `page.truncated` jest prawdą.",
            ),
            errors=("validation_error",),
            core=True,
            example_results=({"tool": tool}, {"tool": tool}),
        ),
        Command(
            name="commands schema",
            operation_id=operation_id_of(tool, "commands schema"),
            summary=(
                "Return options, result and rules of one command or a catalog page."
            ),
            summary_pl=(
                "Zwróć opcje, wynik i zasady jednego polecenia albo strony katalogu."
            ),
            description=(
                f"Returns the `{tool}-commands/1` document: options with types, "
                "units, bounds and enum meanings, result schema, computation version, "
                "effects, rules, examples and errors. Give `command` for one command, "
                "with the typical ranges it checks (`typical_ranges`); without it the "
                "catalog is paged (`limit`, `cursor`). Not for choosing a command: "
                "use `commands list`."
            ),
            description_pl=(
                f"Zwraca dokument `{tool}-commands/1`: opcje z typami, jednostkami, "
                "zakresami i znaczeniami wartości, schemat wyniku, wersję obliczeń, "
                "skutki, zasady, przykłady i błędy. Z `command` dotyczy jednego "
                "polecenia i podaje sprawdzane przez nie zakresy typowe "
                "(`typical_ranges`); bez `command` katalog jest podzielony na strony "
                "(`limit`, `cursor`). Do wyboru polecenia służy `commands list`."
            ),
            function="szkarpawa.catalog.meta.commands_schema",
            options=(
                Option(
                    name="command",
                    type="string",
                    description=(
                        "Command name (`commands list`) or its operation_id "
                        f"(`{operation_id_of(tool, 'commands list')}`); omitted: a "
                        "page of the whole catalog."
                    ),
                    description_pl=(
                        "Nazwa polecenia (`commands list`) albo jego operation_id "
                        f"(`{operation_id_of(tool, 'commands list')}`); pominięta: "
                        "strona całego katalogu."
                    ),
                ),
                Option(
                    name="limit",
                    type="integer",
                    description=(
                        "Most commands on one page; a page also ends before "
                        f"{PAGE_MAX_CHARS:,} characters."
                    ),
                    description_pl=(
                        "Najwięcej poleceń na jednej stronie; strona kończy się też "
                        f"przed {PAGE_MAX_CHARS // 1000} tys. znaków."
                    ),
                    default=5,
                    minimum=1,
                    maximum=50,
                ),
                Option(
                    name="cursor",
                    type="string",
                    description=_CURSOR,
                    description_pl=_CURSOR_PL,
                ),
            ),
            examples=({"command": "commands list"}, {"command": "config show"}),
            result_schema=f"{tool}-commands/1",
            cardinality="bounded",
            computation_version=4,
            rules=(
                "Give `command` to get one command instead of a page of the catalog.",
                "Take option names, units, bounds and enum meanings from `options`.",
            ),
            rules_pl=(
                "Podaj `command`, by dostać jedno polecenie zamiast strony katalogu.",
                "Nazwy opcji, jednostki, zakresy i znaczenia wartości czytaj z "
                "`options`.",
            ),
            errors=("validation_error",),
            core=True,
            example_results=({"tool": tool}, {"tool": tool}),
        ),
        Command(
            name="commands guide",
            operation_id=operation_id_of(tool, "commands guide"),
            summary=(
                "Render the agent guide (AGENTS.md, llms.txt, block) from the catalog."
            ),
            summary_pl=(
                "Wygeneruj z katalogu przewodnik (AGENTS.md, llms.txt, blok) dla "
                "agentów."
            ),
            description=(
                "Renders the English agent guide from the catalog: `agents` is "
                "AGENTS.md, `llms` llms.txt, `agents-md-block` the compact block that "
                "`inject` puts into a consumer's AGENTS.md. `output` or `inject` write "
                "a file; not for the options of one command: use `commands schema`."
            ),
            description_pl=(
                "Generuje z katalogu angielski przewodnik dla agentów: `agents` to "
                "AGENTS.md, `llms` to llms.txt, `agents-md-block` to zwarty blok, "
                "który `inject` wstawia do AGENTS.md projektu korzystającego. "
                "`output` lub `inject` zapisują plik; opcje jednego polecenia daje "
                "`commands schema`."
            ),
            function="szkarpawa.catalog.meta.commands_guide",
            options=(
                Option(
                    name="format",
                    type="choice",
                    description="Kind of guide.",
                    description_pl="Rodzaj przewodnika.",
                    choices=("agents", "llms", "agents-md-block"),
                    meanings={
                        "agents": "Full AGENTS.md: rules, interfaces, index, flows.",
                        "llms": (
                            "Concise llms.txt: a link list in the llms.txt format."
                        ),
                        "agents-md-block": (
                            "Compact block between BEGIN/END markers for a "
                            "consumer's AGENTS.md."
                        ),
                    },
                    meanings_pl={
                        "agents": (
                            "Pełny AGENTS.md: zasady, interfejsy, indeks, przepływy."
                        ),
                        "llms": (
                            "Zwięzły llms.txt: lista odnośników w formacie llms.txt."
                        ),
                        "agents-md-block": (
                            "Zwarty blok między znacznikami BEGIN/END do AGENTS.md "
                            "projektu korzystającego."
                        ),
                    },
                    default="agents",
                ),
                Option(
                    name="output",
                    type="path",
                    description=(
                        "File to write the guide to; missing directories are "
                        "created. An existing file is replaced only with `force`."
                    ),
                    description_pl=(
                        "Plik, do którego zapisać przewodnik; brakujące katalogi są "
                        "tworzone. Istniejący plik jest zastępowany tylko z `force`."
                    ),
                    path_role="output",
                ),
                Option(
                    name="inject",
                    type="path",
                    description=(
                        "AGENTS.md of a consumer repository: its block between "
                        f"`<!-- BEGIN {tool} -->` and `<!-- END {tool} -->` is "
                        "replaced, or appended when missing. Only with "
                        "`format=agents-md-block`; repeating the call changes "
                        "nothing."
                    ),
                    description_pl=(
                        "AGENTS.md projektu korzystającego: jego blok między "
                        f"`<!-- BEGIN {tool} -->` a `<!-- END {tool} -->` jest "
                        "zastępowany albo dopisywany. Tylko z "
                        "`format=agents-md-block`; powtórzenie wywołania niczego nie "
                        "zmienia."
                    ),
                    path_role="output",
                ),
                FORCE,
                CHECK,
            ),
            examples=({"format": "llms"}, {"format": "agents-md-block"}),
            result_schema=f"{tool}-guide/1",
            cardinality="bounded",
            rules=(
                "Fetch the guide once per session; `agents` is large.",
                "Use `format=llms` for a short overview.",
                "Run with `check` before writing a file.",
            ),
            rules_pl=(
                "Pobierz przewodnik raz na sesję; `agents` jest duży.",
                "Dla krótkiego przeglądu użyj `format=llms`.",
                "Przed zapisem pliku uruchom z `check`.",
            ),
            errors=(
                "validation_error",
                "forbidden",
                "io_error",
                "conflict",
            ),
            example_results=({"format": "llms"}, {"format": "agents-md-block"}),
        ),
    )


def _tool() -> Tool:
    """Return the tool whose command runs; the framework's commands need one."""
    from szkarpawa.tool import current_tool

    tool = current_tool()
    if tool is None:
        raise RuntimeError("the commands of the group 'commands' run as a tool's")
    return tool


def _refusal(tool: Tool, command: Command, options: dict[str, Any]) -> str | None:
    """Return why a batch does not run this call, or ``None`` when it does."""
    if command.name in BATCH_REFUSED or command.name in tool.batch_refused:
        return "a batch does not run it"
    if command.network:
        return "it uses the network and a batch runs offline"
    written = [
        name
        for option in command.options
        if option.writes
        for name in option.names
        if options.get(name) not in (None, "")
    ]
    if written:
        return (
            f"it would write a file ({', '.join(written)}) and a batch writes only "
            "its output"
        )
    return None


def commands_list(*, limit: int = 100, cursor: str | None = None) -> OperationOutput:
    """List the catalog commands of the running tool (``commands list``).

    Parameters
    ----------
    limit : int, optional
        Commands per page, by default 100.
    cursor : str, optional
        ``page.next_cursor`` of the previous page.

    Returns
    -------
    OperationOutput
        ``result`` is the ``<tool>-command-list/1`` document (name,
        ``operation_id``, summary, families, ``read_only``, ``computation_version``,
        ``check`` and ``rest`` of each command on the page; a replaced command is left
        out, :meth:`~szkarpawa.Tool.listed_commands`); ``page`` carries ``total``,
        ``next_cursor`` and ``truncated``.

    Raises
    ------
    InvalidParameterError
        If ``cursor`` is not a cursor of this collection.
    """
    tool = _tool()
    selected, page = paginate(tool.listed_commands(), limit, cursor)
    return OperationOutput(command_list(tool, selected), page=page)


def commands_schema(
    *, command: str | None = None, limit: int = 5, cursor: str | None = None
) -> OperationOutput:
    """Describe one command, or a page of the catalog (``commands schema``).

    Parameters
    ----------
    command : str, optional
        Command name (``"tc kirpich"``) or ``operation_id``; ``None`` describes a page
        of the whole catalog.
    limit : int, optional
        Most commands per page of the whole catalog, by default 5; a page also ends
        before :data:`PAGE_MAX_CHARS`, with one command at least.
    cursor : str, optional
        ``page.next_cursor`` of the previous page.

    Returns
    -------
    OperationOutput
        ``result`` is the ``<tool>-commands/1`` document; that of one command also
        carries the typical ranges it checks (``typical_ranges``), a page of the
        catalog does not, and leaves out a replaced command; ``page`` is set for the
        whole catalog. A former name of a command describes the command, with the
        notice ``deprecated``; so does a replaced command, the notice naming its
        replacement.

    Raises
    ------
    InvalidParameterError
        If ``command`` does not exist, or ``cursor`` is not a cursor of this
        collection.
    """
    tool = _tool()
    if command is not None:
        found, renamed = resolve_command(tool, command)
        notices = [
            notice
            for notice in (replaced_notice(tool, found), renamed)
            if notice is not None
        ]
        return OperationOutput(
            catalog_document(tool, (found,), typical_ranges=True), notices=notices
        )
    listed = tool.listed_commands()
    selected, page = paginate(listed, limit, cursor)
    document = catalog_document(tool, selected)
    fitting = _fitting(document["commands"])
    if fitting < len(selected):
        _, page = paginate(listed, fitting, cursor)
        document["commands"] = document["commands"][:fitting]
    return OperationOutput(document, page=page)


def _fitting(entries: Sequence[Mapping[str, Any]]) -> int:
    """Return how many of the first entries fit on a page, one at least."""
    room = PAGE_MAX_CHARS - _ENVELOPE_CHARS
    for number, entry in enumerate(entries):
        room -= len(json.dumps(entry, ensure_ascii=False)) + 2  # the ", " after it
        if room < 0:
            return max(number, 1)
    return len(entries)


@dataclass
class GuideDocument(JsonResultMixin):
    """The rendered guide.

    Attributes
    ----------
    format : str
        ``agents``, ``llms`` or ``agents-md-block``.
    text : str
        The Markdown text.
    """

    format: str
    text: str


def _write_text(text: str, target: Path) -> None:
    r"""Write ``text`` to ``target`` atomically (written aside, then renamed).

    The file is UTF-8 with ``"\n"`` line ends on every platform; missing directories
    are created and an existing file is replaced.
    """
    try:
        with atomic_output(target) as temporary:
            temporary.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise OutputError(
            f"Cannot write the guide {target}: {exc}",
            details={"path": str(target), "reason": "output_unwritable"},
        ) from exc


def _option_error(option: str, reason: str, message: str, hint: str) -> NoReturn:
    raise InvalidParameterError(
        message,
        details={"option": option, "reason": reason},
        hint=hint,
    )


def commands_guide(
    *,
    format: GuideFormat = "agents",
    output: str | os.PathLike[str] | None = None,
    inject: str | os.PathLike[str] | None = None,
    force: bool = False,
    check: bool = False,
) -> OperationOutput:
    r"""Guide for AI agents generated from the catalog (``commands guide``).

    Renders ``AGENTS.md``, ``llms.txt`` or the block for the ``AGENTS.md`` of a
    consumer repository (:func:`szkarpawa.guide.agent_guide`) of the running tool:
    always English, generated from the catalog, the error advice and the typical
    flows of its :class:`~szkarpawa.guide.Guide`. The text depends only on the
    installed packages, so the files of a tool's repository root are exactly what this
    operation writes.

    Parameters
    ----------
    format : {"agents", "llms", "agents-md-block"}, optional
        ``"agents"`` for the full ``AGENTS.md`` (default), ``"llms"`` for ``llms.txt``,
        ``"agents-md-block"`` for the compact block between ``<!-- BEGIN <tool> -->``
        and ``<!-- END <tool> -->``.
    output : str or os.PathLike, optional
        File to write the text to (UTF-8, ``"\n"`` line ends); missing directories are
        created. An existing file is replaced only with ``force``.
    inject : str or os.PathLike, optional
        Only with ``format="agents-md-block"``: the ``AGENTS.md`` of a consumer
        repository whose block is replaced (appended when it has none); running it
        again changes nothing. An existing file is always edited, so ``force`` is not
        needed.
    force : bool, optional
        Replace an existing ``output`` file, by default ``False``.
    check : bool, optional
        Plan without effects: return the ``<tool>-plan/1`` document of the target
        (an empty plan when there is no ``output`` or ``inject``) and write nothing.

    Returns
    -------
    OperationOutput
        ``result`` is a :class:`GuideDocument` (``format`` and ``text``); with a target
        ``files`` lists the file. With ``check`` the result is the plan.

    Raises
    ------
    InvalidParameterError
        If ``format`` is not allowed, ``output`` and ``inject`` are both given, or
        ``inject`` is given without ``format="agents-md-block"``.
    ConflictError
        If ``output`` exists and ``force`` is not given.
    OutputError
        If the file cannot be written.
    """
    tool = _tool()
    if format not in GUIDE_FORMATS:
        allowed = ", ".join(GUIDE_FORMATS)
        raise InvalidParameterError(
            f"Option 'format': {format!r} is not one of: {allowed}",
            details={
                "option": "format",
                "reason": "not_allowed",
                "allowed": list(GUIDE_FORMATS),
                "value": str(format),
            },
            hint=f"Allowed values: {allowed}.",
        )
    if output is not None and inject is not None:
        _option_error(
            "inject",
            "one_of",
            "Options 'output' and 'inject' are alternatives: give one of them",
            "Use 'output' to write a whole file, 'inject' to update a block.",
        )
    if inject is not None and format != "agents-md-block":
        _option_error(
            "inject",
            "not_applicable",
            "Option 'inject' needs format 'agents-md-block'",
            "Add --format agents-md-block.",
        )
    if output is None and inject is None:
        if check:
            return plan_output(plan_outputs({}, force=force), tool.name)
        return OperationOutput(GuideDocument(format, agent_guide(tool, format)))
    document = GuideDocument(format, agent_guide(tool, format))
    if inject is not None:
        plan = plan_outputs({"inject": inject}, force=True)
    else:
        plan = plan_outputs({"output": output}, force=force)
    if check:
        return plan_output(plan, tool.name)
    if (error := conflict_error(plan)) is not None:
        raise error
    target = Path(plan.targets[0].path)
    text = document.text
    if inject is not None:
        existing = target.read_text(encoding="utf-8") if target.exists() else ""
        text = inject_block(tool, existing, document.text)
    _write_text(text, target)
    return OperationOutput(document, files=(target,), replaced=plan.replaced)


# --- batch ----------------------------------------------------------------------------


@dataclass
class BatchFailure(JsonResultMixin):
    """A call of a batch that failed.

    Attributes
    ----------
    line : int
        Number of the call from 1: its line in the input file or its item of
        ``calls``; also the line of its error document in the output file and its
        item of ``results``.
    command : str or None
        The command of the call: its catalog name, the text of the line when no
        command has it, ``None`` when the line names none.
    code : str
        The ``code`` of the error document.
    """

    line: int
    command: str | None
    code: str


@dataclass
class BatchResult(JsonResultMixin):
    """Summary of a batch (``commands batch``).

    Attributes
    ----------
    n_calls : int
        Calls (lines of the input file or items of ``calls``).
    n_ok : int
        Calls whose result is a ``<tool>-result/1`` envelope.
    n_failed : int
        Calls whose result is a ``<tool>-error/1`` document.
    failed : list of BatchFailure
        The failed calls, in the order of the calls.
    results : list of dict or None
        Without ``output``: the result of each call, in order, item i exactly the
        JSON value that line i of the output file would hold (the envelope or the
        error document); ``None`` when the results are written to ``output``.
    """

    n_calls: int
    n_ok: int
    n_failed: int
    failed: list[BatchFailure] = field(default_factory=list)
    results: list[dict[str, Any]] | None = None


@dataclass(frozen=True)
class _Origin:
    """Where the calls of a batch come from: the option and how a call is named."""

    option: str
    label: str
    base: Path | None
    """Directory that a relative path of a call is taken from; ``None`` keeps it."""

    def call(self, number: int) -> str:
        """Return how a message names call ``number``."""
        return f"{self.label} {number} of the batch"


def _bad_line(origin: _Origin, number: int, problem: str) -> InvalidParameterError:
    """Return the ``validation_error`` of a line or item that is not a call."""
    return InvalidParameterError(
        f"{origin.call(number)} is not a call: {problem}",
        details={"option": origin.option, "reason": "invalid_call", "line": number},
        hint=('Write each call as {"command": "<group> <verb>", "options": {...}}.'),
    )


def _call_of(
    tool: Tool, item: object, number: int, origin: _Origin
) -> tuple[Command, dict[str, Any]]:
    """Return the command and the options of the parsed call ``number``.

    Raises
    ------
    InvalidParameterError
        If the call is not ``{"command": str, "options": object}`` (``reason``
        ``invalid_call``) or is a call that a batch does not run (``not_in_batch``):
        ``commands batch``, a command of ``Tool.batch_refused``, a command that uses
        the network, a call that gives an output option; or if no command has the
        name (``unknown_command``).
    """
    if isinstance(item, ValueError):
        raise _bad_line(origin, number, f"not JSON ({item})")
    if not isinstance(item, dict) or set(item) != {"command", "options"}:
        raise _bad_line(
            origin,
            number,
            "not a JSON object with exactly the keys command and options",
        )
    name, options = item["command"], item["options"]
    if not isinstance(name, str) or not isinstance(options, dict):
        raise _bad_line(
            origin, number, "command must be a string and options a JSON object"
        )
    command = get_command(tool, name)
    refusal = _refusal(tool, command, options)
    if refusal is not None:
        raise InvalidParameterError(
            f"{origin.call(number)} calls {command.name!r}, which a batch does "
            f"not run: {refusal}",
            details={
                "option": origin.option,
                "reason": "not_in_batch",
                "line": number,
            },
            hint="Run it on its own.",
        )
    return command, options


def _named(item: object) -> str | None:
    """Return the text a line gives as its command, if any."""
    if isinstance(item, dict) and isinstance(item.get("command"), str):
        return str(item["command"])
    return None


def _against(
    command: Command, options: dict[str, Any], base: Path | None
) -> dict[str, Any]:
    """Return the options with each relative path option taken under ``base``."""
    if base is None:
        return options
    resolved = dict(options)
    for name in [n for o in command.options if o.type == "path" for n in o.names]:
        value = resolved.get(name)
        if (
            isinstance(value, str)
            and value.strip()
            and not Path(os.path.expanduser(value)).is_absolute()
        ):
            resolved[name] = str(base / value)
    return resolved


def _line_text(document: dict[str, Any]) -> str:
    """Return a document as the CLI prints it with ``--json``: a line of UTF-8 JSON."""
    return json.dumps(
        document, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )


def _run_line(
    tool: Tool,
    item: object,
    number: int,
    origin: _Origin,
    allowed: tuple[str, ...] | None,
) -> tuple[dict[str, Any], str, BatchFailure | None, Item]:
    """Run one call: its document, the document's line, its failure and its item."""
    command: Command | None = None
    try:
        command, options = _call_of(tool, item, number, origin)
        envelope = run_command(
            tool,
            # by the name the call gave: a former one gives the notice deprecated
            _named(item) or command,
            _against(command, options, origin.base),
            allowed_dirs=allowed,
        ).to_dict()
        return envelope, _line_text(envelope), None, Item(number, "ok")
    except Exception as exc:
        name = None if command is None else command.name
        document = error_document(exc, name, tool=tool.name)
        if document["code"] == "internal_error" and current_client() is None:
            _LOG.error(  # a server logs it itself, under the error_id of the document
                "Call %d of the batch failed with an internal error",
                number,
                exc_info=exc,
            )
        details = document["details"]
        reason = details.get("reason") if isinstance(details, dict) else None
        failure = BatchFailure(number, name or _named(item), document["code"])
        outcome = Item(
            number,
            "failed",
            code=document["code"],
            reason=reason if isinstance(reason, str) else None,
            message=document["message"],
        )
        return document, _line_text(document), failure, outcome


def _inline_calls(calls: object) -> list[object]:
    """Return the calls of the option ``calls``: a non-empty list.

    An item that is not a call is not refused here: like a bad line of a file, it gets
    its own error document.
    """
    if isinstance(calls, str | bytes | Mapping) or not isinstance(calls, Sequence):
        raise InvalidParameterError(
            "Option 'calls': must be a list of calls",
            details={"option": "calls", "reason": "wrong_type"},
            hint='Give [{"command": "<group> <verb>", "options": {...}}, ...].',
        )
    if not calls:
        raise InvalidParameterError(
            "Option 'calls': must not be an empty list",
            details={"option": "calls", "reason": "empty"},
        )
    return list(calls)


def commands_batch(
    *,
    input_file: str | os.PathLike[str] | None = None,
    calls: Sequence[Mapping[str, Any]] | None = None,
    output: str | os.PathLike[str] | None = None,
    force: bool = False,
    check: bool = False,
) -> OperationOutput:
    r"""Run catalog calls of the running tool in one process (``commands batch``).

    The calls are the lines of ``input_file`` or the items of ``calls``, each
    ``{"command": "<name or operation id>", "options": {...}}``. The result of call i
    is the ``<tool>-result/1`` envelope of :meth:`~szkarpawa.Tool.run_command`, or
    the ``<tool>-error/1`` document of its error (:func:`szkarpawa.error_document`):
    with ``output`` it is line i of that file, as compact UTF-8 JSON, the very line
    that the command line prints with ``--json`` for the call alone (the envelope on
    stdout, the error document as the last line of stderr); without ``output`` it is
    item i of the result's ``results``, the JSON value of that line, and nothing is
    written. A failing call does not stop the batch. A relative path in the options of
    a call of ``input_file`` is taken from the directory of that file; one of ``calls``
    stays as it is, relative to the working directory, as in a call of its own. Every
    call runs under the path policy of the batch itself (the ``allowed_dirs`` of its
    own call, MCP's ``--allow-dir``). A line or item that is not such a call gets a
    ``validation_error`` document, and so does a call that a batch does not run
    (``not_in_batch``): ``commands batch``, a command of ``Tool.batch_refused``, a
    command that uses the network and a call that gives an output option: a batch runs
    offline and writes at most its ``output``, so its plan and its effects are those of
    its catalog entry. The progress (:func:`szkarpawa._progress.report`) is the number
    of calls done out of all.

    Parameters
    ----------
    input_file : str or os.PathLike, optional
        The calls: a UTF-8 JSON Lines file, one call per line (no blank lines).
    calls : sequence of Mapping, optional
        The calls inline, instead of ``input_file``: each what one line of it holds.
    output : str or os.PathLike, optional
        The JSON Lines file of the results, written atomically when the last call is
        done (missing directories are created); an existing file is replaced only with
        ``force``. Without it the results are returned in ``results``.
    force : bool, optional
        Replace an existing ``output`` file, by default ``False``.
    check : bool, optional
        Plan without effects: return the ``<tool>-plan/1`` document of ``output``
        (no target without it), run nothing and write nothing.

    Returns
    -------
    OperationOutput
        ``result`` is a :class:`BatchResult` (counts, the failed calls and, without
        ``output``, the results) with the written file; ``items`` holds the outcome of
        each call (``id`` its number), so the envelope's ``status`` is ``partial`` when
        some calls failed and ``failed`` when all did. With ``check`` the result is the
        plan.

    Raises
    ------
    InvalidParameterError
        If neither or both of ``input_file`` and ``calls`` are given, ``calls`` is not
        a non-empty list, or ``output`` is ``input_file``.
    ConflictError
        If ``output`` exists and ``force`` is not given.
    NotFoundError, InputDataError
        If ``input_file`` does not exist, cannot be read or has no line.
    OutputError
        If ``output`` cannot be written.
    """
    tool = _tool()
    if (input_file is None) == (calls is None):
        raise InvalidParameterError(
            "Give exactly one of 'input_file' or 'calls'",
            details={
                "option": "calls" if calls is not None else "input_file",
                "reason": "one_of",
                "groups": [["input_file"], ["calls"]],
            },
        )
    if output is not None:
        refuse_input_as_output(output, {"input_file": input_file})
    plan = plan_outputs({"output": output}, force=force)
    if check:
        return plan_output(plan, tool.name)
    if (error := conflict_error(plan)) is not None:
        raise error
    listed: list[object]
    if input_file is not None:
        listed = read_json_lines(input_file)
        origin = _Origin("input_file", "Line", Path(input_file).parent)
    else:
        listed = _inline_calls(calls)
        origin = _Origin("calls", "Call", None)
    allowed = call_allowed_dirs()
    total = len(listed)
    failed: list[BatchFailure] = []
    items: list[Item] = []

    def run_all() -> Iterator[tuple[dict[str, Any], str]]:
        for number, item in enumerate(listed, start=1):
            _progress.report(number - 1, total, _named(item))
            # a call's own progress is not the batch's: the runner sees calls done
            with _progress.reporting(None):
                document, line, failure, outcome = _run_line(
                    tool, item, number, origin, allowed
                )
            items.append(outcome)
            if failure is not None:
                failed.append(failure)
            yield document, line
        _progress.report(total, total)

    results: list[dict[str, Any]] | None = None
    files: tuple[Path, ...] = ()
    if plan.targets:
        target = Path(plan.targets[0].path)
        try:
            with (
                atomic_output(target) as temporary,
                temporary.open("w", encoding="utf-8", newline="\n") as stream,
            ):
                for _, line in run_all():
                    stream.write(line + "\n")
        except OSError as exc:
            raise OutputError(
                f"Cannot write the results of the batch {target}: {exc}",
                details={"path": str(target), "reason": "output_unwritable"},
            ) from exc
        files = (target,)
    else:
        results = [document for document, _ in run_all()]
    result = BatchResult(
        n_calls=total,
        n_ok=total - len(failed),
        n_failed=len(failed),
        failed=failed,
        results=results,
    )
    return OperationOutput(result, files=files, replaced=plan.replaced, items=items)
