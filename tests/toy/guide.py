"""The agent guide of the toy tool: its texts and the place of its templates."""

from __future__ import annotations

from nogat_core import Flow, Guide, Step

GUIDE = Guide(
    templates=("tests.toy", "_data", "agents"),
    group_titles={
        "calc": "Arithmetic",
        "files": "Files",
        "slow": "Slow runs",
        "net": "The toy provider",
        "config": "Effective settings",
        "commands": "The command catalog and this guide",
    },
    compact_groups={"files": "write a text to a file or read the keys of a JSON file"},
    principles=(
        "**Discover, do not guess:** `{cmd:commands list}` lists the commands, "
        "`{cmd:commands schema}` (option `{opt:command}`) gives the options.",
        "**Check, then write:** a command that writes takes `{opt:output}`, "
        "`{opt:check}` and `{opt:force}`.",
        "**Errors by code:** decide by `code`, `details.option` and `details.reason`.",
    ),
    error_advice={
        "internal_error": "bug in the toy: report command, options, version",
        "validation_error": "wrong or missing option: fix `details.option` (`hint`)",
        "not_found": "unknown command (`details.suggestions`) or input file",
        "conflict": "output file exists: another `output` or `force`",
        "source_unavailable": "the toy provider did not answer: retry later",
        "data_error": "malformed input file: see `details.path`, `details.reason`",
        "io_error": "output cannot be written: check `details.path`",
        "forbidden": "path outside allowed directories (`details.allowed_dirs`)",
        "calculation_error": "valid input, no result: change the data",
        "cancelled": "interrupted (Ctrl+C): nothing half written; run again",
        "terminated": "ended by SIGTERM: nothing half written; run again",
    },
    example=("calc add", {"a": 1.5, "b": 2}),
    block_commands=(
        ("commands list", {}),
        ("commands schema", {"command": "calc add"}),
        ("calc add", {"a": 1.5, "b": 2}),
    ),
    flows=(
        Flow(
            "A ratio of a sum",
            "Adds two numbers and divides the sum.",
            (
                Step("the sum (`result.sum`).", "calc add", {"a": 1, "b": 2}),
                Step(
                    "the ratio (`result.ratio`).",
                    "calc divide",
                    {"numerator": 3, "denominator": 1.5},
                ),
                Step("another tool's line.", external="other show --json"),
            ),
        ),
    ),
    external_tools=("other",),
    paths_url="https://example.org/toy/paths",
)
"""The guide of the toy tool."""
