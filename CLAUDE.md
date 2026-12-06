# nogat-core: instructions for agents developing the project

nogat-core is the framework of the Nogat computation tools (Hydrolog, Statystyk,
Meteorolog, Oceanolog): a tool declares a `Tool` (catalog and operations) and
nogat-core generates its Python API, CLI, MCP server, REST server and agent guides.
Profile `tool` (DEV-1.1), as a library: it has no command catalog, CLI, MCP or REST of
its own, so no requirement about them applies to it (DEV §1, ECO-106). User
documentation: [README.md](README.md). Nogat standard 1.8:
[DEVELOPMENT_STANDARDS](https://github.com/Daldek/Nogat/blob/main/standards/DEVELOPMENT_STANDARDS.md),
[AGENT_INTERFACE](https://github.com/Daldek/Nogat/blob/main/standards/AGENT_INTERFACE.md),
[COMPUTATIONS](https://github.com/Daldek/Nogat/blob/main/standards/COMPUTATIONS.md).

## Critical rules

- Work on a topic branch `<type>/<topic>` from `develop`; Conventional Commits in English
  (DEV-4.1); no AI attribution (DEV-4.3); git identity set per repository (DEV-4.2).
- Without the author's approval in the session never merge, tag, publish or rewrite
  shared history (DEV-3.3).
- Run `scripts/gate.sh` before every commit and do not commit while it fails (DEV-7.6).
- Every tool depends on this library at run time: a change of a public name, a
  document field, an error code or a default is a change of every tool's interface.
  Keep `__all__` of `nogat_core` the public API (AGI-7.1); start a public change with
  a plan in Nogat or here (DEV-17.4).
- Nothing of a tool's domain belongs here; a tool's specifics are fields of `Tool` or
  hooks. A published name always carries the tool's prefix, never `nogat-core`'s.
- Never edit Nogat's copies: `src/nogat_core/schemas/nogat/*`,
  `src/nogat_core/nogat_formulas.py`, `src/nogat_core/nogat_logging.py` (DEV-15.6);
  copy them again from Nogat and update `schemas/nogat/README.md`.
- `src/nogat_core/_errors.py` is generated: `uv run scripts/generate_errors.py`.
- Code, docstrings, commits and docs are English (DEV-2.1); the Polish texts of the
  framework's own commands and of the CLI live beside the English ones.

## Environment and commands

```bash
uv sync --locked --all-extras        # environment in .venv (DEV-6.2, DEV-6.3)
scripts/gate.sh                      # ruff format, ruff check, mypy, pytest + coverage, commits
uv run pytest tests/unit -q          # a part of the tests
uv run scripts/generate_errors.py    # regenerate the error registry module
uv run python -m nogat_core.testing.corpus check --tool tests.toy:TOOL --directory DIR
```

Python 3.12 or newer. The tests are offline and run on the toy tool `tests/toy`
(`from tests.toy import TOOL`, fixture `toy`), which uses every feature of the
framework; an autouse fixture clears `TOY_*` and `NOGAT_*` and points `NOGAT_CONFIG` at
a missing file. Subprocess tests of the server put the repository root on
`PYTHONPATH` so that workers import `tests.toy:TOOL`. Coverage floor 80%.

## Code map

```
src/nogat_core/
├── tool.py            # Tool: the declaration of a tool; current_tool(), load_tool(ref)
├── catalog/           # spec (Command, Option), dispatch, envelope (computation_version),
│                      # document, lines, notices (NoticeRegistry), groups (collecting),
│                      # config and meta (the framework's groups), options (FORCE, CHECK)
├── cli/               # the command line generated from a tool's catalog: main(tool, argv)
├── mcp/               # the MCP server (extra [mcp]): create_server(tool, ...), run_arguments
├── server/            # the REST server (extra [server]): create_app(tool), serve, jobs,
│                      # OpenAPI, problem+json, worker processes importing tool.ref
├── guide.py           # AGENTS.md, llms.txt, block from a tool's Guide
├── testing/corpus.py  # the reference corpus of computation versions (CMP-2.9)
├── exceptions.py, _errors.py   # NogatCoreError classes; registry generated from schemas/nogat
├── _settings.py       # option > <TOOL>_ env > NOGAT_ env > nogat.toml > default
├── _formulas.py, _formula_versions.py, _ranges.py, _warnings.py   # CMP machinery
├── _attribution.py    # providers' lines (DEV §20), carried for a tool's own type
├── _outputs.py, _atomic.py, _inputs.py, _progress.py, _serialization.py
├── schemas/           # Nogat's schemas and error registry (copies), load/validator
└── nogat_formulas.py, nogat_logging.py   # Nogat's reference modules (copies)
tests/{unit,integration,contract}   tests/toy (the toy tool)
```

## Documentation map

| For | Read |
|---|---|
| What it is, how a tool uses it | [README.md](README.md) |
| Changes | [CHANGELOG.md](CHANGELOG.md) |
| Why it exists | Nogat's plan `docs/plans/2026-12-06-computation-tools.md`, ECO-105 to ECO-107 |
| The copies of Nogat's files | [src/nogat_core/schemas/nogat/README.md](src/nogat_core/schemas/nogat/README.md) |

## Session workflow

Start (DEV-17.1): read this file and `docs/PROGRESS.md`, run `git status` and
`git log --oneline -10`, confirm the branch. End (DEV-17.3): update
`docs/PROGRESS.md` before the last commit. Change only this repository (DEV-17.5).

## Cross-project context

Registry entry: [ecosystem.yaml](https://github.com/Daldek/Nogat/blob/main/ecosystem.yaml)
(NogatCore). Consumers: the computation tools, which pin a tag (REL-5.1); Hydrolog
moves to it in its step F2.

## Deviations

- DEV-7.3: the tests have one relaxed mypy override (untyped test functions); `src/` is
  `strict`.
