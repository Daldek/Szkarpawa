# Szkarpawa: usage guide

## Install

Python 3.12 or newer. Until the members publish to PyPI, a tool depends on a tag
(Nogat REL-5.1):

```toml
dependencies = ["szkarpawa[mcp,server] @ git+https://github.com/Daldek/Szkarpawa.git@v0.6.0"]
```

Extras: `mcp` (the MCP server, MCP SDK v2, specification 2026-07-28), `server` (the
REST server: Starlette and uvicorn), `all`.

## A tool on Szkarpawa

A tool keeps its own prefix in every name it publishes: `<tool>-result/1`,
`<tool>-error/1`, `<tool>_<group>_<verb>` operation ids and MCP tools, `<TOOL>_*`
environment variables, `[<tool>]` of `nogat.toml`, `/api/v1` of its own server. The
four files below are a whole tool, `demo`, with one command:

```python demo/__init__.py
"""Demo: a tool on Szkarpawa with one command."""

__version__ = "0.1.0"
```

```python demo/tool.py
from szkarpawa import Tool

from demo import __version__

TOOL = Tool(
    name="demo",
    title="Demo",
    version=__version__,
    package="demo",
    ref="demo.tool:TOOL",
    summary="A demo tool: the mean of a series.",
    summary_pl="Narzędzie pokazowe: średnia szeregu.",
    groups=("demo.series",),
)
```

A group is a module that exports `COMMANDS`; each command names the function that
runs it, a keyword-only function of its options:

```python demo/series.py
from szkarpawa import Command, Option

COMMANDS = (
    Command(
        name="series mean",
        operation_id="demo_series_mean",
        summary="Return the arithmetic mean of a series.",
        summary_pl="Zwróć średnią arytmetyczną szeregu.",
        description="Averages `values`, a list of numbers.",
        description_pl="Uśrednia `values`, listę liczb.",
        function="demo.operations.series_mean",
        options=(
            Option("values", "number_list", "The series.", "Szereg.", required=True),
        ),
        examples=({"values": [1.0, 2.0, 4.5]},),
        example_results=({"mean": 2.5},),
        result_schema="demo-series-mean/1",
        computation_version=1,
    ),
)
```

```python demo/operations.py
def series_mean(*, values: list[float]) -> dict[str, float]:
    """Return the arithmetic mean of ``values`` (``series mean``)."""
    return {"mean": sum(values) / len(values)}
```

The framework adds its own groups to every catalog: `config show` (DEV-18.6) and
`commands list|schema|guide|batch` (AGI-2.4, AGI-3.8). The interfaces:

- Python: `TOOL.run_command` returns the envelope (`to_dict()`, `to_json()`); also
  `check_command`, `validate_command`, `list_commands`, `command_schema`,
  `format_command` and `parse_command`.

  ```python
  import json

  from demo.tool import TOOL

  envelope = TOOL.run_command("series mean", {"values": [1.0, 2.0, 4.5]})
  print(json.dumps(envelope.to_dict()["result"]))
  ```

  ```json output
  {"schema": "demo-series-mean/1", "mean": 2.5}
  ```

- CLI: the console script `demo = "demo.cli:main"` with `def main() -> int: return
  szkarpawa.cli.main(TOOL)` gives `demo <group> <verb> --option value`, `--json`,
  `--check`, `--schema`, `--lang`, `demo mcp` and `demo server`:

  ```bash
  demo series mean --values 1,2,4.5 --json
  ```

  ```json output
  {
    "schema": "demo-result/1",
    "tool": "demo",
    "command": "series mean",
    "status": "ok",
    "result": {"schema": "demo-series-mean/1", "mean": 2.5},
    "computation_version": 1
  }
  ```

- MCP: `szkarpawa.mcp.main(TOOL)` for a `demo-mcp` script, or `demo mcp`; tools
  `demo_series_mean` and the framework's, families with `--tools`.
- REST: `szkarpawa.server.create_app(TOOL)` (Starlette) or `serve(TOOL, host=...,
  port=...)`, or `demo server`; `GET /api/v1/server` is `nogat-server/1`, long
  commands run as jobs (`nogat-job/1`). `GET` and `HEAD /health`, at the app's root
  (`<prefix>/health` when a host mounts it under a prefix), is the uptime check of
  Nogat AGI-6.11 (standard 1.11): `{"status": "ok", "app": "demo", "version":
  "<installed version>"}`, `no-store`, without a key, never refused by the job limit;
  it reads no data, starts no worker and calls no provider. A tool's GUI (`Page`)
  gets it too, before its own routes.
  `GET /api/v1/docs/` is the kit's API page of Nogat AGI-6.12 (standard 1.11): it
  draws `../openapi.json` for a person, its `nogat-api-docs.js` and
  `nogat-api-docs.css` beside it, and `/api/v1/docs` answers `308` to it. The three
  files are Szkarpawa's copies of Nogat's kit, so a tool keeps none of its own; they
  need no key and come with `Cache-Control: no-cache`, an `ETag` and a
  `Content-Security-Policy` of the server's own origin only. Every address is relative,
  so under a host's mount prefix, a GUI's (`Page`) among them, the page is
  `<prefix>/api/v1/docs/`, before the page's own files.
- Agents: a tool's `Guide` (templates and texts, `Tool.guide`) gives its `AGENTS.md`,
  `llms.txt` and consumer block through `commands guide`.

## A command another program took over

A command that moved to another tool may keep running in its former tool for a
bounded time (Nogat ECO-108): declare it with `replaced_by="<program> <group> <verb>"`
(`Command(..., replaced_by="statystyk series frequency")`) and set the tool's
`removed_in`. It runs as before by its name, its MCP tool and its route, each envelope
carrying first the notice `deprecated` (`name`, `replacement`, `removed_in`), but no
listing names it: `Tool.listed_commands()` is the catalog without it, which
`commands list`, `commands schema` of the catalog, the help, the MCP tool list,
OpenAPI, `nogat-server/1` and the agent guides use; a group whose every command is
replaced is no group of the help or a family of `--tools`. It keeps its reference
corpus, in which the notice counts: a command that starts to carry it raises its
`computation_version`.

## The public modules

A tool imports from `szkarpawa` itself (`szkarpawa.__all__`), which holds the
declarations (`Tool`, `Command`, `Option`, the options `FORCE` and `CHECK`, the group
modules `CONFIG_GROUP` and `META_GROUP`), the error classes, the notices, the settings
(`load_config` reads `nogat.toml`) and the helpers of results and files. What most
callers do not need is in modules named public beside it (Nogat AGI-7.1); `import
szkarpawa` loads none of them, and each has its own `__all__`:

| Module | For |
|---|---|
| `szkarpawa.cli` | `main`, the body of a tool's console script |
| `szkarpawa.mcp` | the MCP server: `main` (a `<tool>-mcp` script), `create_server`, `run_stdio` (extra `mcp`) |
| `szkarpawa.server` | the REST server: `create_app`, `serve`; the hooks of a tool's GUI: `Page` (given to `create_app`), `ServerState` (`app.state.server`; a host that mounts the app calls its `runner.start()` and `close()`), and the problem documents of the page's own routes, `error_response`, `problem`, `rest_problem`, `problem_response`, `language_of` (extra `server`) |
| `szkarpawa.guide` | the agent guides: `agent_guide`, `block_markers` |
| `szkarpawa.nogat_formulas`, `szkarpawa.nogat_logging` | Nogat's reference modules of formula specs and of the servers' logs |
| `szkarpawa.schemas` | Nogat's schemas and error registry: `validator`, `load`, `error_registry` |
| `szkarpawa.testing.contract`, `.corpus`, `.formulas`, `.interface` | the helpers of a tool's tests (below) |

Import from no other module: it may change in any release. A tool that names modules of
its own public lists them in `Tool.public_modules`; its `library.json` and its contract
tests read them there.

## Formula and result modules

A tool's formula modules take their checks from `szkarpawa`, never from its private
modules (Nogat AGI-7.1): `checked_inputs(spec, **inputs)` refuses an input with
`InvalidParameterError` (its `option` the input) and warns `OutsideApplicability`;
`checked_outputs(spec, outputs, inputs)` refuses a result that is not finite or lies
beyond its physical range with `CalculationError` and records the formula's version;
`FORMULA_ERRORS.calculation(message, details)` gives the `CalculationError` of a
result the formula itself cannot reach (a fit that does not converge), and
`FORMULA_ERRORS.validation` the refusal of an input. `constraint_range` declares the
range an applicability constraint puts on a quantity, `constraint_ranges()` returns
every declaration, for a test that each applicability constraint has one. A result
dataclass inherits `JsonResultMixin` for `to_dict()` and `to_json()` (NumPy arrays
and scalars, enums, `NaN` as `null`).

## Computation versions and the reference corpus

Each command has an integer `computation_version`, 1 at first, raised whenever its
result or error for the same input and options can change (Nogat CMP-2.9, ECO-107).
It is published in `commands list`, `commands schema` and every envelope, beside
`formula_versions`, so a consumer that stores results can tell which ones to compute
again.

`szkarpawa.testing.corpus` keeps a tool's `tests/reference/<group>/<verb>.json`: per
command, its recorded version and cases, each with its options, its canonical result
(status, result, items, notices without their text; or the error's code and details)
and that result's SHA-256, which identifies the recording. The check compares each
case's current canonical result with the recorded one, value by value: non-float
values must be identical, and two floats pass when `|a - b| <= bound * max(1, |a|,
|b|)`, with a bound of 1e-12, or 1e-6 for a case whose record carries `"iterative":
"<reason naming the optimizer>"` (set by the author who records it, per case, never
per command). A case outside its bound under an unchanged version fails, naming the
command; a raised version asks to record again. The check must hold on any machine
with the pinned dependencies.

```python
from szkarpawa.testing import corpus

from demo.tool import TOOL

corpus.record(TOOL, "tests/reference")  # a new command, a raised version
corpus.assert_corpus(TOOL, "tests/reference")  # in the tool's tests
```

The same from the command line:

```sh
python -m szkarpawa.testing.corpus record --tool demo.tool:TOOL --directory tests/reference
python -m szkarpawa.testing.corpus check --tool demo.tool:TOOL --directory tests/reference
```

## The interface snapshot

Every Nogat project commits `interface/`, the snapshot of its public interfaces
(Nogat AGI-4.5), which Nogat's conformance checker reads at a candidate's commits.
`szkarpawa.testing.interface` writes it for a tool, in this process and without the
machine's settings: `catalog.json` (every listed command of `commands schema
--command`, unchanged), `cli.json` (the tool, `mcp`, `server` and every catalog
command with its options, and the program `<tool>-mcp` where the package installs it),
`mcp.json` (the tools of `<tool> mcp`), `openapi.json`
and `routes.json` (the server's app), `library.json` (the signatures of the
package's `__all__` and of its `public_modules`), `config.json` (`config show` at its
defaults, directories as
`<data_dir>` and `<state_dir>`, credentials without values) and `errors.json` (the
error registry's codes). `calls.json` is absent unless the tool names the function
that returns the calls of other tools it stores; a tool with a GUI names its apps for
`routes.json`. It needs the `mcp` and `server` extras.

```sh
python -m szkarpawa.testing.interface write --tool demo.tool:TOOL --directory interface
python -m szkarpawa.testing.interface check --tool demo.tool:TOOL --directory interface
# a GUI's app and stored calls: --app gui=demo.gui:create_app --calls demo.store:calls
```

The tool's gate keeps it fresh with a test,
`interface.assert_fresh(ROOT / "interface", TOOL)` (the same `apps` and `calls`),
which fails naming the files that differ and the command that writes them again.
Without `--tool` the command writes Szkarpawa's own snapshot, its library and error
codes.

## The contract suite

`szkarpawa.testing.contract` holds the tests the standard asks of every tool, so a tool
writes none of its own for them. A class in its tests inherits them:

```python
from szkarpawa.testing.contract import ToolContract

from demo.tool import TOOL


class TestContract(ToolContract):
    tool = TOOL
```

pytest then runs, with a case per command:

- the command line (Nogat ERR-3, AGI-3.3): each command refuses an unknown option
  (`validation_error`) and each command that reads a file a missing one (`not_found`,
  which its catalog entry has to declare), with and without `--json`: the last line of
  standard error is a valid `<tool>-error/1`, the exit code is the registry's, standard
  output is empty;
- the MCP server (AGI-5.13): `<tool> mcp` starts as a process within 5 s, and its tools,
  descriptions, annotations and schemas are the catalog's; one result, one error and
  the budgets of DOC-1.7;
- the REST server (AGI-6.6): `openapi.json` as served is valid, with every reference
  resolved, and its operations and options are the catalog's;
- the library (AGI-7.1): every name of `__all__` and of the public modules imports,
  `import <package>` loads neither them nor a heavy library, and a consumer passes
  `mypy --strict`;
- the install commands (REL-5.1) of the sources, documents, guides, `interface/` and
  metadata: each gives the Git address with a tag or a commit, and those of the tool
  itself the version that runs (a development version, which has no tag, a commit), so a
  release raises them with `__version__`; `README.md` and `docs/USAGE.md` have one. The
  CHANGELOG and the decision records are not read.

The suite calls the console script `<tool>` that the package installs. A tool whose
library others import adds `consumer`, the source of a module that uses those names as
they do; the functions of AGI-2.1 are always checked. The repository is the root pytest
finds, or the path in `root`. The suite needs the extras `mcp` and
`server` and, among the tool's development dependencies, `pytest`, `mypy`,
`jsonschema` and `openapi-spec-validator`; the tests run from the repository's root,
offline, under the tool's own fixtures, which isolate them from the machine's settings.

## Environment

Szkarpawa reads `NOGAT_CONFIG` (the path of `nogat.toml`) and, for a tool `<tool>`,
`<TOOL>_LANG`, `<TOOL>_LOG_LEVEL`, `<TOOL>_DATA_DIR`, `<TOOL>_STATE_DIR`,
`<TOOL>_REQUEST_LIMIT`, `<TOOL>_REQUEST_WINDOW` (each before `NOGAT_<KEY>`), and the
server's key `<TOOL>_API_KEY` or `<TOOL>_API_KEY_FILE`. A tool lists them in its own
README and `.env.example` (DEV-18.3).

## Nogat's shared files

`szkarpawa.schemas` holds Nogat's agent, exchange, log and formula-card schemas and
`error_registry.json`; `szkarpawa.nogat_formulas` and `szkarpawa.nogat_logging` are
Nogat's reference modules, and `szkarpawa.nogat_interface`, which is not public, the one
behind `szkarpawa.testing.interface`. All are byte-for-byte copies (DEV-15.6), listed
with their Nogat commit in
[src/szkarpawa/schemas/nogat/README.md](../src/szkarpawa/schemas/nogat/README.md); a
tool on Szkarpawa takes them from here and keeps no copy of its own (ECO-106).

## Development

```sh
uv sync --locked --all-extras
scripts/gate.sh                     # ruff, mypy, pytest with coverage, commit checks
uv run pytest tests/unit -q         # a part of the tests
uv run scripts/generate_errors.py   # regenerate src/szkarpawa/_errors.py
```

The tests use a toy tool (`tests/toy`, its program `python -m tests.toy`) that
exercises every feature of the framework. The examples of this guide run as tests
(`tests/contract/test_docs_examples.py`, DOC-2.6).

## Licence

MIT, see [LICENSE](https://github.com/Daldek/Szkarpawa/blob/main/LICENSE).
