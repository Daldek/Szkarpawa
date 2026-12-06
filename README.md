# nogat-core

The framework of the [Nogat](https://github.com/Daldek/Nogat) computation tools
(Hydrolog, Statystyk, Meteorolog, Oceanolog). A tool declares its command catalog and
its operations once; nogat-core turns that declaration into every interface of the
tool: the Python functions of Nogat AGI-2.1, the command line, the MCP server, the
REST server (`nogat-server/1`, `nogat-job/1`) and the guides for agents. Every tool
on it answers with the same result envelope, error registry and notices, follows
Nogat's computation standard (formula specs and versions) and publishes a
`computation_version` per command, guarded by a reference corpus.

nogat-core is a library: it has no command catalog, CLI, MCP or REST server of its
own (Nogat ECO-106). It was extracted from Hydrolog's framework at Hydrolog
`2199720` (2026-12-06), as step F1 of Nogat's plan
[the computation tools](https://github.com/Daldek/Nogat/blob/main/docs/plans/2026-12-06-computation-tools.md).

## Install

Python 3.12 or newer. Until the members publish to PyPI, a tool depends on a tag
(Nogat REL-5.1):

```toml
dependencies = ["nogat-core[mcp,server] @ git+https://github.com/Daldek/NogatCore@v0.1.0"]
```

Extras: `mcp` (the MCP server, MCP SDK v2, specification 2026-07-28), `server` (the
REST server: Starlette and uvicorn), `all`.

## A tool on nogat-core

A tool keeps its own prefix in every name it publishes: `<tool>-result/1`,
`<tool>-error/1`, `<tool>_<group>_<verb>` operation ids and MCP tools, `<TOOL>_*`
environment variables, `[<tool>]` of `nogat.toml`, `/api/v1` of its own server.

```python
# statystyk/tool.py
from nogat_core import FRAMEWORK_NOTICES, Tool

from statystyk import __version__

TOOL = Tool(
    name="statystyk",
    title="Statystyk",
    version=__version__,
    package="statystyk",
    ref="statystyk.tool:TOOL",
    summary="General statistics of a series: trends, frequencies, homogeneity.",
    summary_pl="Statystyka ogólna szeregu: trendy, częstości, jednorodność.",
    groups=("statystyk.catalog.trend",),
    notices=FRAMEWORK_NOTICES.extended(()),
)
```

```python
# statystyk/catalog/trend.py: a group exports COMMANDS
from nogat_core import Command, Option

COMMANDS = (
    Command(
        name="trend mann-kendall",
        operation_id="statystyk_trend_mann_kendall",
        summary="Test a series for a monotonic trend (Mann-Kendall).",
        summary_pl="Zbadaj trend monotoniczny szeregu (Mann-Kendall).",
        description="...",
        description_pl="...",
        function="statystyk.operations.trend_mann_kendall",
        options=(Option("values", "number_list", "The series.", "Szereg.", required=True),),
        examples=({"values": [1, 2, 4, 3, 5]},),
        example_results=({"trend": "increasing"},),
        result_schema="statystyk-trend-mann-kendall/1",
        computation_version=1,
    ),
)
```

The interfaces:

- Python: `TOOL.run_command("trend mann-kendall", {"values": [...]})` returns the
  envelope (`to_dict()`, `to_json()`); also `check_command`, `validate_command`,
  `list_commands`, `command_schema`, `format_command`, `parse_command`.
- CLI: a console script `def main() -> None: raise SystemExit(nogat_core.cli.main(TOOL))`
  gives `statystyk <group> <verb> --option value --json`, `statystyk mcp` and
  `statystyk server`.
- MCP: `nogat_core.mcp.server.main(TOOL)` for a `<tool>-mcp` script.
- REST: `nogat_core.server.create_app(TOOL)` or `serve(TOOL, host=..., port=...)`.

The framework adds its own groups to every catalog: `config show` (DEV-18.6) and
`commands list|schema|guide|batch` (AGI-2.4, AGI-3.8). A tool's `Guide` (templates
and texts) gives its `AGENTS.md`, `llms.txt` and consumer block.

## Computation versions and the reference corpus

Each command has an integer `computation_version`, 1 at first, raised whenever its
result or error for the same input and options can change (Nogat CMP-2.9). It is
published in `commands list`, `commands schema` and every envelope, beside
`formula_versions`, so a consumer that stores results can tell which ones to compute
again.

`nogat_core.testing.corpus` keeps a tool's `tests/reference/`: per command, recorded
options and the canonical result with its SHA-256. A tool's test

```python
from nogat_core.testing import corpus

def test_reference_corpus():
    corpus.assert_corpus(TOOL, Path(__file__).parent / "reference")
```

fails, naming the command, when a result changes under an unchanged version, and
prints the largest relative difference when only floating values changed within
1e-12 (the bounded case of a dependency update). Record with
`python -m nogat_core.testing.corpus record --tool statystyk.tool:TOOL --directory tests/reference`.

## Environment

nogat-core reads `NOGAT_CONFIG` (the path of `nogat.toml`) and, for a tool `<tool>`,
`<TOOL>_LANG`, `<TOOL>_LOG_LEVEL`, `<TOOL>_DATA_DIR`, `<TOOL>_STATE_DIR`,
`<TOOL>_REQUEST_LIMIT`, `<TOOL>_REQUEST_WINDOW` (each before `NOGAT_<KEY>`), and the
server's key `<TOOL>_API_KEY` or `<TOOL>_API_KEY_FILE`. A tool lists them in its own
README and `.env.example` (DEV-18.3).

## Nogat's shared files

`nogat_core.schemas` holds Nogat's agent, exchange, log and formula-card schemas and
`error_registry.json`; `nogat_core.nogat_formulas` and `nogat_core.nogat_logging` are
Nogat's reference modules. All are byte-for-byte copies (DEV-15.6); a tool on
nogat-core takes them from here and keeps no copy of its own (ECO-106).

## Development

```bash
uv sync --locked --all-extras
scripts/gate.sh                 # ruff, mypy, pytest with coverage, commit checks
uv run pytest tests/unit -q     # a part of the tests
uv run scripts/generate_errors.py   # regenerate src/nogat_core/_errors.py
```

The tests use a toy tool (`tests/toy`) that exercises every feature of the framework.

## Licence

MIT, see [LICENSE](https://github.com/Daldek/NogatCore/blob/main/LICENSE).
