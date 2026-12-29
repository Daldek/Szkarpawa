# Changelog

All notable changes to Szkarpawa. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/) (Nogat REL-1.1).

## [0.9.1] - 2026-12-29

Update public servers to this release.

### The server: no text of an unexpected failure in an answer

- An unexpected failure answered with the text of its exception, in which a path or
  another detail of the server could stand; a file the server could not read answered
  `io_error` with its whole path. Both now answer `internal_error` with one fixed
  sentence and `details.error_id`, in a route, a job's result and the calls of `commands
  batch`; `details.exception` is no longer there.
- The server's application log has the traceback under that `error_id`. Until now it had
  none for a failure of a command.
- The errors a caller can act on keep their message and `hint`, but name the server's
  files without their directories (a key file open to others, a path outside the allowed
  directories).
- The command line and the MCP server over stdio are unchanged.

### The server: a bound on the memory of request bodies

- A body with more than 1,500,000 values is refused before it is parsed
  (`validation_error`, `too_many_elements`). A body of the largest size with a time and a reading
  per row stays within it.
- Bodies above 64 KiB are parsed one after another, a queued run keeps the text of its
  options, not the objects, and at most two bodies above 1 MiB are held at one time. One
  that gets no place in 30 s answers `429 rate_limited`, `large_bodies`, with
  `Retry-After`; one that does not arrive in 120 s `validation_error`, `body_timeout`.

### The server: a bound on the memory of job results

- The results of ended jobs take 64 MiB together, as text. Above it the oldest result goes
  first, whatever its age: `/jobs/<id>/result` then answers `not_found`, `job_expired`,
  while the job itself stays its hour. The last result always stays.

### The server: a bound on the memory of answers

- The server passes the text of the worker's answer on instead of parsing it, sends at
  most 64 MiB of answers above 1 MiB at one time (another gets `429 rate_limited`,
  `large_answers`, with `Retry-After`) and refuses a result above 32 MiB
  (`validation_error`, `result_too_large`).

### The server: a bound on the work of a call

- `szkarpawa.check_work(option, count, maximum, what)`: an operation counts the work a
  call asks for and refuses too much of it (`validation_error`, `too_much_work`, with the
  `count` and the `maximum`), only for a client of a server. The command line, Python and
  MCP over stdio have no such limit: there the computer is the caller's own.

### The server: a worker, not the server, ends when memory runs out

- On Linux a worker asks to be the first process ended (`oom_score_adj` 1000). It is
  replaced, its run answers `internal_error`, and the server, its jobs and its other runs
  go on. A systemd unit needs `OOMPolicy=continue` for it; the default stops the unit.

## [0.9.0] - 2026-12-27

### The Polish texts of the command line

- A command is „polecenie” in the help, the errors and the commands `commands list`, `schema` and `guide`, as in the applications and
  the handbook; it was „komenda”. A tool's interface snapshot changes with it.
- Errors read more plainly: „poprawnym plikiem JSON”, „nie ma strefy czasowej” with an example, what NaN is refused for.

### The data model: where a result comes from (Nogat DAT-7.1)

- The envelope of a run that read files has `provenance.inputs`: the option of each file,
  its SHA-256 and what its reader knows of it. A tool's readers say the provider, the
  dataset, the version, the variable and the unit with `describe_input`.
- `PROVENANCE.json` stands beside every CSV a command writes, one entry per file. The plan
  of `--check` lists it, and a file of that name and another kind is a `conflict`.

### The units table (Nogat CMP-4.3)

- `szkarpawa.nogat_formulas.UNITS` has `degC d`, a temperature summed over days.

### A broken settings file is told

- A `nogat.toml` that is not valid TOML, not UTF-8 or cannot be read was an empty one without
  a word, so a tool worked with its default directory of data. The defaults hold as before,
  with the new notice `settings_file_ignored` and its `problem`.

### The catalog: labels of the options (Nogat AGI-2.3)

- `Tool.option_labels` gives the options names for a person, English and Polish, by option
  or by command and option. `commands schema` writes them as `label` and `i18n.pl.label`,
  which a form shows in place of the option's name. The framework labels its own options. A
  label of no option of the catalog is a `ValueError`.
- The copy of Nogat's `commands-1` knows the field.

### The command line: one convention (Nogat AGI §3)

- `commands schema` has computation version 4 and `commands batch` 3: their errors change,
  the first gives the labels of the options and the second the provenance of each call.

## [0.8.1] - 2026-12-26

### The data model: readers take the old and the new names (Nogat DAT)

- `read_field`, `unknown_fields` and `vertical_crs` read a document by the shared names of
  the data model: the present name first, then the ones it replaces (DAT-1.1, DAT-5.2).
  Two names that hold different values are `data_error`, `names_disagree`.
- `notify` puts a warning among the notices of the running command, from any reader of a
  tool. New notices: `unknown_field` (DAT-6.1) and `assumed_utc` (DAT-3.2).
- `szkarpawa.testing.schemas`, public: `with_both_names` makes the schema that accepts a
  renamed field under either name (AGI-4.1).
- The units table (`szkarpawa.nogat_formulas.UNITS`) has the volumes `dam3` and `hm3`, and
  the speeds `km/h` and `kn` (the knot).
- `szkarpawa.schemas.vocabulary`: the copy of Nogat's `vocabulary.json`. The other copies
  are those of standard 1.14; `nogat-handoff/1` takes both forms.

## [0.8.0] - 2026-12-25

### The command line: one convention (Nogat AGI §3)

| Before | Now | To do |
|---|---|---|
| an unknown group or command: `not_found`, exit 3 | `validation_error`, exit 2, `details.reason` `unknown_command`, in every interface; `get_command` raises `InvalidParameterError` | branch on the reason, not on exit 3 |
| the last value of a repeated flag won in silence | the values of a list add up; an option of one value given twice is `validation_error`, `repeated_option` | give it once |
| `--attribution` split at commas | `Option(split=False)`: a text per flag, or a JSON array | declare it for texts that may hold a comma |
| reasons `required`, `type`, `minimum`, `maximum`, `exclusive_minimum`, `exclusive_maximum`, `choice`, `repeated` | the shared `missing_option`, `wrong_type`, `out_of_range` (the bound beside it), `not_allowed`, `repeated_option`; no complete group of `one_of` is `missing_option` | read the new reasons |
| `details.option` of an unknown flag was the flag | `option` is the name, `flag` the flag as typed, also beside other errors of an option | read `flag` |
| a flag without its value: `usage` | `missing_value` | |
| a missing file had no reason | `path_missing` | |
| `--check, --no-check` in the help | `--check`, `--force` and `--yes` are given or not; `--no-check` and `--no-force` are read and not shown, and a canonical line leaves them out | |
| `--json` and the error document with blanks | compact JSON, one line | |
| notices at the end of the readable summary | on stderr, without `--json`; `--quiet` leaves them out | read them in `notices` of `--json` |
| a readable error had a Polish title and an English text | Polish, by `details.reason`; the English text where a tool gives no Polish one | `Tool.error_texts_pl` |
| `config show`: `detail` of a setting | `name` | read `name` |
| its source `environment` | `env` | |
| its `present` of a credential | left out: `state` says it | read `state` |
| its `store` `null` in every tool | `root`, `source`, `name`, `exists`, `size_bytes` of a tool with a store | |
| an unknown `log_level` of a variable or `nogat.toml` was left out in silence | `validation_error`, `invalid_level` | repair the setting |
| `mcp` and `server` refused `--lang`, and an unknown flag was `usage` | they take every general flag; `unknown_option` | |
| a progress callback took `done`, `total` | `done`, `total`, `unit` | take a third argument |

- `parse_command` refuses `--help` and `--version` joined to another short flag too
  (`-qh`, `-qV`): it printed the help and ended the program, or read a call without its
  options.
- `szkarpawa.testing.formulas.strategies` draws the inputs of a property test as numbers
  one can measure: 6 significant digits, none smaller than a millionth of the typical
  range. `realistic` does it to inputs a test draws itself.
- `Tool.store` (`Store`) names the directory of a tool's data. `config show` then has
  the setting `root`, `resolve_setting("root", tool=...)` finds it (`--root`,
  `<TOOL>_ROOT`, `[<tool>] root`, else its directory in the data directory), and an
  option has `path_role="root"`. `root` and `output_dir` of one command exclude each
  other by themselves; `Command.at_most_one` names other such groups.
- Progress of the command line: `[i/n] unit` on stderr as each unit begins, with
  `report_progress(done, total, unit)`; `--quiet` turns it off. `commands batch` names
  the command of each call.
- The help of the program, of a group, of `mcp` and of `server` ends with examples, and an
  example names an input file by its name alone.
- `NoticeSpec.template_pl` and `SzkarpawaWarning.template_pl`: the Polish text of a notice
  for a person; every document stays in English.
- `config show` has computation version 3; the `root` of its `store` is absolute.
- `render(template, details, lang)`: in Polish a shortened list ends in Polish too.
- Old names warn everywhere (Nogat AGI-3.20): in `notices` as before, in the help of the
  command and of its group, and on stderr of a failed run, before the error document. The
  group of a command another program replaces has a help too. `cli.json` marks them
  `deprecated` with `replaced_by`, and `removed_in` where the tool has it. An option that names a path may have old names.
- `MergedOptions` (`Option.merges`): several old options that together are one new one,
  each with its own check and warning: `first_year` and `last_year`, now `years`.
- The option type `years` (`2024`, `1991-2020`, `1991-`, `2001,2010-2012`), with
  `year_bounds` for a command of one period, `year_range`, `parse_years` and `YearRange`.
- `Option.format` (`date`, `date-time`), published in the catalog.
- `szkarpawa.nogat_cli`, Nogat's checks of a program against the convention, for a tool's
  `tests/contract/test_cli_convention.py`; the other copies of Nogat's files again. A
  tool without a call that writes, reads a file or takes a box says why in `waits`.
- `commands schema` has computation version 3 and `commands batch` 2: their errors change.

### The contract suite

- `ToolContract` has one test more, `test_documents_state_no_computation_version`: a
  document that gives a command's `computation_version` as a number fails. Two released
  tools gave numbers that were one too low. To do in a tool: replace the numbers by „`<tool>
  commands schema` gives it”.

### Fixed

- **A name given twice in a JSON object is refused** (`invalid_json`, of an option
  `wrong_type`): in the options of a command, the body of a request, a line of
  `commands batch` and the files of `read_json`. The last value won in silence, while a
  repeated flag and a repeated name of a query were refused already.
- **Years of fewer than four digits are refused** (`out_of_range`): `91-` was the whole
  record and `91-2020` all of it up to 2020.
- The command that installs a missing extra (`mcp`, `server`) is right in a development version too: it
  names the commit that is installed, or `uv sync --all-extras` in a checkout; it named the
  tag of a release that did not exist.

### Changed

- The code between two releases carries the development version `0.8.0.dev0` (Nogat REL-1.1); it
  called itself 0.7.0, a release it is not. The install commands of the documents name the
  last release until the next one, and the contract suite accepts that: its tag from the CHANGELOG, or a
  commit.

## [0.7.0] - 2026-12-24

### Added

- `szkarpawa.testing.contract`: the contract suite a tool runs on itself. A class of its
  tests that inherits `ToolContract` and names the tool checks, per command, the error
  document and exit code of the command line (Nogat ERR-3, AGI-3.3), the MCP server
  against the catalog through an SDK client (AGI-5.13), the whole `openapi.json` and its
  operations and options (AGI-6.6), and the library: every public name imports and a
  consumer passes `mypy --strict` (AGI-7.1). The tool's server passes Tuga's conformance
  suite, with a file of its clients' keys and without one (AGI-6.13). It needs
  `openapi-spec-validator` and `httpx` among the tool's development dependencies. The install commands of the tool's repository are
  read too: each names a Git address with a tag or a commit, and the tool's own the
  version that runs (REL-5.1).
- The modules Szkarpawa names public beside `szkarpawa.__all__` (Nogat AGI-7.1, ECO-126):
  `szkarpawa.cli`, `.guide`, `.mcp`, `.nogat_formulas`, `.nogat_logging`, `.schemas`,
  `.server` and `szkarpawa.testing.contract`, `.corpus`, `.formulas`, `.interface`.
  `interface/library.json` lists them with their names and `docs/USAGE.md` says what each
  is for. Every other module is private; its names stay where they were.
- In `szkarpawa.__all__`: `CHECK`, `FORCE`, `CONFIG_GROUP`, `META_GROUP`, `ErrorCode`,
  `Lang` and `load_config`, which tools imported from private modules.
- In `szkarpawa.server`: the hooks of a tool's GUI, `Page`, `ServerState`,
  `error_response`, `problem`, `rest_problem`, `problem_response` and `language_of`;
  `create_app` takes the `page`.
- `Tool.public_modules`: the modules a tool names public; its `library.json` and its
  contract tests read them there.

- `<TOOL>_FRONT_KEY`, the keys of the server's clients (Nogat AGI-6.13), from
  `keys/<tool>-front.key` or the file `<TOOL>_FRONT_KEY_FILE` names: with that file every
  request but `/health` needs `Authorization: Bearer <key>` (`401`, `front_key_missing`,
  `front_key_invalid`), a client may have two keys during a change, each key is limited
  apart, no address is read, and a command that needs the run key answers `403`,
  `public_read_only`, as a route and as a job.
- The settings `port`, `hosts` and `job_limit`, in `config show` too. `<tool> server` and
  `serve` take the setting `port` where none is given.
- `Tool.port`: the default port of the tool's server, the one Nogat's registry gives it
  (HUB-2.10). `resolve_setting` takes the `Tool` as well as its name, which the default of
  `port` needs.
- `credential(tool, name)`: a tool's credential from its key file, the fixed
  `keys/<tool>-<name>.key` first, then the file `<NAME>_FILE` names (Nogat DEV-13.1).
- OpenAPI names the clients' key (`ClientKey`, HTTP `bearer`, optional for every
  operation) and the run key of `POST /jobs`, which only a keyed command needs, and lists
  `401`, `403` and `429` for every operation.
- Every answer has `X-Content-Type-Options: nosniff`.

### Changed

- **The server takes Tuga's layer** (`szkarpawa` now depends on `tuga`), which does what
  each server of the ecosystem did for itself. What changes for a server without a file of
  its clients' keys, and what to do:

  | Change | To do |
  |---|---|
  | **`<TOOL>_API_KEY` is no longer read**: set, it stops the server and `config show` (`validation_error`, `credential_in_environment`; Nogat DEV-13.1) | put the key in `~/.config/nogat/keys/<tool>-api.key`, mode `0600`, or in the file `<TOOL>_API_KEY_FILE` names, and unset the variable |
  | The run key is read once; a blank `<TOOL>_API_KEY_FILE` and a file that is missing, empty or open to others stop the start, where the server started without a key | start the server again after a change; unset a variable that names no file |
  | Requests are limited, 300 of one client in 60 s: `429 rate_limited`, `request_limit` (AGI-6.9) | a program that sends more sets `request_limit` or waits `Retry-After` |
  | Another `Host` than `localhost`, a loopback address or that of `--host` answers `403`, `invalid_host` | name a public name, a container's name or the address behind `--host 0.0.0.0` in `hosts` |
  | A write from a page of another site answers `403`, `cross_site`; a `POST` body of another type than `application/json`, or without one, `400`, `content_type` | send `Content-Type: application/json` |
  | `FORWARDED_ALLOW_IPS` takes addresses, networks and `unix`; `*` or a name stops the start | name the proxy's address or network |
  | A refusal of the layer (a key, a host, a site, a body's type, the request limit) has the fields of RFC 9457, `code`, `hint` and `details`, without `message`, `schema` and `exit_code`; OpenAPI no longer requires `message` | read `detail` |
  | A refusal for the run key or the job limit is in the language of `Accept-Language` | read `code` and `details.reason` |

- **No server has the default port 8070 any more**: each tool declares its own
  (`Tool.port`). To do: a tool on Szkarpawa names its port; an operator who relied on 8070
  opens the tool's new address, or sets `<TOOL>_PORT` or `port` in `[<tool>]`. A tool that
  declares none does not start without `--port` or the setting (`validation_error`,
  `no_default_port`), and its `config show` has an empty `port`.
- `api` of `nogat-server/1` is `{"1": "../v1"}`, relative to the document as its other
  addresses, so that it holds behind a prefix: resolve it against the document's address.
- **`config show`** (computation version 2) lists a credential once, by its name, with
  `state`, `files`, `source` and `hidden` beside `present` (Nogat DEV-18.6), not its two
  variables. `Tool.credentials` therefore names the credentials alone: an entry
  `<NAME>_FILE` is a `ValueError`. `config.json` of `interface/` has their `files` and
  its whole numbers as numbers.
- `create_app`: `job_limit` for `jobs_per_client`; new `request_limit`, `request_window`
  and `hosts`. A `Page`'s middleware is inside the layer: it does not see `/health`,
  `nogat-server/1` and the layer's refusals. A server
  with a `Page` does not limit requests, which its middleware does where it is public; with
  a file of clients' keys each key has the limit on `/api/v1/` (AGI-6.9), not on the page's
  files. It answers for the addresses of `[nogat] gui` too.
- A command that uses the network and needs the run key runs each time and is not stored;
  its answer came from the cache of a day, marked `public`.
- The hints of the missing extras `mcp` and `server` give the Git address of Szkarpawa with
  the tag of the version that runs (Nogat REL-5.1), not a bare name, which PyPI does not
  have. `require_server_extra` and `serve` take `hint=None`, the default.
- `Command` counts the blank lines between the summary, description and rules in the 600
  characters of an MCP tool's description, as DOC-1.7 does; a text of 601 to 604 characters
  no longer passes. `Command.mcp_description` is that text.
- A page of `commands schema` (every interface) ends before 20,000 characters, the
  default page of Nogat DOC-1.7, with one command at least: five commands took up to
  47,000. `limit` stays the most commands of a page and `page.next_cursor` gives the
  rest. Its `computation_version` is 2.
- `Tool.parse_command` also takes the words of a line.
- The reference corpus writes a path in the directory of its case with `/` on every
  platform, so a corpus recorded on Linux or macOS holds on Windows, also where a result
  holds a `Path`. No recorded case changes.
- An output directory in a store of Koga (`koga-store.json`) is refused like one in
  Kartograf's or Obserwator's: `conflict`, `output_in_store` (Nogat DEV-19.11).
- Nogat's files are copied again from standard 1.12: `error_registry.json` (the
  meanings of `forbidden` and `unauthorized`), `server-1`, `handoff-1`, `record-1`,
  `nogat_interface.py` and `nogat_logging.py`; the list of the copies is the one Nogat's
  `sync` generates.
- Tuga is pinned at its release tag `v0.1.0` (Nogat REL-5.3).

### Removed

- `secret`, which read a key from a variable: use `credential`. `api_key` stays, reads the
  files only and raises where it returned `None` for a file it could not use.
- `szkarpawa.server.DEFAULT_PORT`: the setting `port`.

## [0.6.0] - 2026-12-23

### Added

- `FORMULA_ERRORS` and `constraint_ranges` in `szkarpawa.__all__`, beside
  `checked_inputs`, `checked_outputs` and `JsonResultMixin`: the library API a tool's
  formula and result modules import (Nogat AGI-7.1), so that Statystyk no longer takes
  them from the private `szkarpawa._formulas` and `szkarpawa._serialization`. The
  contract tests in `tests/contract/test_library_api.py` keep their behaviour;
  `docs/USAGE.md` describes them.
- `szkarpawa.testing.interface`: the `interface/` snapshot of a tool (Nogat AGI-4.5,
  `nogat-interface/1`), written and checked with `python -m szkarpawa.testing.interface
  write|check --tool <module>:<attribute> --directory interface` or, in a tool's gate,
  `interface.assert_fresh(directory, TOOL)`: its catalog (every command, unchanged),
  command line, MCP tools, OpenAPI and routes, library, configuration defaults and
  error codes, read in this process without the machine's settings; a tool names its
  GUI's apps and its stored calls of other tools. It wraps
  `szkarpawa.nogat_interface`, a byte-for-byte copy of Nogat's reference module that
  every tool on Szkarpawa takes from here (ECO-106).
  `cli.json` also has the program `<tool>-mcp` where the package installs that script;
  any other console script of the package is an error.
- `interface/`: Szkarpawa's own snapshot, its library and error codes; the gate fails
  while it is stale (`tests/contract/test_interface_snapshot.py`).

## [0.5.0] - 2026-12-18

### Added

- `GET` and `HEAD /health` on every tool's server, the uptime check of Nogat AGI-6.11
  (standard 1.11): at the app's root (`<prefix>/health` under a host's mount prefix),
  `200` with `{"status": "ok", "app": "<tool>", "version": "<tool's version>"}` and
  `Cache-Control: no-store`, without a key, never refused by the job limit, logged as
  any request. It is answered from memory: no file, worker or provider. A tool's GUI
  (`Page`) gets it before its own routes, so a page's own `/health` is no longer
  reached. `GET /api/v1/server` and OpenAPI, which lists only `/api/v1`, are unchanged.
- `GET` and `HEAD /api/v1/docs/` on every tool's server, the kit's API page of Nogat
  AGI-6.12 (standard 1.11): Nogat's `nogat-api-docs.html` (`text/html`), which draws the
  server's `../openapi.json`, with `nogat-api-docs.js` (`text/javascript`) and
  `nogat-api-docs.css` (`text/css`) beside it, all `charset=utf-8`; `GET
  /api/v1/docs` answers `308` with `Location: docs/`. The three files are byte-for-byte
  copies of Nogat's kit 1.6.0 in `src/szkarpawa/server/nogat/`, package data read once
  and answered from memory, so the tools on Szkarpawa keep no copy of their own. They
  need no key and come with `Cache-Control: no-cache`, an `ETag` (`304` to
  `If-None-Match`) and a `Content-Security-Policy` naming no other origin. Every
  address is relative: under a host's mount prefix, a GUI's (`Page`) among them, the
  page is `<prefix>/api/v1/docs/`, before the page's own files. Another path below
  `/api/v1/docs/` stays `404 not_found`; OpenAPI lists no route of the page.

### Changed

- The working documents (progress note, plans) are kept outside the repository and the
  documentation is neutral (Nogat ECO-116, DOC-1.9). `server-1`, `job-1` and `handoff-1` of
  `src/szkarpawa/schemas/nogat/` are copied again from Nogat `0eb8fef` (standard 1.10), whose
  descriptions no longer refer to plans; nothing they validate changes.

## [0.4.0] - 2026-12-08

A command that another program's command replaces (Nogat ECO-108, issue #2), for
Hydrolog `0.14.0`'s deprecated aliases of the commands moved to Statystyk and
Meteorolog. New public API with defaults that keep every tool's catalog, interfaces
and results, so a minor (Nogat REL-1.1). An individual release by Nogat REL-2.1;
tools pin `git+https://github.com/Daldek/Szkarpawa@v0.4.0` (REL-5.1). A tool
that declares no `replaced_by` sees nothing change; its reference corpus holds as is.

### Added

- `Command.replaced_by` (default `None`): `"<program> <group> <verb>"`, the command of
  another program that replaces this one. The command still runs by its name, its
  `operation_id`, its route, as a job and in `commands batch`; every envelope carries
  first the notice `deprecated` with `name` (the command), `replacement`
  (`replaced_by`) and `removed_in` (the tool's `removed_in`), and so does `commands
  schema` of it. A replacement must name another program: a command of the same tool
  is renamed by `deprecated_names`.
- `Tool.listed_commands()`: the catalog without the replaced commands, which every
  listing uses: `list_commands`, `commands list`, `commands schema` of the catalog,
  the root and group help and `--schema` of the command line, the MCP tool list and
  its families (`--tools`), OpenAPI, the capabilities of `nogat-server/1` and the
  agent guides. A group whose every command is replaced is unknown to the help and to
  `--tools`, while its commands run by name; the suggestions for an unknown name never
  offer a replaced command. A guide whose example, block or rule names a replaced
  command stops the generator.
- `szkarpawa.catalog.dispatch.replaced_notice(tool, command)`: the notice of a
  replaced command, or `None`.

### Changed

- `Tool.commands()` still returns every command, replaced ones included (they run and
  keep their reference corpus); its documentation says so. Nothing changes for a tool
  that declares no `replaced_by`.

## [0.3.0] - 2026-12-07

The reference corpus compares values within a per-case bound, 1e-12 or 1e-6 for a
case flagged `iterative` (decided 2026-12-07): a new corpus field and a new comparison
rule, so a minor (Nogat REL-1.1). An individual release by Nogat REL-2.1; tools pin
`git+https://github.com/Daldek/Szkarpawa@v0.3.0` (REL-5.1). An unflagged corpus
recorded under 0.2.x holds as before, except that floats within the bound now pass
instead of failing as `within_bound`; nothing needs recording again.

### Added

- A case of the reference corpus may carry `"iterative": "<reason naming the
  optimizer>"`, set by the author who records it: its floats are compared at
  `ITERATIVE_BOUND` (1e-6) instead of `RELATIVE_BOUND` (1e-12). Per case only:
  `load` refuses a flag without a reason and a flag on the command; `record` keeps a
  case's flag and never sets one. `Case.bound` gives a case's bound.

### Changed

- The corpus compares, it does not reproduce bits (decided 2026-12-07): a case holds
  when its non-float values are identical and every pair of floats has
  `|a - b| <= bound * max(1, |a|, |b|)` (relative, with
  an absolute floor equal to the bound for values near zero). The stored SHA-256
  identifies the recording and is no longer compared with the current one.
  `Difference.relative` is `|a - b| / max(1, |a|, |b|)`.

### Removed

- The finding `within_bound`, which failed the check for floats within 1e-12: such a
  case now holds. `Comparison.within_bound` is replaced by `Comparison.holds(bound)`.
  Migration: a tool that matched on `within_bound` drops it; a corpus that carries
  `iterative` needs Szkarpawa 0.3.0 or later.

## [0.2.0] - 2026-12-07

The command line's render hooks that Hydrolog 0.13.0 needs, additions of
public API, so a minor (Nogat REL-1.1). An individual release by Nogat REL-2.1, the
same day as 0.1.0; tools pin `git+https://github.com/Daldek/Szkarpawa@v0.2.0`
(REL-5.1). Nothing of 0.1.0 changes: a tool that sets none of the hooks prints what it
printed.

### Added

- Hooks of the command line's human output, which Hydrolog 0.13.0 needs to keep its
  0.12.0 layouts; their defaults keep 0.1.0's output:
  - `Tool.interval_estimates`: the fields whose bounds a result's `intervals` hold;
    the generic layout shows the first level's bounds beside the first of them,
    inline as `estimate [lower–upper]` or as `ci_lower` and `ci_upper` columns of a
    long table, and the `intervals` as one line of levels and methods;
  - `Tool.result_view` (type `ResultView`): what the generic layout shows of a result
    without its `schema` and `files` (a nested document as one line); the inputs and
    `--json` are unchanged;
  - a renderer of `Tool.renderers` may return `Rendered(lines, title=False)` to print
    its lines without the title line, or `None` to leave the result to the generic
    layout; a list keeps its meaning.

## [0.1.0] - 2026-12-07

The first release of Szkarpawa, the framework of the Nogat computation tools (Nogat
ECO-106): a library with no CLI, MCP or REST interface of its own, from which a tool
(Hydrolog from 0.13.0, Statystyk, Meteorolog, Oceanolog) generates its interfaces.
A tool depends on it by this tag, `szkarpawa @
git+https://github.com/Daldek/Szkarpawa@v0.1.0` (Nogat REL-5.1). An individual
release by Nogat REL-2.1.

### Added

- The framework of the computation tools, extracted from Hydrolog's at Hydrolog
  `2199720`: a `Tool` declaration from which the Python functions of AGI-2.1, the CLI
  (`szkarpawa.cli.main`), the MCP server
  (`szkarpawa.mcp`), the REST server with `nogat-server/1` and `nogat-job/1`
  (`szkarpawa.server`) and the agent guides (`szkarpawa.guide`) are generated; the
  catalog (commands, options, dispatch, the `<tool>-result/1` envelope, catalog
  documents, command lines, notice registries), the error registry of Nogat ERR-3,
  settings of DEV-18.1, providers' lines (DEV §20) carried verbatim or by a tool's
  own type, formula specs and versions of Nogat's computation standard, typical
  ranges, plans of outputs and atomic writes. Every name a tool publishes keeps its
  prefix.
- The framework's groups of every catalog: `config show` and `commands
  list|schema|guide|batch`.
- `computation_version` per command (Nogat CMP-2.9, ECO-107), 1 by default, in
  `commands list`, `commands schema` and every envelope beside `formula_versions`.
- `szkarpawa.testing.corpus`: the reference corpus that guards the computation
  versions (record, check, `assert_corpus`, canonical form and digest, the bounded
  case of 1e-12).
- `szkarpawa.testing.formulas`: Nogat's generated tests of a formula on a tool's
  function (`as_standard`, `ERRORS`; Hydrolog's `tests/unit/_formula_checks.py`).
- `plan_json_schema(tool)`: the JSON Schema of `<tool>-plan/1`, which a tool ships
  with the schemas of its documents.
- `Command.current_options`: the options of a call under their current names.
- Nogat's schemas, error registry and reference modules as package data and modules
  (`szkarpawa.schemas`, `nogat_formulas`, `nogat_logging`; ECO-106). Coverage omits
  the two verbatim module copies (floor 80 %) and the gate checks their SHA-256
  against the listed source hashes (decided 2026-12-06).

### Changed (from Hydrolog `2199720`)

- `config show` lists the server's key (`<TOOL>_API_KEY`, `<TOOL>_API_KEY_FILE`)
  before the tool's own credentials.

### Fixed (from Hydrolog `2199720`)

- `format_command` writes a former option name as the current one, so the line that
  `parse_command` reads from a call with a former name goes back to its canonical
  form.
- The progress of `commands batch` counts its calls only: a call that reports its own
  progress no longer moves the batch's.
- A page whose lifespan fails to start leaves no worker process or temporary
  directory of the server behind.