# NogatCore: progress

Version `0.1.0.dev0` on `develop` (REL-1.1); not released. The repository is local (`~/workspace/NogatCore`), with no remote: its name is a proposal of Nogat's plan `docs/plans/2026-12-06-computation-tools.md` (question 1), awaiting the author. Step F1 of that plan, approved by Fable on 2026-12-06 (delegated by the author).

## Status

| Component | State | Note |
|---|---|---|
| Core (`Tool`, catalog, dispatch, envelope, notices, lines, formulas, attribution, settings, errors) | done | copied from Hydrolog `2199720` and made generic over a `Tool`; the tool keeps its prefix in every published name |
| CLI, MCP server, REST server | done | `nogat_core.cli.main(tool)`, `nogat_core.mcp`, `nogat_core.server.create_app(tool)` with `nogat-server/1` and `nogat-job/1` |
| `computation_version` (plan C1) | done | integer ≥ 1 per command, default 1; in `commands list`, `commands schema` and every envelope beside `formula_versions` |
| Reference corpus (plan C2) | done | `nogat_core.testing.corpus`: record, check, the bounded 1e-12 case for dependency updates |
| Nogat copies | done | schemas and reference modules of Nogat `b39f389`; `result-1`, `command-list-1`, `commands-1` of the unmerged `a911119`: copy again from N1's merge |
| Gate | done | `scripts/gate.sh` green on `87fd2f9`: 2,243 passed, 13 skipped, coverage 94.89 % |

## Next

- [ ] The author names the repository and creates its remote (plan, question 1).
- [ ] After N1 merges in Nogat: copy the three agent schemas again from `develop`; release `0.1.0` and tag `v0.1.0` with the author's approval.
- [ ] Confirm that coverage leaves out the verbatim Nogat copies `nogat_formulas.py` and `nogat_logging.py` (Nogat's suite tests them); without it the floor fails at about 79.5 %.
- [ ] F2 (Hydrolog `0.13.0` on nogat-core) after H0; the list of what Hydrolog removes and declares is in the plan's Results.
