# 001. A command replaced by another program's command: it runs, no listing names it

- Status: accepted
- Date: 2026-12-08
- Deciders: the coordinator of Nogat's plan `2026-12-06-computation-tools` (approved
  by Fable under the author's delegation), on the request of Hydrolog's step H1
  ([issue #2](https://github.com/Daldek/Szkarpawa/issues/2)); the release `0.4.0` waits
  for the author's approval
- Builds on: Nogat ECO-101 (the form of a deprecated alias), ECO-108 (Hydrolog's
  aliases of the commands moved to Statystyk and Meteorolog through `0.14.x`),
  CMP-2.9 (the reference corpus)

## Context

Hydrolog `0.14.0` keeps each command moved to Statystyk and Meteorolog (`stats
flood-frequency` → `statystyk series frequency`, `meteo spi` → `meteorolog climate
spi`, 15 commands) as a deprecated alias (ECO-108): the old command, its MCP tool and
its route answer with the notice `deprecated` naming the new program, its command and
`0.15.0`, and `commands list`, MCP's tool list and OpenAPI show the aliases no more.
Szkarpawa `0.3.0` could not do it: `Command.deprecated_names` names a command of the
same tool and group, and every command of `Tool.commands()` is listed by every
interface, through the one enumeration that also resolves a call.

## Decision

1. **`Command.replaced_by`** (default `None`) names the command of another program
   that replaces the command, as its command line names it (`"statystyk series
   frequency"`); a command of the same tool is renamed by `deprecated_names`.
2. **It runs as before**: by its name, its `operation_id`, its route, as a job and in
   `commands batch`. Every envelope carries first the notice `deprecated` with `name`,
   `replacement` (`replaced_by`) and `removed_in` (`Tool.removed_in`), the notice of
   ECO-101's form; `commands schema` of it describes it with the notice.
3. **No listing names it.** `Tool.listed_commands()` is the catalog without it, and
   every listing uses it: `commands list`, `commands schema` of the catalog, the help
   and `--schema` of the command line, the MCP tool list and its families, OpenAPI,
   the capabilities of `nogat-server/1` and the agent guides. A group whose every
   command is replaced is no group of the help and no family of `--tools`, while its
   commands run by name. A guide that names a replaced command stops its generator.
4. **`Tool.commands()` keeps every command**, so the resolution, the server's routes,
   the workers and the reference corpus see the replaced ones unchanged. The notice
   is part of the corpus's canonical form (CMP-2.9 leaves out only notices' text): a
   command that starts to carry it raises its `computation_version`.

## Consequences

- Additive: a tool that sets no `replaced_by` has the same catalog, documents and
  results; Statystyk, Meteorolog and Oceanolog pass unchanged on it.
- Hydrolog `0.14.0` declares its 15 aliases with `replaced_by` and `removed_in`
  `"0.15.0"`; `0.15.0` deletes them.
- A tool that installs Szkarpawa `0.4.0` beside another that pins `0.3.0` cannot share
  one environment: the tools that Hydrolog depends on re-pin by tag (pin-only
  patches), in the order Szkarpawa, Statystyk, Meteorolog, Oceanolog, Hydrolog.

## Rejected alternatives

- **`deprecated_names` across groups and tools**: a former name is a name of the same
  command in the same tool; a command of another program is not this command.
- **`agent_tool=False`**: it also takes away the MCP call, and the CLI's help and
  `commands list` would still list the command.
- **Leaving the notice `deprecated` out of the corpus**: CMP-2.9 names what the
  canonical form leaves out (notices' text, the providers' lines); a further rule
  needs a Nogat decision.
