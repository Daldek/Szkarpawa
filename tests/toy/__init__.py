"""A toy tool on Szkarpawa for the tests: every feature of the framework, no domain.

The toy declares itself as a real tool does (:data:`TOOL`) and exposes the five
functions of Nogat AGI-2.1 as its own public API. Its groups use every kind of option,
a formula with a spec (``calc divide``, computation version 2), notices of its own and
of a warning, typical ranges, a former command name and option name, a command that
writes a file, one that reads a file with providers' lines, a long one (``slow
count``), one that goes online (``net fetch``), one that is not an agent tool
(``view serve``) and commands that another program replaces (``calc sum`` and the
group ``legacy``, whose every command is replaced). It names one module public beside
its top level (:mod:`tests.toy.samples`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from szkarpawa import Attribution, CommandResult, Tool
from tests.toy.guide import GUIDE
from tests.toy.registry import NOTICES, RANGES

__all__ = [
    "TOOL",
    "__version__",
    "check_command",
    "command_schema",
    "format_command",
    "list_commands",
    "parse_command",
    "run_command",
    "validate_command",
]

__version__ = "1.2.3"


def _render_add(result: Mapping[str, Any], lang: str) -> list[str]:
    """Write the sum of ``calc add`` as one line of text."""
    label = "Suma" if lang == "pl" else "Sum"
    return [f"{label}: {result['sum']:g}"]


TOOL = Tool(
    name="toy",
    title="Toy",
    version=__version__,
    package="tests.toy",
    ref="tests.toy:TOOL",
    summary="A toy tool of the tests of Szkarpawa: arithmetic, files and slow runs.",
    summary_pl=(
        "Narzędzie-zabawka testów Szkarpawy: arytmetyka, pliki i powolne uruchomienia."
    ),
    groups=(
        "tests.toy.calc",
        "tests.toy.legacy",
        "tests.toy.files",
        "tests.toy.slow",
        "tests.toy.net",
        "szkarpawa.catalog.config",
        "tests.toy.view",
        "szkarpawa.catalog.meta",
    ),
    notices=NOTICES,
    ranges=RANGES,
    formula_modules=("tests.toy.formulas",),
    served_lines=Attribution(
        lines=("Źródło danych: dostawca zabawki testów",),
        terms_notice=("Regulamin danych zabawki: https://example.org/terms",),
    ),
    removed_in="2.0.0",
    credentials=("TOY_ADMIN_KEY", "PROVIDER_TOKEN"),
    port=8079,
    guide=GUIDE,
    renderers={"toy-calc-add/1": _render_add},
    mcp_instructions="The toy tool computes nothing real; its provider is offline.",
    batch_refused=("view serve",),
    public_modules=("tests.toy.samples",),
)
"""The toy tool."""

# The public functions of AGI-2.1: options as keyword arguments.
list_commands = TOOL.list_commands
command_schema = TOOL.command_schema
format_command = TOOL.format_command
parse_command = TOOL.parse_command


def validate_command(command: str, **options: Any) -> dict[str, Any]:
    """Validate the options of a command and fill its defaults (AGI-2.1)."""
    return TOOL.validate_command(command, options)


def check_command(command: str, **options: Any) -> CommandResult:
    """Plan a command that writes, without effects (AGI-2.1)."""
    return TOOL.check_command(command, options)


def run_command(command: str, **options: Any) -> CommandResult:
    """Run a command and return its envelope (AGI-2.1)."""
    return TOOL.run_command(command, options)
