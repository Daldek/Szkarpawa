# Szkarpawa: progress

Version `0.1.0.dev0` on `develop` (REL-1.1); not released. The repository is local (`~/workspace/Szkarpawa`), with no remote. Step F1 of Nogat's plan `docs/plans/2026-12-06-computation-tools.md`, approved by Fable on 2026-12-06 (delegated by the author).

The author named the library on 2026-12-06 (plan, question 1): project and repository `Szkarpawa` (`Daldek/Szkarpawa`), distribution and import `szkarpawa`, classes `SzkarpawaError` and `SzkarpawaWarning`. The library is never a standalone tool (no CLI, MCP or REST of its own, always a dependency of the computation tools), so it takes the name of a distributary of the Vistula delta, like the Nogat. The author, on whether the library is ever a tool of its own: „Jezeli nie, to podoba mi sie nazwa Szkarpawa”.

## Status

| Component | State | Note |
|---|---|---|
| Core (`Tool`, catalog, dispatch, envelope, notices, lines, formulas, attribution, settings, errors) | done | copied from Hydrolog `2199720` and made generic over a `Tool`; the tool keeps its prefix in every published name |
| CLI, MCP server, REST server | done | `szkarpawa.cli.main(tool)`, `szkarpawa.mcp`, `szkarpawa.server.create_app(tool)` with `nogat-server/1` and `nogat-job/1` |
| `computation_version` (plan C1) | done | integer ≥ 1 per command, default 1; in `commands list`, `commands schema` and every envelope beside `formula_versions` |
| Reference corpus (plan C2) | done | `szkarpawa.testing.corpus`: record, check, the bounded 1e-12 case for dependency updates |
| Nogat copies | done | schemas and reference modules equal to Nogat `develop` `1d3340e` (2026-12-07); `result-1`, `command-list-1`, `commands-1` of N1's merge `f4f7657`, the rest unchanged since `b39f389` |
| Gate | done | `scripts/gate.sh` green on `87fd2f9`: 2,243 passed, 13 skipped, coverage 94.89 % |

## Next

- [ ] The author creates the remote `Daldek/Szkarpawa`.
- [ ] After N1 merges in Nogat: copy the three agent schemas again from `develop`; release `0.1.0` and tag `v0.1.0` with the author's approval.
- [ ] F2 (Hydrolog `0.13.0` on Szkarpawa) after H0; the list of what Hydrolog removes and declares is in the plan's Results.
