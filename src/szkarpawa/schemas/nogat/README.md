# Copies of the Nogat standard

Verbatim copies (DEV-15.6, ERR-3, AGI-4.1, CMP-8.1, DEV-12.9, AGI-6.12) of files of the
[Nogat](https://github.com/Daldek/Nogat) repository, which every tool on Szkarpawa
takes from here and copies no more (ECO-106). Nogat's `scripts/ecosystem.py drift`
reports each copy as current, behind or modified. Do not edit these files; copy them
again when the standard changes and update this list.

| File | Nogat path | Nogat commit | SHA-256 (first 16) |
|---|---|---|---|
| `result-1.schema.json` | `schemas/agent/` | `f4f7657` (N1's merge: `computation_version`, CMP-2.9) | `31e1314083e0eebe` |
| `command-list-1.schema.json` | `schemas/agent/` | `f4f7657` | `9367ae3da058d249` |
| `commands-1.schema.json` | `schemas/agent/` | `f4f7657` | `b1bc9fed80f28dea` |
| `error-1.schema.json` | `schemas/agent/` | `b39f389` (2026-12-06) | `c80ff6eb0a6d78a2` |
| `error_registry.json` | `standards/error_registry.json` | `b39f389` (standard 1.8) | `b3b06fa664365bb9` |
| `server-1.schema.json` | `schemas/exchange/` | `0eb8fef` (standard 1.10: descriptions without references to plans) | `d117bcbf0ce06ff4` |
| `job-1.schema.json` | `schemas/exchange/` | `0eb8fef` | `4e31a0893c023d7f` |
| `handoff-1.schema.json` | `schemas/exchange/` | `0eb8fef` | `f50d16d64ce45a61` |
| `record-1.schema.json` | `schemas/log/` | `b39f389` | `cac452bd33805491` |
| `card-1.schema.json` | `schemas/formula/` | `b39f389` | `b4b99807f226843f` |
| `../../nogat_formulas.py` | `standards/reference/nogat_formulas.py` | `b39f389` | `f597461285e4b591` |
| `../../nogat_logging.py` | `standards/reference/nogat_logging.py` | `b39f389` | `66964a5167ab8edd` |
| `../../nogat_interface.py` | `standards/reference/nogat_interface.py` | `cbc2ece` (Nogat's `plan/stage-3`, AGI-4.5) | `50920a499d522228` |
| `../../server/nogat/nogat-api-docs.html` | `design/kit/` | `91ed444` (kit 1.6.0, standard 1.11) | `fe84984972658377` |
| `../../server/nogat/nogat-api-docs.js` | `design/kit/` | `91ed444` | `2997cc3b81eb13c6` |
| `../../server/nogat/nogat-api-docs.css` | `design/kit/` | `91ed444` | `7591bfb94d0e336a` |

`f4f7657` merges Nogat's step N1 into `develop`; the API page's three files are those
of Nogat's kit 1.6.0 (`91ed444`, `design/kit/nogat-kit.json` lists their SHA-256),
which the server answers at `/api/v1/docs/`; `nogat_interface.py`, which
`szkarpawa.testing.interface` wraps, is that of Nogat's stage-3 plan branch; every
other copy above equals Nogat `develop` `1d3340e` (2026-12-07). `src/szkarpawa/_errors.py` is
generated from `error_registry.json` with `uv run scripts/generate_errors.py`.
