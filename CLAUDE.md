# Szkarpawa: instructions for agents developing the project

Szkarpawa is the framework of the Nogat computation tools (Hydrolog, Statystyk,
Meteorolog, Oceanolog, Koga): a tool declares a `Tool` (catalog and operations) and
Szkarpawa generates its Python API, CLI, MCP server, REST server and agent guides.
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
  The public API is `__all__` of `szkarpawa` and of the modules in `PUBLIC_MODULES` of
  `src/szkarpawa/testing/interface.py` (AGI-7.1; USAGE, „The public modules”); start a
  public change with a plan in Nogat or here (DEV-17.4).
- Nothing of a tool's domain belongs here; a tool's specifics are fields of `Tool` or
  hooks. A published name always carries the tool's prefix, never `szkarpawa`'s.
- Never edit Nogat's copies: `src/szkarpawa/schemas/nogat/*`,
  `src/szkarpawa/server/nogat/*` (the kit's API page), `src/szkarpawa/nogat_cli.py`,
  `src/szkarpawa/nogat_formulas.py`,
  `src/szkarpawa/nogat_logging.py`, `src/szkarpawa/nogat_interface.py` (DEV-15.6): a
  Nogat checkout's `uv run scripts/ecosystem.py sync Szkarpawa` writes them and their
  list, `schemas/nogat/README.md`; then regenerate `_errors.py`.
- `interface/` is generated (Nogat AGI-4.5): after a change of the public API or the
  error registry write it again with
  `uv run python -m szkarpawa.testing.interface write --directory interface`; the gate
  fails while it is stale (`tests/contract/test_interface_snapshot.py`).
- What every server of the ecosystem shares belongs in Tuga, not here (AGI-6.13).
- `src/szkarpawa/_errors.py` is generated: `uv run scripts/generate_errors.py`.
- Code, docstrings, commits and docs are English (DEV-2.1); the Polish texts of the
  framework's own commands and of the CLI live beside the English ones.

## Environment and commands

```bash
uv sync --locked --all-extras        # environment in .venv (DEV-6.2, DEV-6.3)
scripts/gate.sh                      # ruff format, ruff check, mypy, pytest + coverage, commits
uv run pytest tests/unit -q          # a part of the tests
uv run scripts/generate_errors.py    # regenerate the error registry module
uv run python -m szkarpawa.testing.corpus check --tool tests.toy:TOOL --directory DIR
uv run python -m szkarpawa.testing.interface write --directory interface  # interface/
```

Python 3.12 or newer. The tests are offline and run on the toy tool `tests/toy`
(`from tests.toy import TOOL`, fixture `toy`), which uses every feature of the
framework; an autouse fixture clears `TOY_*` and `NOGAT_*`, points `NOGAT_CONFIG` at a
missing file and moves the user's configuration directory, so the key files, into the
test's own. Subprocess tests of the server put the repository root on
`PYTHONPATH` so that workers import `tests.toy:TOOL`. Coverage floor 80%.

## Code map

```
src/szkarpawa/
├── tool.py            # Tool: the declaration of a tool; current_tool(), load_tool(ref)
├── catalog/           # spec (Command, Option), dispatch, envelope (computation_version),
│                      # document, lines, notices (NoticeRegistry), groups (collecting),
│                      # config and meta (the framework's groups), options (FORCE, CHECK)
├── cli/               # the command line generated from a tool's catalog: main(tool, argv)
├── mcp/               # the MCP server (extra [mcp]): create_server(tool, ...), run_arguments
├── server/            # the REST server (extra [server]): create_app(tool), serve, jobs,
│                      # OpenAPI and its page (nogat/, Nogat's kit), problem+json,
│                      # worker processes importing tool.ref; _bodies.py and _answers.py
│                      # bound the memory of requests and answers; keys, limits, hosts,
│                      # /health, nogat-server/1 and the provider cache are Tuga's
├── guide.py           # AGENTS.md, llms.txt, block from a tool's Guide
├── testing/           # corpus.py: the reference corpus of computation versions (CMP-2.9);
│                      # formulas.py: Nogat's generated tests of a formula (CMP-6);
│                      # interface.py: a tool's interface/ snapshot (AGI-4.5);
│                      # schemas.py: a schema with a renamed field's both names (AGI-4.1);
│                      # contract.py: ToolContract, the contract suite a tool runs on itself
├── exceptions.py, _errors.py   # SzkarpawaError classes; registry generated from schemas/nogat
├── _remote.py         # errors for a client of a server: an error_id, no server paths
├── _polish.py         # the Polish texts of errors for a person, by details.reason
├── _settings.py       # option > <TOOL>_ env > NOGAT_ env > nogat.toml > default;
│                      # credentials from key files (Tuga)
├── _formulas.py, _formula_versions.py, _ranges.py, _warnings.py   # CMP machinery
├── _attribution.py    # providers' lines (DEV §20), carried for a tool's own type
├── _data_model.py     # the names of the data (DAT §10), from the copy of vocabulary.json
├── _provenance.py     # provenance of the envelope, PROVENANCE.json beside a CSV (DAT-7.1)
├── _outputs.py, _atomic.py, _inputs.py, _progress.py, _serialization.py, _years.py
├── schemas/           # Nogat's schemas and error registry (copies), load/validator
└── nogat_cli.py, nogat_formulas.py, nogat_logging.py, nogat_interface.py   # Nogat's
                       # reference modules (copies)
interface/             # Szkarpawa's own snapshot (library.json, errors.json), generated
tests/{unit,integration,contract}   tests/toy (the toy tool)
```

## Documentation map

| For | Read |
|---|---|
| What it is, how a tool uses it | [README.md](README.md) |
| Why it is the way it is | [docs/decisions/](docs/decisions/) (ADR 001: a command replaced by another program's command) |
| Changes | [CHANGELOG.md](CHANGELOG.md) |
| Why it exists | Nogat ECO-105 to ECO-108 |
| The copies of Nogat's files | [src/szkarpawa/schemas/nogat/README.md](src/szkarpawa/schemas/nogat/README.md) |

## Session workflow

Start (DEV-17.1): read this file and the progress note, run `git status` and
`git log --oneline -10`, confirm the branch. The progress note and the plans are kept
outside the repository (ECO-116); the host's local agent configuration says where.
Work on a topic branch from `develop` (DEV-3.1). End: update the progress note
(DEV-17.3) and the CHANGELOG (DOC-7.2) before the last commit. Change only this
repository (DEV-17.5).

## Cross-project context

Registry entry: [ecosystem.yaml](https://github.com/Daldek/Nogat/blob/main/ecosystem.yaml)
(Szkarpawa). Consumers: the computation tools, which pin a tag (REL-5.1); each pins
`v0.4.0`: Hydrolog `0.14.x` (on Szkarpawa since `0.13.0`), Statystyk `0.2.1`,
Meteorolog `0.1.1`, Oceanolog `0.1.1` and `0.2.0`, and Koga's `develop` (unreleased).
Nogat's release set `v0.9.0` installs Szkarpawa `v0.4.0` with Hydrolog.

## Deviations

- DEV-7.3: the tests have one relaxed mypy override (untyped test functions); `src/` is
  `strict`.
