# Szkarpawa: progress

The current release is 0.4.0 (tag `v0.4.0`, 2026-12-08), an individual release by Nogat REL-2.1 from `chore/release-0.4.0` off `develop` (`7a78db0`): a command replaced by another program's command (`Command.replaced_by`, `Tool.listed_commands()`, `replaced_notice`; issue #2, Nogat ECO-108) for Hydrolog `0.14.0`'s aliases, new public API, so a minor, approved by the author on 2026-12-08 („Zgoda na oba kroki”). Before it: 0.3.0 (tag `v0.3.0`, 2026-12-07), the reference corpus compares values within a per-case bound, `|a - b| <= bound * max(1, |a|, |b|)`, 1e-12 or 1e-6 for a case flagged `iterative` by its recording author (Fable's rule of 2026-12-07, the plan's question 6 amended); 0.2.0 (tag `v0.2.0`, 2026-12-07), the command line's render hooks for Hydrolog 0.13.0 (`Tool.interval_estimates`, `Tool.result_view`, `Rendered`, a renderer's `None`); and 0.1.0 (tag `v0.1.0`, 2026-12-07), the first, from `chore/release-0.1.0` off `develop` (`41c7adb`), approved by the author on 2026-12-07 (the repository created for the tag and for steps F2 and S1). Repository `https://github.com/Daldek/Szkarpawa`; tools pin `git+https://github.com/Daldek/Szkarpawa@v0.4.0` (REL-5.1). Step F1 of Nogat's plan `docs/plans/2026-12-06-computation-tools.md`, approved by Fable on 2026-12-06 (delegated by the author).

The author named the library on 2026-12-06 (plan, question 1): project and repository `Szkarpawa` (`Daldek/Szkarpawa`), distribution and import `szkarpawa`, classes `SzkarpawaError` and `SzkarpawaWarning`. The library is never a standalone tool (no CLI, MCP or REST of its own, always a dependency of the computation tools), so it takes the name of a distributary of the Vistula delta, like the Nogat. The author, on whether the library is ever a tool of its own: „Jezeli nie, to podoba mi sie nazwa Szkarpawa”.

## Status

| Component | State | Note |
|---|---|---|
| Core (`Tool`, catalog, dispatch, envelope, notices, lines, formulas, attribution, settings, errors) | done | copied from Hydrolog `2199720` and made generic over a `Tool`; the tool keeps its prefix in every published name |
| CLI, MCP server, REST server | done | `szkarpawa.cli.main(tool)`, `szkarpawa.mcp`, `szkarpawa.server.create_app(tool)` with `nogat-server/1` and `nogat-job/1` |
| `computation_version` (plan C1) | done | integer ≥ 1 per command, default 1; in `commands list`, `commands schema` and every envelope beside `formula_versions` |
| Reference corpus (plan C2) | done | `szkarpawa.testing.corpus`: record, check; values compared within a per-case bound, 1e-12 or 1e-6 for a case flagged `iterative` (0.3.0) |
| Nogat copies | done | schemas and reference modules equal to Nogat `develop` `1d3340e` (2026-12-07); `result-1`, `command-list-1`, `commands-1` of N1's merge `f4f7657`, the rest unchanged since `b39f389`. Against Nogat `v0.9.0` (`99dbb61`, standard 1.9) every copy is still equal but `error_registry.json`, whose only difference is its `standard_version` (`1.8` here, `1.9` there) |
| Gate | done | `scripts/gate.sh` green on `chore/release-0.1.0` (`d26fba5`): 2,243 passed, 13 skipped, coverage 94.89 % |
| Render hooks of the command line | done | `Tool.interval_estimates`, `Tool.result_view`, `Rendered(lines, title)`, a renderer's `None`; 0.2.0 |
| A command replaced by another program's command | done | `Command.replaced_by`, `Tool.listed_commands()`, `replaced_notice` ([ADR 001](decisions/001-a-command-replaced-by-another-programs-command.md), issue #2): Hydrolog `0.14.0`'s aliases of ECO-108; 0.4.0 |

## Next

- [x] F2 (Hydrolog `0.13.0`) and S1 (Statystyk `0.1.0`) pin `v0.3.0`; Meteorolog `0.1.0` too.
- [x] `v0.4.0`, approved by the author on 2026-12-08.
- [x] In this order the pin-only patches Statystyk `0.2.1`, Meteorolog `0.1.1` and Oceanolog `0.1.1`, then Hydrolog `0.14.0` (step H1), all on 2026-12-08: one environment holds one Szkarpawa, so a tool that installs `0.4.0` cannot sit beside another that pins `0.3.0`. Oceanolog `0.2.0` and Hydrolog `0.14.2` pin `v0.4.0` too, and so does Koga's `develop`.
- [x] Nogat's release set `v0.9.0` (2026-12-13) installs Szkarpawa `v0.4.0` with Hydrolog `v0.14.2`, Statystyk `v0.2.1` and Meteorolog `v0.1.1`.
- [ ] Copy `error_registry.json` again from Nogat's standard 1.9 and regenerate `src/szkarpawa/_errors.py` (`STANDARD_VERSION`), a change for the next release.
