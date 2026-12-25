"""Command lines of the catalog: a call's canonical line and its reading (AGI-2.1).

Ported from Hydrolog's ``tests/unit/test_catalog_lines.py`` onto the toy tool; the
words of single options are those of a declaration of their own (``toy demo run``).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from szkarpawa import Command, Option
from szkarpawa.catalog.lines import format_command, option_arguments, parse_command
from szkarpawa.cli.parser import UsageError, parse_command_line
from szkarpawa.exceptions import InvalidParameterError
from tests.toy import TOOL


def _command(*options: Option) -> Command:
    return Command(
        name="demo run",
        operation_id="toy_demo_run",
        summary="Demo.",
        summary_pl="Demo PL.",
        description="Description.",
        description_pl="Opis.",
        function="tests.unit.test_catalog_lines.unused",
        options=options,
        examples=({},),
        result_schema="toy-demo-run/1",
        example_results=({},),
    )


def _option(name: str, kind: Any = "number", **kwargs: Any) -> Option:
    if kind == "choice":
        kwargs.setdefault("choices", ("a", "b"))
        kwargs.setdefault("meanings", {"a": "First one", "b": "Second one"})
        kwargs.setdefault("meanings_pl", {"a": "Pierwszy", "b": "Drugi"})
    if kind == "path":
        kwargs.setdefault("path_role", "input")
    return Option(name, kind, "Description", "Opis", **kwargs)


def _examples() -> list[Any]:
    return [
        pytest.param(command, number, id=f"{command.name}#{number}")
        for command in TOOL.commands()
        for number in range(len(command.examples))
    ]


class TestOptionWords:
    """Option values become command-line words that read back as the same values."""

    def test_each_option_type(self):
        command = _command(
            _option("count", "integer"),
            _option("length_km", "number"),
            _option("values", "number_list"),
            _option("names", "string_list"),
            _option("mode", "choice"),
            _option("input_file", "path"),
            _option("record", "object"),
            _option("parts", "object_list"),
            _option("verbose", "boolean"),
            _option("quiet", "boolean"),
        )
        words = option_arguments(
            command,
            {
                "count": 5,
                "length_km": 72.0,
                "values": [1, 2.5, 1e-05],
                "names": ["a", "b"],
                "mode": "a",
                "input_file": Path("data") / "x.csv",
                "record": {"name": "Młynówka", "n": 70},
                "parts": [{"n": 55}],
                "verbose": True,
                "quiet": False,
            },
        )
        assert words == [
            "--count",
            "5",
            "--length-km",
            "72",
            "--values",
            "1,2.5,1e-05",
            "--names",
            "a,b",
            "--mode",
            "a",
            "--input-file",
            os.path.join("data", "x.csv"),
            "--record",
            '{"name":"Młynówka","n":70}',
            "--parts",
            '[{"n":55}]',
            "--verbose",
            "--no-quiet",
        ]

    def test_negative_values_use_the_equals_form(self):
        command = _command(_option("offset"), _option("values", "number_list"))
        words = option_arguments(command, {"offset": -5, "values": [-1, 2]})
        assert words == ["--offset=-5", "--values=-1,2"]

    def test_none_and_unknown_names_are_skipped(self):
        command = _command(_option("a"), _option("b"))
        assert option_arguments(command, {"a": None, "b": 1, "zzz": 3}) == ["--b", "1"]

    def test_text_items_with_commas_are_given_as_json(self):
        command = _command(_option("names", "string_list"))
        assert option_arguments(command, {"names": ["a,b", "c"]}) == [
            "--names",
            '["a,b", "c"]',
        ]
        assert option_arguments(command, {"names": ["[x]", "c"]}) == [
            "--names",
            '["[x]", "c"]',
        ]

    @pytest.mark.parametrize(
        ("kind", "value", "expected"),
        [
            ("number_list", [-1.5, 2, 3e-07], [-1.5, 2.0, 3e-07]),
            ("number_or_list", 0.95, 0.95),
            ("number_or_list", [0.95, 0.68], [0.95, 0.68]),
            ("number_or_list", [0.95], [0.95]),
            ("number_or_list", [-1, 2], [-1.0, 2.0]),
            ("string_list", ["x", "a,b", "[c]"], ["x", "a,b", "[c]"]),
            ("string_list", ["2020-01-01", "2020-01-02"], ["2020-01-01", "2020-01-02"]),
            ("object", {"a": [1, 2], "b": {"c": "ł"}}, {"a": [1, 2], "b": {"c": "ł"}}),
            ("object_list", [{"a": 1}, {"b": "x y"}], [{"a": 1}, {"b": "x y"}]),
            ("integer", 7, 7),
            ("number", 0.1, 0.1),
            ("path", "a b/c.csv", "a b/c.csv"),
        ],
    )
    def test_values_survive_the_round_trip(self, kind, value, expected):
        command = _command(_option("value", kind))
        line = parse_command_line(command, option_arguments(command, {"value": value}))
        assert line.options == {"value": expected}

    @pytest.mark.parametrize(
        ("value", "flag"), [(True, "--no-x"), (False, "--no-no-x")]
    )
    def test_a_boolean_whose_name_starts_with_no_keeps_its_own_flag(self, value, flag):
        """``--no-x`` is the flag of ``no_x``, not a negated ``x``."""
        command = _command(_option("no_x", "boolean"))
        assert option_arguments(command, {"no_x": value}) == [flag]
        assert parse_command_line(command, [flag]).options == {"no_x": value}


class TestFormatCommand:
    """The canonical line of a call."""

    def test_the_line_is_a_quoted_shell_line(self):
        assert (
            format_command(TOOL, "calc add", {"a": 8.2, "b": 0.023})
            == "toy calc add --a 8.2 --b 0.023"
        )
        calls = [{"command": "calc add", "options": {"a": 1, "b": 2}}]
        assert format_command(TOOL, "commands batch", {"calls": calls}) == (
            "toy commands batch --calls "
            '\'[{"command":"calc add","options":{"a":1,"b":2}}]\''
        )

    def test_a_text_with_spaces_and_polish_letters_is_one_quoted_word(self):
        line = format_command(
            TOOL,
            "files write",
            {"output": "raport.md", "text": "Kamiennik — Świerzawa"},
        )
        assert line == (
            "toy files write --text 'Kamiennik — Świerzawa' --output raport.md"
        )

    def test_options_follow_the_catalog_order_and_numbers_their_shortest_form(self):
        line = format_command(TOOL, "calc add", {"b": 0.023, "a": 8})
        assert line == "toy calc add --a 8 --b 0.023"
        assert format_command(TOOL, "calc add", {"a": 8.0}) == "toy calc add --a 8"

    @pytest.mark.parametrize(
        ("value", "word"),
        [(0.68, "0.68"), ([0.95, 0.68], "0.95,0.68"), ([0.95], "'[0.95]'")],
    )
    def test_a_number_or_a_list_reads_back_in_the_form_given(self, value, word):
        """One number is a number; a list of one number stays a list (JSON)."""
        options = {"value": value, "factor": 2}
        line = format_command(TOOL, "calc scale", options)
        assert line == f"toy calc scale --value {word} --factor 2"
        assert parse_command(TOOL, line).options == options

    def test_none_is_an_option_that_is_not_given(self):
        line = format_command(TOOL, "calc add", {"a": 2.5, "b": None})
        assert line == "toy calc add --a 2.5"

    def test_run_flags_come_last_in_a_fixed_order(self):
        run = {"quiet": True, "lang": "en", "json": True, "verbose": False}
        assert format_command(TOOL, "config show", {}, run) == (
            "toy config show --json --lang en --quiet"
        )

    def test_a_command_is_named_by_its_name_its_operation_id_or_its_declaration(self):
        assert (
            format_command(TOOL, "config show")
            == format_command(TOOL, "toy_config_show")
            == format_command(TOOL, TOOL.get_command("config show"))
            == "toy config show"
        )

    @pytest.mark.parametrize("name", ["calc plus", "toy_calc_plus"])
    def test_a_former_command_name_writes_the_line_of_the_command(self, name):
        options = {"a": 1, "b": 2}
        assert format_command(TOOL, name, options) == "toy calc add --a 1 --b 2"

    def test_a_former_option_name_is_written_as_the_option(self):
        options = {"a": 1, "addend": 2}
        assert format_command(TOOL, "calc add", options) == "toy calc add --a 1 --b 2"

    def test_a_former_option_name_beside_the_option_must_agree_with_it(self):
        line = format_command(TOOL, "calc add", {"b": 2, "addend": 2.0})
        assert line == "toy calc add --b 2"
        with pytest.raises(InvalidParameterError) as caught:
            format_command(TOOL, "calc add", {"b": 1, "addend": 2})
        assert caught.value.details["option"] == "addend"
        assert caught.value.details["reason"] == "conflict"

    def test_a_call_the_run_would_refuse_still_has_its_line(self):
        """Bounds, choices, required options and groups are the run's to judge."""
        assert format_command(TOOL, "calc mean", {"mode": "median"}) == (
            "toy calc mean --mode median"
        )
        assert format_command(TOOL, "slow count", {"steps": 5000}) == (
            "toy slow count --steps 5000"
        )
        assert format_command(TOOL, "calc divide", {"numerator": -1}) == (
            "toy calc divide --numerator=-1"
        )
        assert format_command(
            TOOL, "calc scale", {"value": [1, 2], "factor": 2, "percent": 50}
        ) == ("toy calc scale --value 1,2 --factor 2 --percent 50")

    @pytest.mark.parametrize(
        ("command", "options", "option", "reason"),
        [
            ("calc add", {"a": "8.2"}, "a", "wrong_type"),
            ("calc add", {"a": True}, "a", "wrong_type"),
            ("calc add", {"a": float("nan")}, "a", "not_finite"),
            ("calc mean", {"mode": 3}, "mode", "wrong_type"),
            ("calc scale", {"record": [1]}, "record", "wrong_type"),
            ("commands batch", {"calls": {"command": "x"}}, "calls", "wrong_type"),
            ("files write", {"text": " "}, "text", "empty"),
        ],
    )
    def test_a_value_of_another_type_is_refused(self, command, options, option, reason):
        with pytest.raises(InvalidParameterError) as caught:
            format_command(TOOL, command, options)
        assert caught.value.details["option"] == option
        assert caught.value.details["reason"] == reason

    def test_an_unknown_option_is_refused_with_the_allowed_ones(self):
        with pytest.raises(InvalidParameterError) as caught:
            format_command(TOOL, "calc add", {"c": 8.2})
        assert caught.value.details["reason"] == "unknown_option"
        assert caught.value.details["allowed"] == ["a", "b"]

    @pytest.mark.parametrize(
        ("run", "option", "reason"),
        [
            ({"check": True}, "check", "unknown_option"),
            ({"lang": "de"}, "lang", "not_allowed"),
            ({"json": "yes"}, "json", "wrong_type"),
            ({"quiet": 1}, "quiet", "wrong_type"),
        ],
    )
    def test_wrong_run_flags_are_refused(self, run, option, reason):
        with pytest.raises(InvalidParameterError) as caught:
            format_command(TOOL, "config show", {}, run)
        assert caught.value.details["option"] == option
        assert caught.value.details["reason"] == reason

    def test_options_and_run_flags_must_be_mappings(self):
        with pytest.raises(InvalidParameterError) as options:
            format_command(TOOL, "commands list", ["limit", 3])  # type: ignore[arg-type]
        with pytest.raises(InvalidParameterError) as run:
            format_command(TOOL, "commands list", {}, ["json"])  # type: ignore[arg-type]
        assert options.value.details["option"] == "options"
        assert run.value.details["option"] == "run"

    def test_an_unknown_command_is_refused_with_suggestions(self):
        with pytest.raises(InvalidParameterError) as caught:
            format_command(TOOL, "calc ad", {})
        assert "calc add" in caught.value.details["suggestions"]


class TestParseCommand:
    """A line is read as the command line reads it."""

    def test_a_line_gives_its_command_options_and_run_flags(self):
        parsed = parse_command(TOOL, "toy calc add --a 8.2 --b 0.023 --json")
        assert parsed.command == "calc add"
        assert parsed.options == {"a": 8.2, "b": 0.023}
        assert parsed.run == {"json": True}

    def test_general_flags_may_stand_before_the_group_or_after_the_command(self):
        parsed = parse_command(TOOL, "toy --json -v calc add --a 2 --lang=en")
        assert parsed.run == {"json": True, "lang": "en", "verbose": True}
        assert parsed.options == {"a": 2.0}

    def test_the_program_name_is_optional_and_a_line_may_be_words(self):
        expected = ("config show", {}, {})
        assert parse_command(TOOL, ["config", "show"]) == expected
        assert parse_command(TOOL, "toy config show") == expected
        assert parse_command(TOOL, "config show") == expected

    def test_a_value_may_follow_an_equals_sign(self):
        parsed = parse_command(TOOL, "toy calc add --a=8.2 --b=0.01")
        assert parsed.options == {"a": 8.2, "b": 0.01}

    def test_former_options_read_back_into_the_one_that_replaces_them(self):
        parsed = parse_command(TOOL, "toy calc period --first-year 1991")
        assert format_command(TOOL, *parsed) == "toy calc period --years 1991-"

    def test_any_line_reads_back_into_its_canonical_form(self):
        line = "toy --json calc add --b=0.023 --a 8.20 -q"
        assert format_command(TOOL, *parse_command(TOOL, line)) == (
            "toy calc add --a 8.2 --b 0.023 --json --quiet"
        )

    def test_a_negative_value_is_read_after_its_flag(self):
        parsed = parse_command(TOOL, "toy calc add --a -2")
        assert parsed.options == {"a": -2.0}
        assert format_command(TOOL, *parsed) == "toy calc add --a=-2"

    def test_a_former_command_name_reads_as_the_command(self):
        parsed = parse_command(TOOL, "toy calc plus --a 1 --b 2")
        assert parsed == ("calc add", {"a": 1.0, "b": 2.0}, {})

    def test_a_former_option_name_reads_back_into_the_canonical_line(self):
        parsed = parse_command(TOOL, "toy calc plus --a 1 --addend 2")
        assert format_command(TOOL, *parsed) == "toy calc add --a 1 --b 2"

    @pytest.mark.parametrize("flag", ["--help", "-h", "--version", "-V", "--schema"])
    def test_a_description_is_not_a_call(self, flag):
        with pytest.raises(UsageError) as caught:
            parse_command(TOOL, f"toy calc add --a 2 {flag}")
        assert caught.value.details["option"] == flag
        assert caught.value.details["reason"] == "usage"

    @pytest.mark.parametrize("flags", ["-qh", "-hq", "-h5", "-qV", "-V5"])
    def test_a_description_joined_to_a_flag_neither_prints_nor_exits(
        self, flags, capsys
    ):
        """argparse printed the help and ended the program that read the line."""
        with pytest.raises(UsageError) as caught:
            parse_command(TOOL, f"toy calc add --a 2 {flags}")
        assert caught.value.details["reason"] == "usage"
        assert capsys.readouterr() == ("", "")

    def test_a_group_alone_is_refused_with_its_commands(self):
        with pytest.raises(UsageError) as caught:
            parse_command(TOOL, "toy calc")
        assert "calc add" in caught.value.details["allowed"]

    @pytest.mark.parametrize("line", ["toy cal add", "toy calc ad"])
    def test_an_unknown_group_or_command_is_refused(self, line):
        with pytest.raises(InvalidParameterError):
            parse_command(TOOL, line)

    @pytest.mark.parametrize(
        "line",
        ["", "toy", "toy --json", "toy mcp --allow-dir .", "toy server --port 1"],
    )
    def test_a_line_without_a_catalog_command_is_refused(self, line):
        with pytest.raises(UsageError):
            parse_command(TOOL, line)

    def test_a_line_that_is_no_shell_line_is_refused(self):
        with pytest.raises(UsageError) as caught:
            parse_command(TOOL, "toy files write --text 'Kamiennik")
        assert caught.value.details["reason"] == "usage"

    def test_an_unknown_flag_is_a_usage_error_with_a_suggestion(self):
        with pytest.raises(UsageError) as caught:
            parse_command(TOOL, "toy slow count --delay 8")
        assert caught.value.details["reason"] == "unknown_option"
        assert "--delay-s" in caught.value.hint

    def test_a_value_of_the_wrong_syntax_is_a_type_error(self):
        with pytest.raises(InvalidParameterError) as caught:
            parse_command(TOOL, "toy calc add --a eight")
        assert not isinstance(caught.value, UsageError)
        assert caught.value.details["reason"] == "wrong_type"

    def test_an_unknown_language_is_refused(self):
        with pytest.raises(InvalidParameterError) as caught:
            parse_command(TOOL, "toy config show --lang de")
        assert caught.value.details["reason"] == "not_allowed"

    def test_a_line_must_be_text_or_words(self):
        with pytest.raises(InvalidParameterError) as caught:
            parse_command(TOOL, 5)  # type: ignore[arg-type]
        assert caught.value.details["reason"] == "wrong_type"


@pytest.mark.parametrize(("command", "number"), _examples())
def test_the_line_of_every_example_reads_back_into_itself(command, number):
    """``format_command(tool, *parse_command(tool, line)) == line`` (AGI-2.1)."""
    line = format_command(TOOL, command, command.examples[number])

    parsed = parse_command(TOOL, line)

    assert format_command(TOOL, *parsed) == line
    assert parsed.command == command.name
