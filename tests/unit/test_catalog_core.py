"""Tests of the catalog core: declarations, a tool's catalog, lookup, documents,
validation, running and the envelope.

Ported from Hydrolog's ``tests/unit/test_catalog_core.py`` to the toy tool
(:mod:`tests.toy`). The private commands of the tests (``demo run``, ``toy_demo_run``)
call the operations of this module, which record what they were given.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib
import inspect
import json
import math
import os
import threading
import time
import types
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest

import szkarpawa.catalog.config as config_group
from szkarpawa import (
    CalculationError,
    Command,
    CommandResult,
    Document,
    FileRecord,
    ForbiddenPathError,
    InvalidParameterError,
    Item,
    Notice,
    OperationOutput,
    Option,
    OutputError,
    RangeCheck,
    RestRoute,
    SzkarpawaError,
    Tool,
    call_allowed_dirs,
    capture_warnings,
    current_tool,
    input_schema,
    load_tool,
)
from szkarpawa.catalog.dispatch import resolve_command
from szkarpawa.catalog.envelope import sha256_file
from szkarpawa.catalog.groups import collect_commands
from szkarpawa.catalog.spec import (
    MCP_DESCRIPTION_MAX_CHARS,
    SUMMARY_MAX_CHARS,
    TOOL_NAME_MAX_CHARS,
    operation_id_of,
)
from tests.toy import TOOL
from tests.toy.registry import RANGES

CALLS: list[dict[str, Any]] = []
"""The keyword arguments of every call of :func:`echo_operation`."""
SEEN: list[tuple[Tool | None, tuple[str, ...] | None]] = []
"""What :func:`context_operation` and :func:`nested_operation` saw: the running tool
and the allowed directories of the call."""


# --- operations of the private commands -----------------------------------------------


def echo_operation(**kwargs: Any) -> dict[str, Any]:
    """Return its keyword arguments; record the call."""
    CALLS.append(kwargs)
    return dict(kwargs)


def context_operation() -> dict[str, Any]:
    """Record the running tool and the allowed directories of the call."""
    SEEN.append((current_tool(), call_allowed_dirs()))
    return {}


def nested_operation() -> dict[str, Any]:
    """Run a command of another tool, then record what this run sees."""
    OTHER.run_command(OTHER_CONTEXT, {})
    SEEN.append((current_tool(), call_allowed_dirs()))
    return {}


def noisy_operation(*, distance_km: float) -> OperationOutput:
    """Return an OperationOutput with a notice."""
    return OperationOutput(
        result={"time_min": distance_km * 10.0},
        notices=(Notice("warning", "outside_applicability", "the distance is large"),),
    )


def writing_operation(*, out: str, text: str = "hello") -> OperationOutput:
    """Write a file and report it through the OperationOutput wrapper."""
    Path(out).write_text(text, encoding="utf-8")
    return OperationOutput(result={"chars": len(text)}, files=(out,))


class FileResult:
    """A result that reports its file through the ``output_files()`` protocol."""

    def __init__(self, path: str) -> None:
        self.path = path

    def output_files(self) -> list[str]:
        return [self.path, self.path]

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path}


def protocol_operation(*, out: str) -> FileResult:
    """Write a file and return a result exposing ``output_files()``."""
    Path(out).write_bytes(b"\x00\x01binary")
    return FileResult(out)


def ghost_file_operation(*, out: str) -> OperationOutput:
    """Report an output file that was never written."""
    return OperationOutput(result={}, files=(out,))


def warning_operation(*, distance_km: float) -> OperationOutput:
    """Warn twice about the same thing and report it as a notice."""
    text = f"distance_km={distance_km} is outside the typical range"
    with capture_warnings() as notices:
        warnings.warn(text, UserWarning, stacklevel=2)
        warnings.warn(text, UserWarning, stacklevel=2)
    return OperationOutput(result={"ok": True}, notices=notices)


def failing_operation(*, distance_km: float) -> dict[str, Any]:
    """Fail like a computation that cannot be done."""
    raise CalculationError("no convergence", details={"iterations": 50})


def nan_operation(*, distance_km: float | None = None) -> dict[str, Any]:
    """Return a result with NaN, a tuple and a path."""
    return {"value": float("nan"), "pair": (1, 2), "path": Path("/x/y")}


# --- declarations of the tests --------------------------------------------------------


def _command(operation: str = "echo_operation", **overrides: Any) -> Command:
    fields: dict[str, Any] = {
        "name": "demo run",
        "operation_id": "toy_demo_run",
        "summary": "Demo.",
        "summary_pl": "Demo PL.",
        "description": "Demo description.",
        "description_pl": "Opis demonstracyjny.",
        "function": f"{__name__}.{operation}",
        "options": (),
        "result_schema": "toy-demo-run/1",
        "examples": ({},),
    }
    fields.update(overrides)
    fields.setdefault("example_results", tuple({} for _ in fields["examples"]))
    return Command(**fields)


def _opt(name: str, type_: Any, **kwargs: Any) -> Option:
    if type_ == "choice" and "meanings" not in kwargs:
        kwargs["meanings"] = {c: f"Meaning {c}" for c in kwargs.get("choices", ())}
        kwargs["meanings_pl"] = {c: f"Znaczenie {c}" for c in kwargs["meanings"]}
    if type_ == "path" and "path_role" not in kwargs:
        kwargs["path_role"] = "input"
    return Option(name, type_, f"Description {name}", f"Opis {name}", **kwargs)


def _tool(**overrides: Any) -> Tool:
    fields: dict[str, Any] = {
        "name": "toy",
        "title": "Toy",
        "version": "1.0.0",
        "package": "tests.toy",
        "ref": "tests.toy:TOOL",
        "summary": "A tool of the tests.",
        "summary_pl": "Narzędzie testów.",
        "groups": (),
    }
    fields.update(overrides)
    return Tool(**fields)


OTHER = _tool(name="other", title="Other", ref=f"{__name__}:OTHER")
"""Another tool, whose command an operation of the toy runs."""
OTHER_CONTEXT = _command(
    "context_operation", operation_id="other_demo_run", result_schema="other-demo-run/1"
)

RICH = _command(
    options=(
        _opt("distance_km", "number", required=True, exclusive_minimum=0, unit="km"),
        _opt("count", "integer", minimum=0, maximum=100),
        _opt("method", "choice", choices=("fast", "exact"), default="fast"),
        _opt("verbose", "boolean"),
        _opt("label", "string"),
        _opt("values", "number_list", minimum=0),
        _opt("dates", "string_list"),
        _opt("items", "object_list"),
        _opt("record", "object"),
        _opt("input_file", "path"),
        _opt("out", "path", path_role="output"),
        _opt("check", "boolean"),
        _opt("ratio", "number", default=0.5, minimum=0, maximum=1, unit="m/m"),
    ),
)

SERIES = _command(
    options=(
        _opt("values", "number_list"),
        _opt("dates", "string_list"),
        _opt("input_file", "path"),
        _opt("value_column", "string"),
    ),
    one_of=(("values", "dates"), ("input_file", "value_column")),
)

LEVELS = _command(
    options=(
        _opt(
            "levels",
            "number_or_list",
            default=0.95,
            exclusive_minimum=0,
            exclusive_maximum=1,
        ),
    ),
)


def _percent() -> Option:
    """A list of percentages in the open interval (0, 100)."""
    return _opt("levels", "number_list", exclusive_minimum=0, exclusive_maximum=100)


def _invalid(command: str | Command, options: Any) -> InvalidParameterError:
    with pytest.raises(InvalidParameterError) as caught:
        TOOL.validate_command(command, options)
    return caught.value


@pytest.fixture(autouse=True)
def _clear_records() -> Iterator[None]:
    CALLS.clear()
    SEEN.clear()
    yield
    CALLS.clear()
    SEEN.clear()


# --- declarations ---------------------------------------------------------------------


class TestOptionDeclaration:
    """Declaration checks of ``Option``: each bad declaration differs from a good one
    in one field."""

    def test_flag_is_kebab_case_of_the_name(self):
        assert _opt("channel_length_km", "number").flag == "--channel-length-km"

    @pytest.mark.parametrize("name", ["Length", "1km", "length-km", "", "class", "a b"])
    def test_bad_names_are_rejected(self, name):
        """Names are snake_case identifiers that are not Python keywords."""
        with pytest.raises(ValueError):
            _opt(name, "number")

    def test_unknown_type_is_rejected(self):
        with pytest.raises(ValueError):
            _opt("x", "float")

    def test_choices_belong_to_choice_options_only(self):
        """A choice needs unique choices; other types must not have them."""
        assert _opt("m", "choice", choices=("a", "b")).choices == ("a", "b")
        with pytest.raises(ValueError):
            _opt("m", "choice")
        with pytest.raises(ValueError):
            _opt("m", "string", choices=("a",))
        with pytest.raises(ValueError):
            _opt("m", "choice", choices=("a", "a"))

    def test_bounds_belong_to_numeric_options_only(self):
        """Bounds are consistent and only on numbers."""
        _opt("n", "number", minimum=1, maximum=5)
        _opt("n", "number", exclusive_minimum=0, exclusive_maximum=100)
        with pytest.raises(ValueError):
            _opt("s", "string", minimum=1)
        with pytest.raises(ValueError):
            _opt("n", "number", minimum=0, exclusive_minimum=0)
        with pytest.raises(ValueError):
            _opt("n", "number", minimum=5, maximum=1)
        with pytest.raises(ValueError):
            _opt("n", "number", maximum=100, exclusive_maximum=100)
        for lower in ({"minimum": 100}, {"exclusive_minimum": 100}, {"minimum": 101}):
            with pytest.raises(ValueError):
                _opt("n", "number", exclusive_maximum=100, **lower)
        with pytest.raises(ValueError):
            _opt("s", "string", exclusive_maximum=1)

    def test_path_role_is_required_for_paths_and_forbidden_elsewhere(self):
        """A path is an input or an output; no other type has a role."""
        with pytest.raises(ValueError):
            Option("p", "path", "Path", "Ścieżka")
        with pytest.raises(ValueError):
            _opt("p", "path", path_role="both")
        with pytest.raises(ValueError):
            _opt("n", "number", path_role="output")

    def test_only_output_paths_write(self):
        assert _opt("o", "path", path_role="output").writes is True
        assert _opt("i", "path", path_role="input").writes is False

    def test_every_choice_needs_a_meaning_in_both_languages(self):
        """Meanings cover exactly the choices (they feed the catalog document)."""
        with pytest.raises(ValueError):
            Option("m", "choice", "D", "O", choices=("a", "b"), meanings={"a": "x"})
        with pytest.raises(ValueError):
            Option(
                "m",
                "choice",
                "D",
                "O",
                choices=("a",),
                meanings={"a": "x"},
                meanings_pl={"a": "x", "b": "y"},
            )
        with pytest.raises(ValueError):
            Option(
                "m",
                "choice",
                "D",
                "O",
                choices=("a",),
                meanings={"a": " "},
                meanings_pl={"a": "x"},
            )
        with pytest.raises(ValueError):
            _opt("n", "number", meanings={"a": "x"})

    def test_required_option_cannot_have_default(self):
        _opt("n", "number", required=True)
        with pytest.raises(ValueError):
            _opt("n", "number", required=True, default=1)

    def test_invalid_default_is_rejected_at_declaration(self):
        """A default that violates the option's own rules fails at import time."""
        with pytest.raises(ValueError):
            _opt("m", "choice", choices=("a", "b"), default="c")
        with pytest.raises(ValueError):
            _opt("n", "number", minimum=0, default=-1)

    def test_empty_descriptions_are_rejected(self):
        with pytest.raises(ValueError):
            Option("x", "number", "Description", " ")
        with pytest.raises(ValueError):
            Option("x", "number", "", "Opis")

    def test_choices_must_be_non_empty_strings(self):
        with pytest.raises(ValueError):
            _opt("m", "choice", choices=("a", ""))

    def test_bounds_must_be_finite_numbers(self):
        """NaN, infinity and booleans are not bounds."""
        for bound in (math.nan, math.inf, True):
            with pytest.raises(ValueError):
                _opt("n", "number", minimum=bound)
            with pytest.raises(ValueError):
                _opt("n", "number", exclusive_maximum=bound)

    def test_unit_must_not_be_empty(self):
        with pytest.raises(ValueError):
            _opt("n", "number", unit="")

    def test_former_names_are_other_snake_case_names(self):
        """A former name (ECO-101) is a name of its own."""
        option = _opt("new_name", "number", deprecated_names=("old_name", "older"))
        assert option.deprecated_flags == ("--old-name", "--older")
        for old in (["old_name"], ("Old",), ("new_name",), ("old", "old"), ("class",)):
            with pytest.raises(ValueError):
                _opt("new_name", "number", deprecated_names=old)


class TestCommandDeclaration:
    """Declaration checks of ``Command``."""

    def test_group_and_subcommand(self):
        command = _command(
            name="stats flood-frequency", operation_id="toy_stats_flood_frequency"
        )
        assert (command.group, command.subcommand) == ("stats", "flood-frequency")
        assert command.families == ("stats",)
        assert command.tool == "toy"

    def test_a_command_another_program_replaces_names_it(self):
        command = _command(replaced_by="abacus demo run-it")
        assert command.replaced_by == "abacus demo run-it"
        assert _command().replaced_by is None

    @pytest.mark.parametrize(
        "replacement",
        ["", "abacus", "abacus demo", "Abacus demo run", "abacus demo run extra", 42],
    )
    def test_a_replacement_is_a_program_and_its_command(self, replacement):
        with pytest.raises(ValueError, match="replaced_by"):
            _command(replaced_by=replacement)

    def test_a_command_of_the_same_tool_is_renamed_not_replaced(self):
        with pytest.raises(ValueError, match="deprecated_names"):
            _command(replaced_by="toy demo other")

    @pytest.mark.parametrize(
        "name",
        ["kirpich", "tc  kirpich", "TC kirpich", "tc kirpich extra", "tc ki_rpich"],
    )
    def test_bad_names_are_rejected(self, name):
        """A name is ``<group> <command>`` in lowercase."""
        with pytest.raises(ValueError):
            _command(name=name, operation_id=operation_id_of("toy", name))

    def test_operation_id_must_be_the_prefix_and_the_snake_case_of_the_name(self):
        assert _command(name="demo run-it", operation_id="toy_demo_run_it")
        for operation_id in ("demo_run_it", "toy_demo_run-it", "toy_demo_runit"):
            with pytest.raises(ValueError):
                _command(name="demo run-it", operation_id=operation_id)

    @pytest.mark.parametrize("prefix", ["Toy", "1toy", "to-y", ""])
    def test_the_prefix_of_the_operation_id_is_a_tool_name(self, prefix):
        with pytest.raises(ValueError):
            _command(operation_id=f"{prefix}_demo_run")

    def test_the_result_schema_carries_the_prefix_of_the_operation_id(self):
        """The prefix is the command's tool; a tool checks it is its own name."""
        other = _command(
            operation_id="other_demo_run", result_schema="other-demo-run/1"
        )
        assert other.tool == "other"
        with pytest.raises(ValueError):
            _command(result_schema="other-demo-run/1")
        with pytest.raises(ValueError):
            _command(operation_id="other_demo_run")

    @pytest.mark.parametrize(
        "schema", ["", "demo-run/1", "toy-demo/0", "toy-demo", "toy-Demo/1", "toy_x/1"]
    )
    def test_result_schema_format(self, schema):
        """The domain schema id is ``<tool>-<kind>/<n>``."""
        with pytest.raises(ValueError):
            _command(result_schema=schema)

    def test_operation_id_length_limit(self):
        """MCP tool names have at most 48 characters."""
        fits = "x" * (TOOL_NAME_MAX_CHARS - len("toy_demo_"))
        _command(name=f"demo {fits}", operation_id=f"toy_demo_{fits}")
        with pytest.raises(ValueError):
            _command(name=f"demo {fits}x", operation_id=f"toy_demo_{fits}x")

    def test_summary_length_limit(self):
        """Summaries are one line of at most ``SUMMARY_MAX_CHARS`` characters."""
        _command(summary="x" * SUMMARY_MAX_CHARS)
        with pytest.raises(ValueError):
            _command(summary="x" * (SUMMARY_MAX_CHARS + 1))
        with pytest.raises(ValueError):
            _command(summary_pl="a\nb")

    @pytest.mark.parametrize(
        "function",
        ["calc_add", "tests.toy.operations:calc_add", "a b.c", ".x", "x."],
    )
    def test_function_path_format(self, function):
        """The function is a dotted path ``package.module.function``."""
        with pytest.raises(ValueError):
            _command(function=function)

    def test_an_example_is_required_with_one_result_excerpt_each(self):
        with pytest.raises(ValueError):
            _command(examples=(), example_results=())
        with pytest.raises(ValueError):
            _command(examples=({}, {}), example_results=({},))
        with pytest.raises(ValueError):
            _command(example_results=([1],))

    def test_rules_exist_in_both_languages(self):
        _command(rules=("Do it.",), rules_pl=("Zrób to.",))
        with pytest.raises(ValueError):
            _command(rules=("Do it.",), rules_pl=())

    def test_errors_are_unique_registry_codes(self):
        assert _command(errors=("not_found", "conflict")).errors == (
            "not_found",
            "conflict",
        )
        for errors in (("nonsense",), ("conflict", "conflict"), ("internal_error",)):
            with pytest.raises(ValueError):
                _command(errors=errors)

    def test_the_mcp_description_has_a_size_budget(self):
        """The text an MCP client reads: the blank lines between its parts count."""
        rules = {"rules": ("Do it.",), "rules_pl": ("Zrób to.",)}
        room = MCP_DESCRIPTION_MAX_CHARS - len("Demo.\n\n\n\nDo it.")
        full = _command(description="x" * room, **rules)
        assert len(full.mcp_description) == MCP_DESCRIPTION_MAX_CHARS
        with pytest.raises(ValueError):
            _command(description="x" * (room + 1), **rules)

    def test_core_family(self):
        """A core command belongs to its group and to ``core``."""
        assert _command(core=True).families == ("demo", "core")

    def test_a_command_that_is_no_agent_tool_has_no_family(self):
        assert _command(agent_tool=False).families == ()
        with pytest.raises(ValueError):
            _command(core=True, agent_tool=False)

    def test_effects_derive_from_the_path_roles(self):
        """A command that writes a file is a destructive replace; others are pure."""
        pure = _command(options=(_opt("i", "path"),))
        assert pure.writes is False
        assert pure.effects.read_only is True
        assert pure.effects.writes == "none"
        assert pure.effects.destructive is False
        assert pure.effects.network is False
        assert pure.check is None
        writing = _command(
            options=(_opt("o", "path", path_role="output"), _opt("check", "boolean"))
        )
        assert writing.writes is True
        assert writing.effects.read_only is False
        assert writing.effects.writes == "replace"
        assert writing.effects.destructive is True
        assert writing.check == "demo run"
        assert _command(network=True).effects.network is True

    def test_a_writing_command_has_a_boolean_check(self):
        """``check`` asks for the plan, so every command that writes has it."""
        with pytest.raises(ValueError):
            _command(options=(_opt("o", "path", path_role="output"),))
        with pytest.raises(ValueError):
            _command(options=(_opt("check", "string"),))

    def test_the_server_flags(self):
        """``long`` and ``rest_key`` are booleans of a command the server serves."""
        assert _command(long=True, rest_key=True).long is True
        assert _command(served=False).rest is None
        for flags in (
            {"long": "yes"},
            {"served": 1},
            {"rest_key": "no"},
            {"served": False, "long": True},
            {"served": False, "rest_key": False},
        ):
            with pytest.raises(ValueError):
                _command(**flags)

    def test_the_route_of_a_command_on_its_server(self):
        """``GET`` when every option but a path is a scalar, ``POST`` otherwise."""
        scalar = _command(options=(_opt("a", "number"), _opt("p", "path")))
        assert scalar.rest == RestRoute("GET", "/api/v1/demo/run", False)
        listed = _command(options=(_opt("v", "number_list"),), rest_key=True)
        assert listed.rest == RestRoute("POST", "/api/v1/demo/run", True)

    @pytest.mark.parametrize("version", [0, -1, 1.5, True, "2", None])
    def test_the_computation_version_is_an_integer_from_one(self, version):
        with pytest.raises(ValueError):
            _command(computation_version=version)

    def test_the_computation_version_is_one_by_default(self):
        assert _command().computation_version == 1
        assert _command(computation_version=7).computation_version == 7

    def test_option_names_must_be_unique(self):
        with pytest.raises(ValueError):
            _command(options=(_opt("a", "number"), _opt("a", "string")))

    def test_options_must_be_a_tuple_of_options(self):
        """Lists would be mutable inside a frozen declaration."""
        with pytest.raises(ValueError):
            _command(options=[_opt("a", "number")])
        with pytest.raises(ValueError):
            _command(options=({"name": "a"},))

    def test_one_of_needs_two_groups_of_declared_options(self):
        options = (_opt("a", "number"), _opt("b", "number"), _opt("c", "number"))
        _command(options=options, one_of=(("a",), ("b", "c")))
        with pytest.raises(ValueError):
            _command(options=options, one_of=(("a",),))
        with pytest.raises(ValueError):
            _command(options=options, one_of=(("a",), ("zzz",)))
        with pytest.raises(ValueError):
            _command(options=options, one_of=(("a",), ()))
        with pytest.raises(ValueError):
            _command(options=options, one_of=(("a", "a"), ("b",)))

    def test_required_option_cannot_be_in_one_of(self):
        """A required option is always present, so it cannot select an alternative."""
        options = (_opt("a", "number", required=True), _opt("b", "number"))
        with pytest.raises(ValueError):
            _command(options=options, one_of=(("a",), ("b",)))

    def test_examples_are_mappings_of_declared_options(self):
        _command(options=(_opt("a", "number"),), examples=({"a": 1},))
        with pytest.raises(ValueError):
            _command(options=(_opt("a", "number"),), examples=({"b": 1},))
        with pytest.raises(ValueError):
            _command(options=(_opt("a", "number"),), examples=([1],))

    def test_descriptions_must_not_be_empty(self):
        with pytest.raises(ValueError):
            _command(description_pl=" ")
        with pytest.raises(ValueError):
            _command(description="")

    def test_option_lookup_by_name(self):
        command = _command(options=(_opt("a", "number"),))
        assert command.option("a").type == "number"
        with pytest.raises(KeyError):
            command.option("zzz")

    def test_typical_range_inputs_are_options_or_fields_of_a_record(self):
        """A value comes from an option, or from a field of an ``object`` option."""
        number = (_opt("x", "number"),)
        _command(options=number, typical_ranges=(RangeCheck("m", "x", ("x",)),))
        _command(options=number, typical_ranges=(RangeCheck("m", "x", result="n"),))
        with pytest.raises(ValueError):
            _command(options=number, typical_ranges=(RangeCheck("m", "x", ("y",)),))
        with_record = (*number, _opt("record", "object"))
        check = RangeCheck("m", "x", inputs=("x", "field_of_the_record"))
        assert _command(options=with_record, typical_ranges=(check,)).typical_ranges
        with pytest.raises(ValueError):
            _command(options=number, typical_ranges=("m.x",))
        with pytest.raises(ValueError):
            _command(options=number, typical_ranges=[RangeCheck("m", "x", ("x",))])

    def test_former_names_are_names_of_the_same_group(self):
        command = _command(deprecated_names=("demo go", "demo walk"))
        assert command.deprecated_operation_ids == ("toy_demo_go", "toy_demo_walk")
        assert [route.path for route in command.deprecated_routes] == [
            "/api/v1/demo/go",
            "/api/v1/demo/walk",
        ]
        assert _command(deprecated_names=("demo go",), served=False).rest is None
        assert (
            _command(deprecated_names=("demo go",), served=False).deprecated_routes
            == ()
        )
        long_name = "x" * TOOL_NAME_MAX_CHARS
        for old in (
            ["demo go"],
            ("other go",),
            ("demo run",),
            ("demo go", "demo go"),
            ("demo Go",),
            (f"demo {long_name}",),
        ):
            with pytest.raises(ValueError):
                _command(deprecated_names=old)

    def test_the_former_names_of_options_are_names_of_none_other(self):
        with pytest.raises(ValueError):
            _command(
                options=(
                    _opt("a", "number", deprecated_names=("old",)),
                    _opt("b", "number", deprecated_names=("old",)),
                )
            )
        with pytest.raises(ValueError):
            _command(
                options=(
                    _opt("a", "number", deprecated_names=("b",)),
                    _opt("b", "number"),
                )
            )

    def test_former_result_fields_are_pairs_of_other_names(self):
        assert _command(deprecated_result_fields=(("total", "sum"),))
        for fields in (
            [("total", "sum")],
            (("sum", "sum"),),
            (("total",),),
            (("total", ""),),
        ):
            with pytest.raises(ValueError):
                _command(deprecated_result_fields=fields)


# --- the catalog of a tool ------------------------------------------------------------


def _group_module(name: str, *commands: Command) -> types.ModuleType:
    module = types.ModuleType(name)
    module.COMMANDS = tuple(commands)  # type: ignore[attr-defined]
    return module


def _named(name: str, **overrides: Any) -> Command:
    return _command(name=name, operation_id=operation_id_of("toy", name), **overrides)


def _groups(tool: Tool) -> list[str]:
    return list(dict.fromkeys(command.group for command in tool.commands()))


class TestGroups:
    """Collection of group modules (``collect_commands``)."""

    def test_commands_follow_module_order_then_name(self):
        """Groups keep the given order; commands inside are sorted by name."""
        zebra = _group_module("zebra", _named("zz b"), _named("zz a"))
        alpha = _group_module("alpha", _named("aa y"), _named("aa x-y"))
        names = [c.name for c in collect_commands([zebra, alpha], tool="toy")]
        assert names == ["zz a", "zz b", "aa x-y", "aa y"]

    def test_group_must_not_be_split_over_modules(self):
        one = _group_module("one", _named("demo a"))
        two = _group_module("two", _named("demo b"))
        with pytest.raises(ValueError):
            collect_commands([one, two], tool="toy")

    def test_module_must_hold_one_group(self):
        mixed = _group_module("mixed", _named("aa x"), _named("bb x"))
        with pytest.raises(ValueError):
            collect_commands([mixed], tool="toy")

    def test_duplicate_command_is_rejected(self):
        module = _group_module("dup", _named("demo a"), _named("demo a"))
        with pytest.raises(ValueError):
            collect_commands([module], tool="toy")

    def test_a_former_name_is_a_name_of_the_catalog(self):
        """A former name cannot be another command's name, current or former."""
        renamed = _named("demo a", deprecated_names=("demo old",))
        for other in (
            _named("demo old"),
            _named("demo b", deprecated_names=("demo old",)),
        ):
            with pytest.raises(ValueError):
                collect_commands([_group_module("dup", renamed, other)], tool="toy")

    def test_module_without_commands_is_rejected(self):
        """A group module exports a non-empty ``COMMANDS`` tuple of commands."""
        for module in (
            types.ModuleType("empty"),
            _group_module("empty"),
            _group_module("strings", "demo a"),  # type: ignore[arg-type]
        ):
            with pytest.raises(ValueError):
                collect_commands([module], tool="toy")

    def test_a_module_may_declare_its_commands_for_the_tool(self):
        """The framework's groups give their commands for the tool's name."""
        module = types.ModuleType("framework")

        def commands(tool: str) -> tuple[Command, ...]:
            return (
                _command(
                    operation_id=f"{tool}_demo_run", result_schema=f"{tool}-demo-run/1"
                ),
            )

        module.commands = commands  # type: ignore[attr-defined]
        (command,) = collect_commands([module], tool="other")
        assert command.operation_id == "other_demo_run"

    def test_a_command_with_the_prefix_of_another_tool_is_rejected(self):
        module = _group_module(
            "foreign",
            _command(operation_id="other_demo_run", result_schema="other-demo-run/1"),
        )
        assert collect_commands([module], tool="other")
        with pytest.raises(ValueError):
            collect_commands([module], tool="toy")

    def test_modules_are_given_by_name_or_as_objects(self):
        from szkarpawa.catalog import meta

        by_name = collect_commands(["szkarpawa.catalog.meta"], tool="toy")
        assert by_name == collect_commands([meta], tool="toy")

    def test_unknown_module_name_is_an_import_error(self):
        """A name without a module fails loudly instead of being skipped."""
        with pytest.raises(ModuleNotFoundError):
            collect_commands(["no_such_group"], tool="toy")


class TestTool:
    """The declaration of a tool and the checks of its catalog."""

    @pytest.mark.parametrize("name", ["Toy", "1toy", "to-y", "to_y", "", "toy "])
    def test_a_bad_name_is_refused(self, name):
        assert _tool().name == "toy"
        with pytest.raises(ValueError):
            _tool(name=name)

    @pytest.mark.parametrize(
        "ref", ["tests.toy", "tests.toy:", ":TOOL", "tests.toy:TO OL", "tests.toy:a.b"]
    )
    def test_a_bad_ref_is_refused(self, ref):
        with pytest.raises(ValueError):
            _tool(ref=ref)

    def test_a_credential_is_named_not_the_variable_of_its_file(self):
        with pytest.raises(ValueError, match="'CDSAPI_KEY', not 'CDSAPI_KEY_FILE'"):
            _tool(credentials=("CDSAPI_KEY_FILE",))

    def test_the_groups_are_a_tuple(self):
        with pytest.raises(ValueError):
            _tool(groups=["tests.toy.files"])

    def test_the_names_carry_the_tool_prefix(self):
        assert (TOOL.env_prefix, TOOL.env("lang"), TOOL.env("API_KEY")) == (
            "TOY_",
            "TOY_LANG",
            "TOY_API_KEY",
        )
        assert TOOL.schema("result") == "toy-result/1"

    def test_a_tool_without_groups_has_the_framework_commands(self):
        commands = _tool(name="other").commands()
        assert [command.name for command in commands] == [
            "config show",
            "commands batch",
            "commands guide",
            "commands list",
            "commands schema",
        ]
        assert {command.tool for command in commands} == {"other"}
        assert {command.result_schema.split("-")[0] for command in commands} == {
            "other"
        }

    def test_the_framework_groups_are_appended_config_then_commands(self):
        tool = _tool(groups=("tests.toy.files", "tests.toy.slow"))
        assert _groups(tool) == ["files", "slow", "config", "commands"]

    def test_a_framework_group_stays_where_the_tool_lists_it(self):
        assert _groups(TOOL) == [
            "calc",
            "legacy",
            "files",
            "slow",
            "net",
            "config",
            "view",
            "commands",
        ]
        first = _tool(groups=("szkarpawa.catalog.meta", "tests.toy.files"))
        assert _groups(first) == ["commands", "files", "config"]

    def test_a_command_of_another_tool_is_refused(self):
        with pytest.raises(ValueError):
            _tool(name="other", groups=("tests.toy.files",)).commands()

    def test_a_typical_range_missing_from_the_table_is_refused(self):
        """``calc divide`` and ``calc scale`` check ranges of the toy's table."""
        assert _tool(groups=("tests.toy.calc",), ranges=RANGES).commands()
        with pytest.raises(ValueError):
            _tool(groups=("tests.toy.calc",)).commands()
        with pytest.raises(ValueError):
            _tool(groups=("tests.toy.calc",), ranges=RANGES[:1]).commands()

    def test_a_catalog_without_a_required_command_is_refused(self, monkeypatch):
        """Every catalog has ``commands list``, ``commands schema`` and ``config
        show``: a group ``config`` without ``config show`` is refused."""

        def without_show(tool: str) -> tuple[Command, ...]:
            return (
                _command(
                    name="config view",
                    operation_id=f"{tool}_config_view",
                    result_schema=f"{tool}-config/1",
                ),
            )

        monkeypatch.setattr(config_group, "commands", without_show)
        with pytest.raises(ValueError):
            _tool().commands()

    def test_load_tool_imports_the_declaration(self):
        assert load_tool("tests.toy:TOOL") is TOOL
        assert load_tool(OTHER.ref) is OTHER
        with pytest.raises(TypeError):
            load_tool("tests.toy:__version__")
        with pytest.raises(ModuleNotFoundError):
            load_tool("tests.no_such_module:TOOL")
        with pytest.raises(AttributeError):
            load_tool("tests.toy:NO_SUCH_TOOL")


class TestLookup:
    """``get_command`` and ``resolve_command``, also by a former name."""

    def test_catalog_is_ordered_by_group_then_name(self):
        commands = TOOL.commands()
        for group in {c.group for c in commands}:
            names = [c.name for c in commands if c.group == group]
            assert names == sorted(names)

    def test_lookup_by_name_and_operation_id(self):
        assert TOOL.get_command("commands list") is TOOL.get_command(
            "toy_commands_list"
        )

    def test_lookup_ignores_extra_whitespace(self):
        assert TOOL.get_command("  commands   schema ").name == "commands schema"

    def test_unknown_command_is_refused_with_suggestions(self):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.get_command("commands lst")
        error = caught.value
        assert error.code == "validation_error"
        assert error.details["reason"] == "unknown_command"
        assert error.details["command"] == "commands lst"
        assert "commands list" in error.details["suggestions"]
        assert error.hint

    def test_unknown_command_without_similar_names(self):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.get_command("zzzzzz qqqqqq")
        assert caught.value.details["suggestions"] == []
        assert caught.value.hint

    def test_non_string_name_is_a_validation_error(self):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.get_command(42)  # type: ignore[arg-type]
        assert caught.value.details["reason"] == "wrong_type"

    @pytest.mark.parametrize(
        ("old", "current"),
        [("calc plus", "calc add"), ("toy_calc_plus", "toy_calc_add")],
    )
    def test_a_former_name_finds_the_command_with_the_notice_deprecated(
        self, old, current
    ):
        """A former name or ``operation_id`` names the current one of its kind."""
        command, notice = resolve_command(TOOL, old)
        assert command is TOOL.get_command("calc add")
        assert TOOL.get_command(old) is command
        assert notice is not None
        assert (notice.level, notice.code) == ("warning", "deprecated")
        assert notice.details == {
            "name": old,
            "replacement": current,
            "removed_in": TOOL.removed_in,
        }

    def test_a_current_name_gives_no_notice(self):
        assert resolve_command(TOOL, "calc add")[1] is None
        assert resolve_command(TOOL, "toy_calc_add")[1] is None

    def test_the_former_names_are_never_listed(self):
        listed = TOOL.list_commands().to_dict()["commands"]
        names = {entry["name"] for entry in listed}
        names |= {entry["operation_id"] for entry in listed}
        assert not names & {"calc plus", "toy_calc_plus"}
        (entry,) = TOOL.command_schema("calc plus").to_dict()["commands"]
        assert entry["name"] == "calc add"
        assert [option["name"] for option in entry["options"]] == ["a", "b"]

    @pytest.mark.parametrize(
        "name", ["calc sum", "toy_calc_sum", "legacy mean", "toy_legacy_mean"]
    )
    def test_a_replaced_command_is_found_but_never_listed(self, name):
        """It runs by its name and id; no listing names it (ECO-108)."""
        command = TOOL.get_command(name)
        assert command.replaced_by is not None
        assert command in TOOL.commands()
        assert command not in TOOL.listed_commands()
        listed = TOOL.list_commands().to_dict()["commands"]
        assert name not in {e["name"] for e in listed} | {
            e["operation_id"] for e in listed
        }

    def test_the_listed_commands_are_the_catalog_without_the_replaced_ones(self):
        assert TOOL.listed_commands() == tuple(
            c for c in TOOL.commands() if c.name not in ("calc sum", "legacy mean")
        )

    def test_an_unknown_name_is_never_answered_by_a_replaced_one(self):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.get_command("calc sums")
        assert "calc sum" not in caught.value.details["suggestions"]
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.get_command("legacy means")
        assert "legacy mean" not in caught.value.details["suggestions"]


# --- documents ------------------------------------------------------------------------


class TestCommandSchema:
    """The ``toy-commands/1`` document and the input schema."""

    def test_command_schema_describes_one_command(self):
        document = TOOL.command_schema("calc add")
        assert isinstance(document, Document)
        data = document.to_dict()
        assert data["schema"] == "toy-commands/1"
        assert data["tool"] == "toy"
        assert data["version"] == TOOL.version
        assert [c["name"] for c in data["commands"]] == ["calc add"]

    def test_lookup_by_operation_id_and_instance(self):
        """The three ways to name a command give one document."""
        by_name = TOOL.command_schema("calc add").to_dict()
        assert TOOL.command_schema("toy_calc_add").to_dict() == by_name
        assert TOOL.command_schema(TOOL.get_command("calc add")).to_dict() == by_name

    def test_unknown_command_is_refused(self):
        with pytest.raises(InvalidParameterError):
            TOOL.command_schema("no such")

    def test_machine_output_has_no_language_parameter(self):
        """Machine output is English only (AGI-9.2)."""
        with pytest.raises(TypeError):
            TOOL.command_schema("calc add", lang="pl")  # type: ignore[call-arg]

    def test_document_serializes_to_json_text_and_back(self):
        document = TOOL.command_schema(RICH)
        assert json.loads(document.to_json()) == document.to_dict()
        assert "\n  " in document.to_json(indent=2)

    def test_to_dict_is_a_copy(self):
        document = TOOL.command_schema(RICH)
        document.to_dict()["commands"].clear()
        assert len(document.to_dict()["commands"]) == 1

    def test_entry_describes_an_option_of_each_kind(self):
        entry = TOOL.command_schema(RICH).to_dict()["commands"][0]
        assert entry["name"] == "demo run"
        assert entry["operation_id"] == "toy_demo_run"
        assert entry["function"] == f"{__name__}.echo_operation"
        assert entry["summary"] == "Demo."
        assert entry["description"] == "Demo description."
        assert entry["result"] == {"schema": "toy-demo-run/1", "cardinality": "single"}
        assert entry["computation_version"] == 1
        assert entry["rest"] == {
            "method": "POST",
            "path": "/api/v1/demo/run",
            "key": False,
        }
        options = {item["name"]: item for item in entry["options"]}
        assert options["distance_km"] == {
            "name": "distance_km",
            "type": "number",
            "unit": "km",
            "required": True,
            "exclusive_minimum": 0,
            "description": "Description distance_km",
            "i18n": {"pl": {"description": "Opis distance_km"}},
        }
        assert options["count"]["type"] == "integer"
        assert (options["count"]["min"], options["count"]["max"]) == (0, 100)
        assert options["method"]["default"] == "fast"
        assert options["method"]["enum"] == [
            {"value": "fast", "meaning": "Meaning fast"},
            {"value": "exact", "meaning": "Meaning exact"},
        ]
        assert options["method"]["i18n"]["pl"]["enum"] == {
            "fast": "Znaczenie fast",
            "exact": "Znaczenie exact",
        }
        assert options["values"]["type"] == "array"
        assert options["values"]["items"] == "number"
        assert options["record"]["type"] == "object"
        assert options["input_file"]["path_role"] == "input"
        assert options["out"]["path_role"] == "output"

    def test_polish_texts_are_in_i18n_only(self):
        entry = TOOL.command_schema(RICH).to_dict()["commands"][0]
        assert entry["i18n"]["pl"] == {
            "summary": "Demo PL.",
            "description": "Opis demonstracyjny.",
            "rules": [],
        }
        assert "Opis" not in json.dumps(
            {k: v for k, v in entry.items() if k not in ("i18n", "options")}
        )

    def test_effects_check_and_families_derive_from_the_declaration(self):
        entry = TOOL.command_schema(RICH).to_dict()["commands"][0]
        assert entry["effects"] == {
            "read_only": False,
            "writes": "replace",
            "idempotent": True,
            "network": False,
            "destructive": True,
        }
        assert entry["check"] == "demo run"
        assert entry["families"] == ["demo"]
        pure = TOOL.command_schema(SERIES).to_dict()["commands"][0]
        assert pure["effects"]["read_only"] is True
        assert pure["effects"]["writes"] == "none"
        assert pure["check"] is None

    def test_the_computation_version_is_published(self):
        (divide,) = TOOL.command_schema("calc divide").to_dict()["commands"]
        assert divide["computation_version"] == 2
        raised = TOOL.command_schema(_command(computation_version=5)).to_dict()
        assert raised["commands"][0]["computation_version"] == 5

    def test_alternative_options_are_marked_and_listed(self):
        entry = TOOL.command_schema(SERIES).to_dict()["commands"][0]
        assert entry["one_of"] == [["values", "dates"], ["input_file", "value_column"]]
        marked = {o["name"] for o in entry["options"] if o.get("one_of")}
        assert marked == {"values", "dates", "input_file", "value_column"}

    def test_examples_carry_the_call_and_the_result_excerpt(self):
        command = _command(
            options=(_opt("values", "number_list"),),
            examples=({"values": (1, 2)},),
            example_results=({"n": 2},),
        )
        entry = TOOL.command_schema(command).to_dict()["commands"][0]
        assert entry["examples"] == [
            {"call": "toy demo run --values 1,2", "result": {"n": 2}}
        ]
        options = {item["name"]: item for item in entry["options"]}
        assert options["values"]["examples"] == [[1, 2]]

    def test_catalog_documents_are_strict_json(self):
        """The whole catalog serializes without NaN or odd types."""
        json.dumps(
            [TOOL.command_schema(c).to_dict() for c in TOOL.commands()],
            allow_nan=False,
        )

    def test_input_schema_per_option_type(self):
        """Every option type maps to its JSON Schema form."""
        schema = input_schema(RICH)
        props = schema["properties"]
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert schema["required"] == ["distance_km"]
        assert "oneOf" not in schema
        assert props["distance_km"] == {
            "type": "number",
            "exclusiveMinimum": 0,
            "description": "Description distance_km [km]",
        }
        assert props["count"]["type"] == "integer"
        assert (props["count"]["minimum"], props["count"]["maximum"]) == (0, 100)
        assert props["method"] == {
            "type": "string",
            "enum": ["fast", "exact"],
            "description": "Description method",
            "default": "fast",
        }
        assert props["verbose"]["type"] == "boolean"
        assert props["label"] == {
            "type": "string",
            "minLength": 1,
            "description": "Description label",
        }
        assert props["values"]["type"] == "array"
        assert props["values"]["items"] == {"type": "number", "minimum": 0}
        assert props["values"]["minItems"] == 1
        assert props["dates"]["items"] == {"type": "string", "minLength": 1}
        assert props["items"]["items"] == {"type": "object"}
        assert props["record"]["type"] == "object"
        assert props["input_file"]["x-toy-type"] == "path"
        assert "x-toy-writes" not in props["input_file"]
        assert props["out"]["x-toy-writes"] is True
        assert props["ratio"]["default"] == 0.5

    def test_the_keywords_of_a_path_carry_the_prefix_of_the_command(self):
        other = _command(
            operation_id="other_demo_run",
            result_schema="other-demo-run/1",
            options=(_opt("input_file", "path"),),
        )
        assert input_schema(other)["properties"]["input_file"]["x-other-type"] == "path"

    def test_input_schema_language_selects_descriptions_only(self):
        pl = input_schema(RICH, "pl")["properties"]
        en = input_schema(RICH, "en")["properties"]
        assert pl["count"]["description"] == "Opis count"
        assert en["count"]["description"] == "Description count"

        def strip(props: dict[str, Any]) -> str:
            return json.dumps(
                [
                    {k: v for k, v in item.items() if k != "description"}
                    for item in props.values()
                ]
            )

        assert strip(pl) == strip(en)

    def test_unit_is_not_repeated_when_the_text_names_it(self):
        """The unit is appended in brackets only when the description lacks it."""
        option = Option("x", "number", "Length [km]", "Długość [km]", unit="km")
        assert option.json_schema("pl", tool="toy")["description"] == "Długość [km]"
        assert option.json_schema("en", tool="toy")["description"] == "Length [km]"
        bare = Option("x", "number", "Length", "Długość", unit="km")
        assert bare.json_schema("pl", tool="toy")["description"] == "Długość [km]"

    def test_exclusive_maximum_is_the_items_exclusive_upper_bound(self):
        schema = _percent().json_schema(tool="toy")
        assert schema["items"] == {
            "type": "number",
            "exclusiveMinimum": 0,
            "exclusiveMaximum": 100,
        }
        command = _command(options=(_percent(),))
        (option,) = TOOL.command_schema(command).to_dict()["commands"][0]["options"]
        assert (option["exclusive_minimum"], option["exclusive_maximum"]) == (0, 100)
        assert "max" not in option

    def test_one_of_becomes_one_required_group_per_alternative(self):
        schema = input_schema(SERIES)
        assert schema["oneOf"] == [
            {"required": ["values", "dates"]},
            {"required": ["input_file", "value_column"]},
        ]
        assert "required" not in schema

    def test_examples_are_included_as_json(self):
        command = _command(
            options=(_opt("values", "number_list"),), examples=({"values": (1, 2)},)
        )
        assert input_schema(command)["examples"] == [{"values": [1, 2]}]

    def test_schemas_are_valid_json_schema_and_accept_their_examples(self):
        """Valid 2020-12 schemas that accept the examples of every command."""
        for command in TOOL.commands():
            schema = input_schema(command)
            jsonschema.Draft202012Validator.check_schema(schema)
            validator = jsonschema.Draft202012Validator(schema)
            for example in schema.get("examples", []):
                assert list(validator.iter_errors(example)) == [], command.name

    def test_json_schema_and_validate_command_agree_on_a_rich_command(self):
        """Valid inputs pass both, invalid fail both."""
        validator = jsonschema.Draft202012Validator(input_schema(RICH))
        good = {"distance_km": 2.5, "count": 75, "method": "exact", "values": [0, 1.5]}
        assert validator.is_valid(good)
        TOOL.validate_command(RICH, good)
        for bad in (
            {"distance_km": 0},
            {"distance_km": 1, "count": 101},
            {"distance_km": 1, "method": "x"},
            {"distance_km": 1, "values": []},
            {"distance_km": 1, "unknown": 1},
            {},
        ):
            assert not validator.is_valid(bad), bad
            with pytest.raises(InvalidParameterError):
                TOOL.validate_command(RICH, bad)


class TestListCommands:
    """``list_commands``: the summary list, whole or paged."""

    def test_whole_catalog_without_limit(self):
        data = TOOL.list_commands().to_dict()
        assert data["schema"] == "toy-command-list/1"
        assert (data["tool"], data["version"]) == ("toy", TOOL.version)
        assert [c["name"] for c in data["commands"]] == [
            c.name for c in TOOL.listed_commands()
        ]
        assert "page" not in data
        assert sorted(data["commands"][0]) == [
            "check",
            "computation_version",
            "families",
            "name",
            "operation_id",
            "read_only",
            "rest",
            "summary",
        ]

    def test_every_entry_carries_the_computation_version_of_its_command(self):
        listed = TOOL.list_commands().to_dict()["commands"]
        versions = {entry["name"]: entry["computation_version"] for entry in listed}
        declared = {c.name: c.computation_version for c in TOOL.listed_commands()}
        assert versions == declared
        assert versions["calc divide"] == 2

    def test_pages_cover_the_catalog_exactly_once(self):
        total = len(TOOL.listed_commands())
        names: list[str] = []
        cursor = None
        pages = 0
        while True:
            data = TOOL.list_commands(limit=3, cursor=cursor).to_dict()
            names += [c["name"] for c in data["commands"]]
            pages += 1
            assert data["page"]["total"] == total
            cursor = data["page"]["next_cursor"]
            assert data["page"]["truncated"] is (cursor is not None)
            if cursor is None:
                break
        assert names == [c.name for c in TOOL.listed_commands()]
        assert pages == -(-total // 3)

    def test_a_limit_above_the_total_gives_one_untruncated_page(self):
        total = len(TOOL.listed_commands())
        page = TOOL.list_commands(limit=total + 5).to_dict()["page"]
        assert page == {"total": total, "truncated": False, "next_cursor": None}

    @pytest.mark.parametrize("limit", [0, -1, True, 2.5, "3"])
    def test_a_bad_limit_is_a_validation_error(self, limit):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.list_commands(limit=limit)
        assert caught.value.details["option"] == "limit"

    @pytest.mark.parametrize("cursor", ["!!", "bm90LWEtbnVtYmVy", "OTk5OTk5"])
    def test_an_invalid_cursor_is_a_validation_error(self, cursor):
        """Not base64, not a number, or beyond the collection."""
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.list_commands(limit=3, cursor=cursor)
        assert caught.value.details["option"] == "cursor"
        assert caught.value.details["reason"] == "invalid_cursor"


# --- validation -----------------------------------------------------------------------


class TestValidateCommand:
    """``validate_command``: types, bounds, choices, defaults, one_of, former names."""

    def test_normalizes_and_applies_defaults_in_catalog_order(self):
        result = TOOL.validate_command(RICH, {"count": 75, "distance_km": 3})
        assert result == {
            "distance_km": 3.0,
            "count": 75,
            "method": "fast",
            "ratio": 0.5,
        }
        assert list(result) == ["distance_km", "count", "method", "ratio"]
        assert isinstance(result["distance_km"], float)

    def test_none_counts_as_not_given(self):
        result = TOOL.validate_command(
            RICH, {"distance_km": 1, "count": None, "method": None}
        )
        assert result == {"distance_km": 1.0, "method": "fast", "ratio": 0.5}

    def test_unknown_option(self):
        """An undeclared option is named, with the allowed ones and a hint."""
        error = _invalid(RICH, {"distance_km": 1, "distnce_km": 2})
        assert error.code == "validation_error"
        assert error.details["option"] == "distnce_km"
        assert error.details["reason"] == "unknown_option"
        assert "distance_km" in error.details["allowed"]
        assert error.hint

    def test_command_without_options_rejects_any_option(self):
        error = _invalid(_command(), {"x": 1})
        assert error.details["allowed"] == []
        assert error.hint

    def test_options_must_be_a_mapping(self):
        error = _invalid(RICH, [1, 2])
        assert error.details == {
            "option": "options",
            "reason": "wrong_type",
            "expected": "object",
        }

    def test_missing_required_option(self):
        """A required option that is absent (or ``None``) fails."""
        for options in ({}, {"distance_km": None}):
            error = _invalid(RICH, options)
            assert error.details == {
                "option": "distance_km",
                "reason": "missing_option",
            }

    @pytest.mark.parametrize(
        ("option", "value", "expected"),
        [
            ("distance_km", "5", "number"),
            ("distance_km", True, "number"),
            ("distance_km", [1], "number"),
            ("count", 75.5, "integer"),
            ("count", "75", "integer"),
            ("count", False, "integer"),
            ("verbose", 1, "boolean"),
            ("verbose", "true", "boolean"),
            ("label", 5, "string"),
            ("method", 3, "string"),
            ("values", 3, "array of numbers"),
            ("values", "1,2,3", "array of numbers"),
            ("dates", "2020-01-01", "array of strings"),
            ("items", {"a": 1}, "array of objects"),
            ("record", [1], "object"),
            ("input_file", 3, "string (path)"),
        ],
    )
    def test_wrong_json_type(self, option, value, expected):
        """Wrong JSON types are ``type`` errors naming the expected type."""
        error = _invalid(RICH, {"distance_km": 1, option: value})
        assert error.details["option"] == option
        assert error.details["reason"] == "wrong_type"
        assert error.details["expected"] == expected
        assert "got" in error.details

    def test_bool_is_not_a_number(self):
        assert _invalid(RICH, {"distance_km": True}).details["reason"] == "wrong_type"
        error = _invalid(RICH, {"distance_km": 1, "count": True})
        assert error.details["reason"] == "wrong_type"

    def test_integer_accepts_integral_float_and_returns_int(self):
        """JSON ``75.0`` is an integer in JSON Schema; it normalizes to ``int``."""
        result = TOOL.validate_command(RICH, {"distance_km": 1, "count": 75.0})
        assert result["count"] == 75
        assert type(result["count"]) is int

    def test_number_accepts_int_and_numpy_scalars(self):
        """Python callers may pass NumPy numbers."""
        result = TOOL.validate_command(
            RICH, {"distance_km": np.float32(2.5), "count": np.int64(70)}
        )
        assert result["distance_km"] == 2.5
        assert type(result["distance_km"]) is float
        assert type(result["count"]) is int

    @pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
    def test_non_finite_numbers_are_rejected(self, value):
        error = _invalid(RICH, {"distance_km": value})
        assert error.details["reason"] == "not_finite"
        json.dumps(error.details, allow_nan=False)

    @pytest.mark.parametrize("value", [math.nan, math.inf])
    def test_non_finite_values_are_rejected_for_integers_too(self, value):
        error = _invalid(RICH, {"distance_km": 1, "count": value})
        assert (error.details["option"], error.details["reason"]) == (
            "count",
            "not_finite",
        )

    def test_boolean_values(self):
        """Both booleans are valid and kept; defaults of ``False`` are applied."""
        validate = TOOL.validate_command
        assert validate(RICH, {"distance_km": 1, "verbose": True})["verbose"] is True
        assert validate(RICH, {"distance_km": 1, "verbose": False})["verbose"] is False
        flag = _command(options=(_opt("quiet", "boolean", default=False),))
        assert validate(flag, {}) == {"quiet": False}

    def test_exclusive_minimum(self):
        error = _invalid(RICH, {"distance_km": 0})
        assert error.details == {
            "option": "distance_km",
            "reason": "out_of_range",
            "exclusive_minimum": 0,
            "value": 0.0,
        }
        assert TOOL.validate_command(RICH, {"distance_km": 1e-9})["distance_km"] == 1e-9

    def test_exclusive_maximum(self):
        """The exclusive upper bound itself is invalid, also as a list item."""
        command = _command(options=(_percent(),))
        error = _invalid(command, {"levels": [50, 100]})
        assert error.details == {
            "option": "levels",
            "reason": "out_of_range",
            "index": 1,
            "exclusive_maximum": 100,
            "value": 100.0,
        }
        assert TOOL.validate_command(command, {"levels": [99.9]}) == {"levels": [99.9]}

    def test_inclusive_bounds(self):
        """Bounds are inclusive; the details name the violated one."""
        assert TOOL.validate_command(RICH, {"distance_km": 1, "count": 0})["count"] == 0
        high = TOOL.validate_command(RICH, {"distance_km": 1, "count": 100})
        assert high["count"] == 100
        low = _invalid(RICH, {"distance_km": 1, "count": -1})
        assert (low.details["reason"], low.details["minimum"]) == ("out_of_range", 0)
        above = _invalid(RICH, {"distance_km": 1, "count": 101})
        assert (above.details["reason"], above.details["maximum"]) == (
            "out_of_range",
            100,
        )
        assert above.details["value"] == 101

    def test_choice(self):
        """A value outside the choices lists the allowed values."""
        error = _invalid(RICH, {"distance_km": 1, "method": "Fast"})
        assert error.details["reason"] == "not_allowed"
        assert error.details["allowed"] == ["fast", "exact"]
        assert error.details["value"] == "Fast"

    def test_blank_string_and_path_are_empty(self):
        for option in ("label", "input_file"):
            error = _invalid(RICH, {"distance_km": 1, option: "   "})
            assert error.details["option"] == option
            assert error.details["reason"] == "empty"

    def test_long_offending_values_are_truncated_in_details(self):
        """Details stay small: a huge string is cut, not echoed back whole."""
        error = _invalid(RICH, {"distance_km": 1, "method": "x" * 5000})
        assert len(error.details["value"]) == 200
        assert error.details["value"].endswith("…")

    def test_container_values_are_reported_by_type_only(self):
        error = _invalid(RICH, {"distance_km": [1, 2, 3]})
        assert error.details["value"] == "<list>"
        assert error.details["got"] == "list"

    def test_path_with_nul_is_invalid(self):
        error = _invalid(RICH, {"distance_km": 1, "input_file": "a\0b"})
        assert error.details["reason"] == "invalid_path"

    def test_path_like_objects_become_text(self):
        """``pathlib.Path`` values become ``str``; validation does not touch disk."""
        result = TOOL.validate_command(
            RICH, {"distance_km": 1, "input_file": Path("rel/x.csv")}
        )
        assert result["input_file"] == str(Path("rel/x.csv"))

    def test_number_list(self):
        """List items are validated with the option's bounds and report their index."""
        result = TOOL.validate_command(RICH, {"distance_km": 1, "values": (0, 1.5)})
        assert result["values"] == [0.0, 1.5]
        low = _invalid(RICH, {"distance_km": 1, "values": [1, 2, -3]})
        assert low.details["reason"] == "out_of_range"
        assert low.details["index"] == 2
        wrong = _invalid(RICH, {"distance_km": 1, "values": [1, "x"]})
        assert (wrong.details["reason"], wrong.details["index"]) == ("wrong_type", 1)
        assert wrong.details["expected"] == "number"
        empty = _invalid(RICH, {"distance_km": 1, "values": []})
        assert empty.details["reason"] == "empty"

    def test_string_list_and_object_list(self):
        result = TOOL.validate_command(
            RICH,
            {
                "distance_km": 1,
                "dates": ["2020-01-01"],
                "items": [{"name": "a", "x": 1}],
            },
        )
        assert result["dates"] == ["2020-01-01"]
        assert result["items"] == [{"name": "a", "x": 1}]
        error = _invalid(RICH, {"distance_km": 1, "dates": ["2020-01-01", 5]})
        assert (error.details["reason"], error.details["index"]) == ("wrong_type", 1)
        error = _invalid(RICH, {"distance_km": 1, "items": [{"a": 1}, 7]})
        assert (error.details["reason"], error.details["index"]) == ("wrong_type", 1)
        assert error.details["expected"] == "object"

    def test_objects_are_deep_copied_json(self):
        """Objects are copied, tuples become lists, non-JSON content is rejected."""
        source = {"area_km2": 45.0, "tags": ("a", "b"), "nested": {"k": [1, 2]}}
        result = TOOL.validate_command(RICH, {"distance_km": 1, "record": source})
        assert result["record"] == {
            "area_km2": 45.0,
            "tags": ["a", "b"],
            "nested": {"k": [1, 2]},
        }
        source["nested"]["k"].append(3)  # type: ignore[index]
        assert result["record"]["nested"]["k"] == [1, 2]
        for bad in (
            {"x": object()},
            {"x": {1: 2}},
            {"x": float("nan")},
            {"x": {"y": {1}}},
        ):
            error = _invalid(RICH, {"distance_km": 1, "record": bad})
            assert error.details["option"] == "record"
            assert error.details["reason"] in ("wrong_type", "not_finite")

    def test_one_of_accepts_each_complete_group(self):
        assert TOOL.validate_command(SERIES, {"values": [1], "dates": ["2020-01-01"]})
        assert TOOL.validate_command(
            SERIES, {"input_file": "a.csv", "value_column": "Q"}
        )

    def test_one_of_none_given(self):
        """No complete group: the error names the groups and the missing option."""
        error = _invalid(SERIES, {})
        assert error.details["reason"] == "missing_option"
        assert error.details["groups"] == [
            ["values", "dates"],
            ["input_file", "value_column"],
        ]
        assert error.details["given"] == []
        assert error.details["missing"] == ["values", "dates"]
        assert error.details["option"] == "values"

    def test_one_of_partial_group_reports_what_is_missing(self):
        error = _invalid(SERIES, {"input_file": "a.csv"})
        assert error.details["missing"] == ["value_column"]
        assert error.details["option"] == "value_column"
        assert error.details["given"] == ["input_file"]

    def test_one_of_several_complete_groups(self):
        """Two complete groups at once are ambiguous: nothing is missing."""
        error = _invalid(
            SERIES,
            {
                "values": [1],
                "dates": ["2020-01-01"],
                "input_file": "a.csv",
                "value_column": "Q",
            },
        )
        assert error.details["reason"] == "one_of"
        assert error.details["option"] == "input_file"
        assert error.details["given"] == [
            "values",
            "dates",
            "input_file",
            "value_column",
        ]
        assert "missing" not in error.details

    def test_validation_is_idempotent(self):
        once = TOOL.validate_command(
            RICH, {"distance_km": 2, "count": 70.0, "values": (1, 2)}
        )
        assert TOOL.validate_command(RICH, once) == once

    def test_validation_does_not_modify_its_input(self):
        options = {"distance_km": 2, "values": [1, 2]}
        TOOL.validate_command(RICH, options)
        assert options == {"distance_km": 2, "values": [1, 2]}

    def test_catalog_command_by_name(self):
        """Catalog commands validate by name or operation id."""
        assert TOOL.validate_command("commands list", {}) == {"limit": 100}
        assert TOOL.validate_command("toy_commands_schema", {"limit": 2}) == {
            "limit": 2
        }
        with pytest.raises(InvalidParameterError):
            TOOL.validate_command("nope nope", {})

    def test_a_former_option_name_is_taken_as_the_option(self):
        expected = {"a": 1.0, "b": 2.0}
        assert TOOL.validate_command("calc add", {"a": 1, "addend": 2}) == expected
        assert TOOL.validate_command("calc plus", {"a": 1, "addend": 2}) == expected

    def test_a_former_option_name_beside_the_option_gives_the_same_value(self):
        same = TOOL.validate_command("calc add", {"a": 1, "b": 2, "addend": 2.0})
        assert same == {"a": 1.0, "b": 2.0}
        error = _invalid("calc add", {"a": 1, "b": 2, "addend": 3})
        assert error.code == "validation_error"
        assert error.details == {
            "option": "addend",
            "reason": "conflict",
            "replacement": "b",
        }

    def test_a_former_option_name_set_to_none_is_not_given(self):
        error = _invalid("calc add", {"a": 1, "addend": None})
        assert error.details == {"option": "b", "reason": "missing_option"}


class TestAtMostOne:
    """Options that exclude each other, the two places of a store among them."""

    def test_two_of_a_group_are_refused_and_one_or_none_passes(self):
        command = _command(
            options=(_opt("a", "integer"), _opt("b", "integer")),
            at_most_one=(("a", "b"),),
        )
        for options in ({}, {"a": 1}, {"b": 1}):
            TOOL.validate_command(command, options)
        assert _invalid(command, {"a": 1, "b": 2}).details["reason"] == "one_of"

    def test_a_store_and_an_output_directory_exclude_each_other(self):
        command = _command(
            options=(
                _opt("root", "path", path_role="root"),
                _opt("output_dir", "path", path_role="output"),
                _opt("force", "boolean", default=False),
                _opt("check", "boolean", default=False),
            )
        )
        error = _invalid(command, {"root": "a", "output_dir": "b"})
        assert error.details["reason"] == "one_of"
        assert command.exclusive == (("root", "output_dir"),)


class TestNumberOrList:
    """``number_or_list``: one number or a list, each form kept as given."""

    def test_a_number_stays_a_number_and_a_list_a_list(self):
        number = TOOL.validate_command(LEVELS, {"levels": 0.9})["levels"]
        assert number == 0.9
        assert type(number) is float
        both = TOOL.validate_command(LEVELS, {"levels": (0.95, 0.68)})["levels"]
        assert both == [0.95, 0.68]
        assert TOOL.validate_command(LEVELS, {"levels": [0.5]})["levels"] == [0.5]
        assert TOOL.validate_command(LEVELS, {})["levels"] == 0.95

    def test_the_bounds_hold_for_the_number_and_for_each_item(self):
        high = _invalid(LEVELS, {"levels": 1})
        assert high.details["reason"] == "out_of_range"
        assert "index" not in high.details
        low = _invalid(LEVELS, {"levels": [0.5, 0]})
        assert (low.details["reason"], low.details["index"]) == ("out_of_range", 1)
        nan = _invalid(LEVELS, {"levels": [float("nan")]})
        assert nan.details["reason"] == "not_finite"

    @pytest.mark.parametrize(
        ("value", "expected", "index"),
        [
            ("0.9", "number or array of numbers", None),
            (True, "number or array of numbers", None),
            ({"a": 0.9}, "number or array of numbers", None),
            ([0.9, "x"], "number", 1),
            ([0.9, False], "number", 1),
        ],
    )
    def test_anything_else_is_a_type_error(self, value, expected, index):
        error = _invalid(LEVELS, {"levels": value})
        assert error.details["reason"] == "wrong_type"
        assert error.details["expected"] == expected
        assert error.details.get("index") == index

    def test_an_empty_list_is_empty(self):
        assert _invalid(LEVELS, {"levels": []}).details["reason"] == "empty"

    def test_the_input_schema_accepts_both_forms_of_distinct_levels(self):
        schema = input_schema(LEVELS)
        jsonschema.Draft202012Validator.check_schema(schema)
        validator = jsonschema.Draft202012Validator(schema)
        for good in (0.95, [0.95, 0.68], [0.5]):
            assert validator.is_valid({"levels": good}), good
        for bad in (1, 0, [], [0.95, 0.95], [0.5, 1.5], "0.95"):
            assert not validator.is_valid({"levels": bad}), bad
        assert schema["properties"]["levels"]["default"] == 0.95

    def test_the_commands_document_gives_the_number_form(self):
        """commands-1 has one JSON type per option: a number, with its bounds."""
        entry = TOOL.command_schema(LEVELS).to_dict()["commands"][0]
        (option,) = entry["options"]
        assert option["type"] == "number"
        assert "items" not in option
        assert option["default"] == 0.95
        assert (option["exclusive_minimum"], option["exclusive_maximum"]) == (0, 1)


# --- running --------------------------------------------------------------------------


class TestRunCommand:
    """``run_command`` through the framework's commands and private commands."""

    def test_commands_list_through_the_catalog(self):
        """The framework's command runs end to end and returns the envelope."""
        result = TOOL.run_command("commands list", {"limit": 4})
        assert isinstance(result, CommandResult)
        assert result.command == "commands list"
        assert result.inputs == {"limit": 4}
        document = result.to_dict()
        assert document["result"]["schema"] == "toy-command-list/1"
        assert [c["name"] for c in document["result"]["commands"]] == [
            c.name for c in TOOL.listed_commands()[:4]
        ]
        assert document["page"]["total"] == len(TOOL.listed_commands())
        assert result.files == ()
        assert result.notices == ()

    def test_commands_schema_of_one_command(self):
        """The schema operation returns the document of ``command_schema``."""
        result = TOOL.run_command("commands schema", {"command": "toy_commands_list"})
        document = result.to_dict()
        expected = TOOL.command_schema("commands list").to_dict()["commands"]
        assert document["result"]["commands"] == expected
        assert "page" not in document
        assert result.inputs == {"command": "toy_commands_list", "limit": 5}

    def test_commands_schema_of_a_former_name_describes_the_command_with_a_notice(self):
        result = TOOL.run_command("commands schema", {"command": "calc plus"})
        names = [entry["name"] for entry in result.to_dict()["result"]["commands"]]
        assert names == ["calc add"]
        assert [notice.code for notice in result.notices] == ["deprecated"]

    def test_commands_schema_refuses_an_unknown_command(self):
        with pytest.raises(InvalidParameterError):
            TOOL.run_command("commands schema", {"command": "calc addd"})

    def test_run_by_command_instance_calls_the_function_with_keywords(self):
        """A private Command runs without being part of the catalog."""
        command = _command(options=(_opt("distance_km", "number", required=True),))
        result = TOOL.run_command(command, {"distance_km": 3})
        assert CALLS == [{"distance_km": 3.0}]
        assert result.result == {"distance_km": 3.0}
        assert result.command == "demo run"
        assert result.inputs == {"distance_km": 3.0}

    def test_defaults_are_passed_to_the_operation_and_recorded(self):
        command = _command(
            options=(_opt("method", "choice", choices=("a", "b"), default="b"),)
        )
        result = TOOL.run_command(command, {})
        assert CALLS == [{"method": "b"}]
        assert result.inputs == {"method": "b"}

    def test_invalid_options_never_reach_the_operation(self):
        command = _command(options=(_opt("n", "integer", minimum=1),))
        with pytest.raises(InvalidParameterError):
            TOOL.run_command(command, {"n": 0})
        assert CALLS == []

    def test_operation_errors_propagate_unchanged(self):
        """A computation error keeps its class, code and details."""
        command = _command(
            "failing_operation",
            options=(_opt("distance_km", "number", required=True),),
        )
        with pytest.raises(CalculationError) as caught:
            TOOL.run_command(command, {"distance_km": 1})
        assert caught.value.code == "calculation_error"
        assert caught.value.details == {"iterations": 50}

    def test_unimportable_operation_is_an_internal_error(self):
        """A declaration pointing nowhere is a bug, reported as ``internal_error``."""
        for function in (f"{__name__}.missing", "tests.no_such_module.f"):
            with pytest.raises(SzkarpawaError) as caught:
                TOOL.run_command(_command(function=function), {})
            assert caught.value.code == "internal_error"
            assert caught.value.details == {"function": function}

    def test_operation_that_is_not_callable(self):
        function = f"{__name__}.CALLS"
        with pytest.raises(SzkarpawaError) as caught:
            TOOL.run_command(_command(function=function), {})
        assert caught.value.code == "internal_error"
        assert caught.value.details == {"function": function}

    def test_the_computation_version_of_the_command_is_in_the_envelope(self):
        result = TOOL.run_command(_command(computation_version=4), {})
        assert result.computation_version == 4
        assert result.to_dict()["computation_version"] == 4
        divide = TOOL.run_command("calc divide", {"numerator": 3, "denominator": 1.5})
        assert divide.computation_version == 2

    def test_a_former_command_name_runs_the_command_with_its_notices_first(self):
        """The rename of the command, then those of the options, then the rest."""
        new = TOOL.run_command("calc add", {"a": 1, "b": 2}).to_dict()
        old = TOOL.run_command("calc plus", {"a": 1, "addend": 2}).to_dict()
        assert old["command"] == "calc add"
        assert old["result"] == new["result"]
        assert old["inputs"] == new["inputs"]
        assert new["notices"] == []
        assert [(n["code"], n["details"]) for n in old["notices"]] == [
            (
                "deprecated",
                {
                    "name": "calc plus",
                    "replacement": "calc add",
                    "removed_in": TOOL.removed_in,
                },
            ),
            (
                "deprecated",
                {"name": "addend", "replacement": "b", "removed_in": TOOL.removed_in},
            ),
        ]
        by_id = TOOL.run_command("toy_calc_plus", {"a": 1, "b": 2}).to_dict()
        assert by_id["notices"][0]["details"]["replacement"] == "toy_calc_add"

    @pytest.mark.parametrize(
        "called", ["calc sum", "toy_calc_sum", TOOL.get_command("calc sum")]
    )
    def test_a_replaced_command_runs_with_the_notice_deprecated_first(self, called):
        """Whatever names it, the run names the replacement and the removal."""
        replaced = TOOL.run_command(called, {"a": 1, "b": 2}).to_dict()
        own = TOOL.run_command("calc add", {"a": 1, "b": 2}).to_dict()

        assert replaced["command"] == "calc sum"
        assert replaced["result"] == {"schema": "toy-calc-sum/1", "sum": 3.0}
        assert own["result"]["sum"] == 3.0
        assert replaced["notices"] == [
            {
                "level": "warning",
                "code": "deprecated",
                "message": (
                    "'calc sum' is deprecated: use 'abacus calc add'; version "
                    f"{TOOL.removed_in} removes it."
                ),
                "details": {
                    "name": "calc sum",
                    "replacement": "abacus calc add",
                    "removed_in": TOOL.removed_in,
                },
            }
        ]

    def test_the_notice_of_a_replaced_command_precedes_the_operations_own(self):
        envelope = TOOL.run_command("legacy mean", {"values": [4, -1]}).to_dict()

        assert [n["code"] for n in envelope["notices"]][:1] == ["deprecated"]
        assert len(envelope["notices"]) > 1
        assert (
            envelope["notices"][1:]
            == (TOOL.run_command("calc mean", {"values": [4, -1]}).to_dict()["notices"])
        )

    def test_the_schema_of_a_replaced_command_describes_it_with_the_notice(self):
        envelope = TOOL.run_command(
            "commands schema", {"command": "legacy mean"}
        ).to_dict()

        (entry,) = envelope["result"]["commands"]
        assert entry["name"] == "legacy mean"
        assert [
            (n["code"], n["details"]["replacement"]) for n in envelope["notices"]
        ] == [("deprecated", "abacus series mean")]

    def test_a_tool_without_removed_in_names_no_version(self):
        tool = dataclasses.replace(TOOL, removed_in=None)

        (notice,) = tool.run_command("calc sum", {"a": 1, "b": 2}).notices

        assert notice.details["removed_in"] is None
        assert notice.message == "'calc sum' is deprecated: use 'abacus calc add'."

    def test_a_former_result_field_follows_its_new_one_with_its_value(self):
        result = TOOL.run_command("calc add", {"a": 1.5, "b": 2}).to_dict()["result"]
        assert list(result) == ["schema", "sum", "total"]
        assert result["total"] == result["sum"] == 3.5

    def test_a_former_result_field_needs_its_new_one(self):
        envelope = CommandResult(
            "demo run",
            {},
            {"a": 1, "b": 2},
            "toy-demo-run/1",
            tool="toy",
            version=TOOL.version,
            deprecated_fields=(("old_a", "a"), ("gone", "missing")),
        )
        assert envelope.to_dict()["result"] == {
            "schema": "toy-demo-run/1",
            "a": 1,
            "old_a": 1,
            "b": 2,
        }
        assert list(envelope.to_dict()["result"]) == ["schema", "a", "old_a", "b"]


class TestRunningContext:
    """``current_tool`` and ``call_allowed_dirs`` while an operation runs."""

    def test_the_tool_and_the_allowed_dirs_of_a_run(self, tmp_path):
        command = _command("context_operation")
        assert (current_tool(), call_allowed_dirs()) == (None, None)
        TOOL.run_command(command, {})
        TOOL.run_command(command, {}, allowed_dirs=[tmp_path])
        TOOL.run_command(command, {}, allowed_dirs=str(tmp_path))
        TOOL.run_command(command, {}, allowed_dirs=())
        assert [
            (TOOL, None),
            (TOOL, (str(tmp_path),)),
            (TOOL, (str(tmp_path),)),
            (TOOL, ()),
        ] == SEEN
        assert (current_tool(), call_allowed_dirs()) == (None, None)

    def test_a_run_inside_a_run_restores_the_outer_context(self, tmp_path):
        TOOL.run_command(_command("nested_operation"), {}, allowed_dirs=[tmp_path])
        assert [(OTHER, None), (TOOL, (str(tmp_path),))] == SEEN
        assert (current_tool(), call_allowed_dirs()) == (None, None)

    def test_a_failed_run_leaves_no_context(self, tmp_path):
        command = _command(
            "failing_operation",
            options=(_opt("distance_km", "number", required=True),),
        )
        with pytest.raises(CalculationError):
            TOOL.run_command(command, {"distance_km": 1}, allowed_dirs=[tmp_path])
        assert (current_tool(), call_allowed_dirs()) == (None, None)


class TestCheckCommand:
    """``check_command``: the plan of a writing command, without effects."""

    def test_the_plan_of_a_writing_command(self, tmp_path):
        target = tmp_path / "out.txt"
        result = TOOL.check_command("files write", {"text": "x", "output": str(target)})
        assert result.check is True
        assert result.inputs["check"] is True
        assert result.to_dict()["result"] == {
            "schema": "toy-plan/1",
            "targets": [
                {"option": "output", "path": str(target.resolve()), "action": "write"}
            ],
        }
        assert result.files == ()
        assert not target.exists()

    def test_a_read_only_command_has_no_check(self):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.check_command("calc add", {"a": 1, "b": 2})
        assert caught.value.details["reason"] == "no_check"
        assert caught.value.details["option"] == "check"

    def test_the_plan_keeps_the_path_policy(self, tmp_path):
        options = {"text": "x", "output": str(tmp_path / "o.txt")}
        with pytest.raises(ForbiddenPathError):
            TOOL.check_command("files write", options, allowed_dirs=())
        assert TOOL.check_command("files write", options, allowed_dirs=[tmp_path])


class TestEnvelope:
    """``CommandResult``, ``Notice``, ``Item`` and the operation return protocol."""

    def test_envelope_document(self):
        """``to_dict`` follows ``toy-result/1``."""
        command = _command(
            "noisy_operation",
            options=(_opt("distance_km", "number", required=True),),
        )
        document = TOOL.run_command(command, {"distance_km": 2.5}).to_dict()
        assert list(document) == [
            "schema",
            "tool",
            "version",
            "command",
            "check",
            "status",
            "result",
            "computation_version",
            "notices",
            "inputs",
        ]
        assert document == {
            "schema": "toy-result/1",
            "tool": "toy",
            "version": TOOL.version,
            "command": "demo run",
            "check": False,
            "status": "ok",
            "result": {"schema": "toy-demo-run/1", "time_min": 25.0},
            "computation_version": 1,
            "notices": [
                {
                    "level": "warning",
                    "code": "outside_applicability",
                    "message": "the distance is large",
                }
            ],
            "inputs": {"distance_km": 2.5},
        }

    def test_a_result_that_is_not_a_document_is_a_type_error(self):
        """The domain result is a mapping; a scalar or a list cannot get a schema."""
        for value in (3.5, [1, 2], None, "text"):
            envelope = CommandResult(
                "demo run", {}, value, "toy-demo-run/1", tool="toy", version="1"
            )
            with pytest.raises(TypeError):
                envelope.to_dict()

    def test_the_domain_schema_comes_first_and_the_operation_may_set_it(self):
        envelope = CommandResult(
            "demo run", {}, {"b": 1}, "toy-demo-run/1", tool="toy", version="1"
        )
        assert list(envelope.to_dict()["result"]) == ["schema", "b"]
        own = CommandResult(
            "demo run",
            {},
            {"schema": "toy-plan/1"},
            "toy-demo-run/1",
            tool="toy",
            version="1",
        )
        assert own.to_dict()["result"]["schema"] == "toy-plan/1"

    def test_the_tool_names_the_envelope(self):
        envelope = CommandResult(
            "x y", {}, {}, "other-x-y/1", tool="other", version="0.1.0"
        ).to_dict()
        assert (envelope["schema"], envelope["tool"], envelope["version"]) == (
            "other-result/1",
            "other",
            "0.1.0",
        )

    def test_to_json_is_strict_utf8_json(self):
        """NaN becomes ``null``, tuples and paths become JSON, text stays readable."""
        command = _command("nan_operation", options=(_opt("distance_km", "number"),))
        text = TOOL.run_command(command, {"distance_km": 1}).to_json()
        assert json.loads(text)["result"] == {
            "schema": "toy-demo-run/1",
            "value": None,
            "pair": [1, 2],
            "path": "/x/y",
        }
        assert "\n" not in text
        pretty = TOOL.run_command(command, {"distance_km": 1}).to_json(indent=2)
        assert "\n  " in pretty
        accented = CommandResult(
            "x y", {}, {"nazwa": "Żółć"}, "toy-x-y/1", tool="toy", version="1"
        ).to_json()
        assert "Żółć" in accented

    def test_written_file_is_listed_inside_the_result(self, tmp_path):
        """A file reported by the wrapper is recorded with size and digest."""
        command = _command(
            "writing_operation",
            options=(
                _opt("out", "path", required=True, path_role="output"),
                _opt("check", "boolean"),
                _opt("text", "string"),
            ),
        )
        target = tmp_path / "out.txt"
        result = TOOL.run_command(command, {"out": str(target), "text": "zażółć"})
        content = "zażółć".encode()
        record = FileRecord(
            path=str(target.resolve()),
            size_bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        )
        assert result.files == (record,)
        document = result.to_dict()
        assert document["result"]["files"] == [
            {
                "path": str(target.resolve()),
                "size_bytes": len(content),
                "sha256": record.sha256,
                "status": "written",
            }
        ]
        assert document["result"]["chars"] == 6
        assert "files" not in document

    def test_a_replaced_file_has_the_status_replaced(self, tmp_path):
        target = tmp_path / "out.txt"
        target.write_text("old")
        envelope = CommandResult.from_output(
            "demo run",
            {},
            OperationOutput({}, files=(target,), replaced=(target,)),
            "toy-demo-run/1",
            tool="toy",
            version="1",
        )
        assert [record.status for record in envelope.files] == ["replaced"]

    def test_output_files_protocol_on_the_result(self, tmp_path):
        """A result exposing ``output_files()`` is listed once, duplicates removed."""
        command = _command(
            "protocol_operation",
            options=(
                _opt("out", "path", required=True, path_role="output"),
                _opt("check", "boolean"),
            ),
        )
        target = tmp_path / "bin.dat"
        result = TOOL.run_command(command, {"out": str(target)})
        assert len(result.files) == 1
        assert result.files[0].sha256 == hashlib.sha256(b"\x00\x01binary").hexdigest()
        assert result.files[0].path == str(target.resolve())

    def test_reported_file_that_does_not_exist_is_an_io_error(self, tmp_path):
        """The envelope never lists a file that is not there."""
        command = _command(
            "ghost_file_operation",
            options=(
                _opt("out", "path", required=True, path_role="output"),
                _opt("check", "boolean"),
            ),
        )
        with pytest.raises(OutputError) as caught:
            TOOL.run_command(command, {"out": str(tmp_path / "ghost.txt")})
        assert caught.value.code == "io_error"
        assert caught.value.details["path"].endswith("ghost.txt")

    def test_check_and_page_are_reported(self):
        output = OperationOutput(
            {"n": 1},
            check=True,
            page={"total": 9, "next_cursor": None, "truncated": False},
        )
        document = CommandResult.from_output(
            "demo run", {}, output, "toy-demo-run/1", tool="toy", version="1"
        ).to_dict()
        assert document["check"] is True
        assert document["page"] == {"total": 9, "next_cursor": None, "truncated": False}

    def test_sha256_file_matches_hashlib_for_large_content(self, tmp_path):
        """Hashing in chunks equals hashing at once."""
        data = os.urandom(3 * 1024 * 1024 + 17)
        path = tmp_path / "big.bin"
        path.write_bytes(data)
        assert sha256_file(path) == hashlib.sha256(data).hexdigest()

    def test_notice_validation(self):
        """Notices have a known level, a snake_case code and a message."""
        assert Notice("info", "short_series", "n=5").to_dict() == {
            "level": "info",
            "code": "short_series",
            "message": "n=5",
        }
        with pytest.raises(ValueError):
            Notice("error", "x", "y")  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            Notice("info", "Short Series", "y")
        with pytest.raises(ValueError):
            Notice("info", "x", " ")

    def test_status_is_ok(self):
        """A returned envelope is a success, also a batch whose units all are."""
        assert CommandResult("a b", {}, {}, "toy-a-b/1", "toy", "1").status == "ok"
        batch = CommandResult(
            "a b", {}, {}, "toy-a-b/1", "toy", "1", items=(Item(1, "ok"),)
        )
        assert batch.status == "ok"

    def test_a_batch_with_failed_units_is_partial_or_failed(self):
        failed = Item(2, "failed", code="not_found")
        partial = CommandResult(
            "a b", {}, {}, "toy-a-b/1", "toy", "1", items=(Item(1, "ok"), failed)
        )
        assert partial.status == "partial"
        assert partial.to_dict()["status"] == "partial"
        none_ok = CommandResult("a b", {}, {}, "toy-a-b/1", "toy", "1", items=(failed,))
        assert none_ok.status == "failed"
        assert none_ok.to_dict()["items"] == [
            {"id": 2, "status": "failed", "code": "not_found"}
        ]

    def test_an_item_is_ok_or_failed_with_a_code(self):
        assert Item(
            "a", "failed", code="conflict", reason="output_exists"
        ).to_dict() == {
            "id": "a",
            "status": "failed",
            "code": "conflict",
            "reason": "output_exists",
        }
        with pytest.raises(ValueError):
            Item(1, "failed")
        with pytest.raises(ValueError):
            Item(1, "skipped")  # type: ignore[arg-type]


class TestCaptureWarnings:
    """``capture_warnings``: warnings as notices."""

    def test_user_warnings_become_deduplicated_notices(self):
        """Warnings are recorded, not printed; the list fills when the block ends."""
        with warnings.catch_warnings(record=True) as leaked:
            warnings.simplefilter("always")
            with capture_warnings() as notices:
                warnings.warn("short series", UserWarning, stacklevel=2)
                warnings.warn("value out of range", UserWarning, stacklevel=2)
                warnings.warn("short series", UserWarning, stacklevel=2)
                assert notices == []
        assert leaked == []
        assert notices == [
            Notice("warning", "user_warning", "short series"),
            Notice("warning", "user_warning", "value out of range"),
        ]

    def test_other_categories_are_reissued_not_swallowed(self):
        """A ``RuntimeWarning`` is not a notice by default and is not swallowed."""
        with (
            pytest.warns(RuntimeWarning) as outer,
            capture_warnings() as notices,
        ):
            warnings.warn("invalid value encountered", RuntimeWarning, stacklevel=2)
            warnings.warn("short series", UserWarning, stacklevel=2)
        assert [n.message for n in notices] == ["short series"]
        assert [str(w.message) for w in outer] == ["invalid value encountered"]

    def test_categories_are_chosen_by_the_caller(self):
        """``categories`` selects what becomes a notice; the code names the category."""
        with capture_warnings((RuntimeWarning,)) as notices:
            warnings.warn("nan produced", RuntimeWarning, stacklevel=2)
        assert notices == [Notice("warning", "runtime_warning", "nan produced")]

    def test_empty_message_still_gives_a_notice(self):
        with capture_warnings() as notices:
            warnings.warn("", UserWarning, stacklevel=2)
        assert notices == [Notice("warning", "user_warning", "UserWarning")]

    def test_exception_in_the_block_propagates_and_releases_the_lock(self):
        """A failing computation neither hides its error nor blocks later captures."""
        with pytest.raises(CalculationError), capture_warnings():
            raise CalculationError("no convergence")
        with capture_warnings() as notices:
            warnings.warn("again", UserWarning, stacklevel=2)
        assert [n.message for n in notices] == ["again"]

    def test_concurrent_captures_do_not_mix_their_warnings(self):
        """Threads each see exactly their own warnings (blocks are serialized)."""
        results: dict[int, list[str]] = {}

        def work(number: int) -> None:
            with capture_warnings() as notices:
                for _ in range(5):
                    warnings.warn(f"thread {number}", UserWarning, stacklevel=2)
                    time.sleep(0.002)  # invites a thread switch inside the block
            results[number] = [n.message for n in notices]

        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert results == {n: [f"thread {n}"] for n in range(8)}

    def test_operation_notices_reach_the_envelope(self):
        command = _command(
            "warning_operation",
            options=(_opt("distance_km", "number", required=True),),
        )
        document = TOOL.run_command(command, {"distance_km": 900}).to_dict()
        assert document["notices"] == [
            {
                "level": "warning",
                "code": "user_warning",
                "message": "distance_km=900.0 is outside the typical range",
            }
        ]


class TestPathPolicy:
    """Resolution of ``path`` options and ``allowed_dirs``."""

    @staticmethod
    def _path_command() -> Command:
        return _command(
            options=(
                _opt("input_file", "path"),
                _opt("out", "path", path_role="output"),
                _opt("check", "boolean"),
                _opt("label", "string"),
            ),
        )

    def test_relative_paths_resolve_against_the_working_directory(
        self, tmp_path, monkeypatch
    ):
        """Relative paths become absolute in the call and in the envelope."""
        monkeypatch.chdir(tmp_path)
        result = TOOL.run_command(
            self._path_command(), {"input_file": "data/in.csv", "out": "o.txt"}
        )
        base = tmp_path.resolve()
        assert [
            {"input_file": str(base / "data" / "in.csv"), "out": str(base / "o.txt")}
        ] == CALLS
        assert result.inputs == CALLS[0]

    def test_dot_dot_is_normalized(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        TOOL.run_command(self._path_command(), {"input_file": "a/../b.csv"})
        assert CALLS[0]["input_file"] == str(tmp_path.resolve() / "b.csv")

    def test_home_directory_is_expanded(self, home):
        TOOL.run_command(self._path_command(), {"input_file": "~/x.csv"})
        assert CALLS[0]["input_file"] == str(home.resolve() / "x.csv")

    def test_no_policy_allows_any_path(self, tmp_path):
        """Without ``allowed_dirs`` every path is accepted."""
        anywhere = Path(tmp_path.anchor) / "elsewhere" / "x.csv"
        TOOL.run_command(self._path_command(), {"input_file": str(anywhere)})
        assert CALLS[0]["input_file"] == str(anywhere.resolve())

    def test_path_inside_an_allowed_directory(self, tmp_path):
        """Paths under an allowed directory (and the directory itself) pass."""
        TOOL.run_command(
            self._path_command(),
            {"input_file": str(tmp_path / "sub" / "a.csv"), "out": str(tmp_path)},
            allowed_dirs=[tmp_path],
        )
        assert len(CALLS) == 1

    def test_path_outside_is_forbidden_before_the_call(self, tmp_path):
        allowed = tmp_path / "data"
        allowed.mkdir()
        with pytest.raises(ForbiddenPathError) as caught:
            TOOL.run_command(
                self._path_command(),
                {
                    "input_file": str(allowed / "ok.csv"),
                    "out": str(tmp_path / "evil.txt"),
                },
                allowed_dirs=[allowed],
            )
        error = caught.value
        assert error.code == "forbidden"
        assert error.exit_code == 12
        assert error.details["option"] == "out"
        assert error.details["path"] == str((tmp_path / "evil.txt").resolve())
        assert error.details["allowed_dirs"] == [str(allowed.resolve())]
        assert CALLS == []

    def test_sibling_directory_with_common_prefix_is_outside(self, tmp_path):
        """``/data2`` is not inside ``/data`` (no string-prefix matching)."""
        allowed = tmp_path / "data"
        other = tmp_path / "data2"
        allowed.mkdir()
        other.mkdir()
        with pytest.raises(ForbiddenPathError):
            TOOL.run_command(
                self._path_command(),
                {"input_file": str(other / "x.csv")},
                allowed_dirs=[allowed],
            )

    def test_dot_dot_cannot_escape(self, tmp_path):
        allowed = tmp_path / "data"
        allowed.mkdir()
        with pytest.raises(ForbiddenPathError):
            TOOL.run_command(
                self._path_command(),
                {"input_file": str(allowed / ".." / "secret.csv")},
                allowed_dirs=[allowed],
            )

    def test_symlink_cannot_escape(self, tmp_path):
        """A symlink inside the allowed directory that points outside is refused."""
        allowed = tmp_path / "data"
        outside = tmp_path / "outside"
        allowed.mkdir()
        outside.mkdir()
        (outside / "secret.csv").write_text("x")
        try:
            os.symlink(outside, allowed / "link")
        except (OSError, NotImplementedError):
            pytest.skip("symlinks are not available")
        with pytest.raises(ForbiddenPathError):
            TOOL.run_command(
                self._path_command(),
                {"input_file": str(allowed / "link" / "secret.csv")},
                allowed_dirs=[allowed],
            )

    def test_relative_path_is_checked_after_resolution(self, tmp_path, monkeypatch):
        """A relative path is judged by where it points, not by how it is written."""
        allowed = tmp_path / "data"
        allowed.mkdir()
        monkeypatch.chdir(allowed)
        TOOL.run_command(
            self._path_command(), {"input_file": "in.csv"}, allowed_dirs=[allowed]
        )
        with pytest.raises(ForbiddenPathError):
            TOOL.run_command(
                self._path_command(),
                {"input_file": "../in.csv"},
                allowed_dirs=[allowed],
            )

    def test_empty_allowed_dirs_forbids_every_path_but_not_pure_commands(self):
        """The MCP default: no directory allowed means no file access."""
        with pytest.raises(ForbiddenPathError) as caught:
            TOOL.run_command(
                self._path_command(), {"input_file": "x.csv"}, allowed_dirs=()
            )
        assert caught.value.details["allowed_dirs"] == []
        assert caught.value.hint
        result = TOOL.run_command(
            self._path_command(), {"label": "ok"}, allowed_dirs=()
        )
        assert result.result == {"label": "ok"}
        listed = TOOL.run_command("commands list", allowed_dirs=())
        assert listed.command == "commands list"

    def test_allowed_dirs_may_be_a_single_path(self, tmp_path):
        """A bare string or Path is one directory, not a sequence of characters."""
        TOOL.run_command(
            self._path_command(),
            {"input_file": str(tmp_path / "a.csv")},
            allowed_dirs=str(tmp_path),
        )
        TOOL.run_command(
            self._path_command(),
            {"input_file": str(tmp_path / "b.csv")},
            allowed_dirs=tmp_path,  # type: ignore[arg-type]
        )
        assert len(CALLS) == 2

    def test_several_allowed_directories(self, tmp_path):
        first, second = tmp_path / "a", tmp_path / "b"
        first.mkdir()
        second.mkdir()
        TOOL.run_command(
            self._path_command(),
            {"input_file": str(second / "x.csv")},
            allowed_dirs=[first, second],
        )
        assert len(CALLS) == 1


# --- integrity of the toy's catalog ---------------------------------------------------


def _operation(command: Command) -> tuple[str, Any]:
    module_name, _, attribute = command.function.rpartition(".")
    return module_name, getattr(importlib.import_module(module_name), attribute)


@pytest.mark.parametrize("command", TOOL.commands(), ids=lambda c: c.name)
class TestCatalogIntegrity:
    """Every command is runnable: its operation exists and fits its options."""

    def test_the_operation_is_a_public_callable(self, command):
        _, function = _operation(command)
        assert callable(function)
        assert not command.function.rpartition(".")[2].startswith("_")

    def test_every_option_is_a_keyword_parameter_of_the_operation(self, command):
        """The call ``function(**options)`` can bind every declared option."""
        _, function = _operation(command)
        parameters = inspect.signature(function).parameters
        accepts_any = any(p.kind is p.VAR_KEYWORD for p in parameters.values())
        for option in command.options:
            assert accepts_any or option.name in parameters, option.name
            if option.name in parameters:
                assert parameters[option.name].kind in (
                    inspect.Parameter.KEYWORD_ONLY,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                )

    def test_parameters_without_default_are_required_options(self, command):
        _, function = _operation(command)
        required = {o.name for o in command.options if o.required}
        for name, parameter in inspect.signature(function).parameters.items():
            if parameter.kind is parameter.VAR_KEYWORD:
                continue
            if parameter.default is parameter.empty:
                assert name in required, name

    def test_every_example_validates(self, command):
        assert command.examples
        for example in command.examples:
            TOOL.validate_command(command, example)
