"""Tests for the generated parsers: option syntax, declarations and help.

Ported from Hydrolog's ``tests/unit/test_cli_parser.py``: the parsers of one command
use a declaration of their own (``toy demo run``), the root and group parsers the toy
tool's catalog. The words of the help are the CLI's texts (:func:`text`), so these
tests check where each one stands, not its wording.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from szkarpawa import Command, Option
from szkarpawa.cli.parser import (
    UsageError,
    build_command_parser,
    build_group_parser,
    build_root_parser,
    by_group,
    join_negative_values,
    parse_command_line,
)
from szkarpawa.cli.texts import text
from szkarpawa.exceptions import InvalidParameterError
from tests.toy import TOOL


@pytest.fixture(autouse=True)
def _stable_width(monkeypatch):
    """A fixed terminal width: the help is wrapped to it."""
    monkeypatch.setenv("COLUMNS", "100")


def _command(*options: Option, examples=({},), one_of=()) -> Command:
    return Command(
        name="demo run",
        operation_id="toy_demo_run",
        summary="Demo.",
        summary_pl="Demo PL.",
        description="Description.",
        description_pl="Opis.",
        function="tests.unit.test_cli_parser.unused",
        options=options,
        examples=examples,
        one_of=one_of,
        result_schema="toy-demo-run/1",
        example_results=tuple({} for _ in examples),
    )


def _option(name: str, kind: Any = "number", **kwargs: Any) -> Option:
    if kind == "choice":
        kwargs.setdefault("choices", ("a", "b"))
        kwargs.setdefault("meanings", {"a": "First one", "b": "Second one"})
        kwargs.setdefault("meanings_pl", {"a": "Pierwszy", "b": "Drugi"})
    if kind == "path":
        kwargs.setdefault("path_role", "input")
    return Option(name, kind, "Description", "Opis", **kwargs)


def _default(value, lang="pl"):
    """The note of a default in the help: ``(default: value)``."""
    return "(" + text("default_note", lang, value=value) + ")"


class TestParsing:
    """Reading the words after the command."""

    def test_only_given_options_are_reported(self):
        command = _command(_option("a"), _option("b", default=3))
        line = parse_command_line(command, ["--a", "1"])
        assert line.options == {"a": 1.0}
        assert (line.json, line.schema) == (False, False)

    def test_general_flags(self):
        command = _command(_option("a"))
        line = parse_command_line(command, ["--json", "--schema", "--lang", "en"])
        assert (line.json, line.schema, line.options) == (True, True, {})
        assert (line.verbose, line.quiet, line.version) == (False, False, False)

    def test_verbosity_flags(self):
        command = _command(_option("a"))
        assert parse_command_line(command, ["-v"]).verbose is True
        assert parse_command_line(command, ["--verbose"]).verbose is True
        line = parse_command_line(command, ["-q", "--a", "1"])
        assert (line.quiet, line.verbose, line.options) == (True, False, {"a": 1.0})

    @pytest.mark.parametrize("flag", ["-V", "--version"])
    def test_version_reads_nothing_else(self, flag):
        """The caller prints the version, whatever else the words say."""
        command = _command(_option("a"))
        line = parse_command_line(command, ["--a", "x", "--bogus", flag, "--json"])
        assert line.version is True
        assert line.options == {}
        assert line.json is True

    def test_abbreviations_are_not_accepted(self):
        command = _command(_option("length_km"))
        with pytest.raises(UsageError) as caught:
            parse_command_line(command, ["--length", "5"])
        assert caught.value.details["reason"] == "unknown_option"
        assert caught.value.details["option"] == "length"
        assert caught.value.details["flag"] == "--length"
        assert "--length-km" in caught.value.hint

    def test_boolean_takes_no_value(self):
        command = _command(_option("flag", "boolean"))
        assert parse_command_line(command, ["--flag"]).options == {"flag": True}
        assert parse_command_line(command, ["--no-flag"]).options == {"flag": False}
        with pytest.raises(UsageError):
            parse_command_line(command, ["--flag=yes"])

    def test_an_option_of_one_value_is_given_once(self):
        command = _command(_option("a"))
        with pytest.raises(UsageError) as caught:
            parse_command_line(command, ["--a", "1", "--a", "2"])
        assert caught.value.details["reason"] == "repeated_option"

    def test_a_type_error_is_a_validation_error_not_a_usage_error(self):
        command = _command(_option("a"))
        with pytest.raises(InvalidParameterError) as caught:
            parse_command_line(command, ["--a", "x"])
        assert not isinstance(caught.value, UsageError)
        assert caught.value.details["reason"] == "wrong_type"

    def test_usage_error_names_the_command(self):
        with pytest.raises(UsageError) as caught:
            parse_command_line(_command(_option("a")), ["--zzz"])
        assert caught.value.command == "demo run"
        assert caught.value.prog == "toy demo run"
        assert caught.value.code == "validation_error"

    def test_an_unexpected_word_is_a_usage_error(self):
        with pytest.raises(UsageError) as caught:
            parse_command_line(_command(_option("a")), ["--a", "1", "extra"])
        assert caught.value.details["reason"] == "unexpected_argument"
        assert caught.value.details["value"] == "extra"

    @pytest.mark.parametrize(
        ("words", "expected"),
        [
            (["--a", "-5"], ["--a=-5"]),
            (["--a", "-1e-3", "--b", "x"], ["--a=-1e-3", "--b", "x"]),
            (["--a", "-.5"], ["--a=-.5"]),
            (["--lang", "-1"], ["--lang=-1"]),
            (["--old-a", "-5"], ["--old-a=-5"]),
            (["--flag", "-5"], ["--flag", "-5"]),
            (["--a", "-x"], ["--a", "-x"]),
            (["--a", "5", "-5"], ["--a", "5", "-5"]),
            (["--a"], ["--a"]),
        ],
    )
    def test_negative_values_are_joined_to_their_flag(self, words, expected):
        command = _command(
            _option("a", deprecated_names=("old_a",)),
            _option("b", "string"),
            _option("flag", "boolean"),
        )
        assert join_negative_values(words, command) == expected

    def test_a_former_option_name_is_read_under_its_own_name(self):
        """The catalog takes it as the option's, with the notice ``deprecated``."""
        command = _command(_option("a"), _option("b", deprecated_names=("addend",)))
        line = parse_command_line(command, ["--a", "1", "--addend=-2"])
        assert line.options == {"a": 1.0, "addend": -2.0}

    def test_a_former_boolean_name_keeps_its_pair(self):
        command = _command(_option("flag", "boolean", deprecated_names=("switch",)))
        assert parse_command_line(command, ["--switch"]).options == {"switch": True}
        assert parse_command_line(command, ["--no-switch"]).options == {"switch": False}

    def test_help_is_printed_by_the_parser(self, capsys):
        with pytest.raises(SystemExit) as caught:
            parse_command_line(_command(_option("a")), ["--help"])
        assert caught.value.code == 0
        assert "--a NUMBER" in capsys.readouterr().out


class TestDeclarations:
    """A declaration that cannot become a command line is reported early."""

    @pytest.mark.parametrize(
        "name", ["json", "schema", "help", "version", "lang", "verbose", "quiet"]
    )
    def test_option_named_like_a_general_flag(self, name):
        build_command_parser(_command(_option("a")))
        with pytest.raises(ValueError):
            build_command_parser(_command(_option(name)))

    @pytest.mark.parametrize("name", ["json", "quiet"])
    def test_former_option_name_like_a_general_flag(self, name):
        build_command_parser(_command(_option("a", deprecated_names=("old",))))
        with pytest.raises(ValueError):
            build_command_parser(_command(_option("a", deprecated_names=(name,))))

    def test_boolean_negation_collides_with_another_option(self):
        build_command_parser(_command(_option("flag", "boolean"), _option("other")))
        with pytest.raises(ValueError):
            build_command_parser(
                _command(_option("flag", "boolean"), _option("no_flag", "boolean"))
            )


class TestHelpParsers:
    """The parsers that only print help: the root and a group of the toy tool."""

    @pytest.mark.parametrize(
        ("lang", "summary"), [("en", TOOL.summary), ("pl", TOOL.summary_pl)]
    )
    def test_root_help_starts_with_the_tool_and_lists_the_groups(self, lang, summary):
        help_text = build_root_parser(TOOL, lang).format_help()
        assert help_text.startswith(f"{TOOL.title}: {summary}\n\n")
        lines = help_text.splitlines()
        for group, members in by_group(TOOL.listed_commands()).items():
            (line,) = [item for item in lines if item.startswith(f"  {group} ")]
            assert line.split(None, 1)[1] == ", ".join(c.subcommand for c in members)
        for word in ("mcp", "server"):
            assert any(line.startswith(f"  {word} ") for line in lines)
        # a replaced command and the group of replaced commands only are not listed
        assert not any(line.startswith("  legacy ") for line in lines)
        assert "sum" not in [line for line in lines if line.startswith("  calc ")][0]

    def test_root_help_uses_the_first_example(self):
        first = TOOL.listed_commands()[0]
        line = TOOL.format_command(first, first.examples[0])
        help_text = build_root_parser(TOOL, "pl").format_help()
        assert f"  {line}\n" in help_text
        assert f"  {line} --json\n" in help_text
        assert f"  toy {first.name} --schema\n" in help_text

    def test_required_boolean_is_spelled_without_a_value_in_the_usage(self):
        command = _command(_option("flag", "boolean", required=True), _option("a"))
        usage = build_command_parser(command, "en").format_usage()
        assert usage == (
            f"{text('usage_prefix', 'en')}toy demo run --flag "
            f"[{text('options', 'en')}]\n"
        )

    def test_group_help_lists_summaries(self):
        help_text = build_group_parser(TOOL, "calc", "en").format_help()
        lines = help_text.splitlines()
        assert lines[0] == text(
            "group_description", "en", group="calc", title=TOOL.title
        )
        usage = text("usage_prefix", "en") + "toy calc "
        assert usage + text("group_usage_suffix", "en") in help_text
        members = [c for c in TOOL.listed_commands() if c.group == "calc"]
        for command in members:
            (line,) = [
                item for item in lines if item.startswith(f"  {command.subcommand} ")
            ]
            assert line.split(None, 1)[1] == command.summary
        assert not any(line.startswith("  read ") for line in lines)
        assert not any(line.startswith("  sum ") for line in lines)

    def test_defaults_are_shown_for_booleans_and_lists(self):
        command = _command(
            _option("flag", "boolean", default=True),
            _option("rps", "number_list", default=[2, 5]),
        )
        help_text = build_command_parser(command, "pl").format_help()
        assert _default(text("yes", "pl")) in help_text
        assert _default("2,5") in help_text

    def test_a_number_or_a_list_is_spelled_as_both(self):
        command = _command(_option("levels", "number_or_list", default=0.95))
        help_text = build_command_parser(command, "en").format_help()
        assert "--levels N[,N2,...]" in help_text
        assert _default("0.95", "en") in help_text
        assert parse_command_line(command, ["--levels", "0.9"]).options == {
            "levels": 0.9
        }
        assert parse_command_line(command, ["--levels", "0.95,0.68"]).options == {
            "levels": [0.95, 0.68]
        }

    def test_percent_signs_survive(self):
        command = _command(
            Option(
                "share",
                "number",
                "Share of 100% area",
                "Udział 100% powierzchni",
                unit="%",
            )
        )
        help_text = build_command_parser(command, "pl").format_help()
        assert "Udział 100% powierzchni" in help_text
        assert "[%]" in help_text

    def test_example_with_unicode_is_printed_verbatim(self):
        command = _command(
            _option("record", "object"),
            examples=({"record": {"name": "Młynówka"}},),
        )
        help_text = build_command_parser(command).format_help()
        assert (
            json.dumps({"name": "Młynówka"}, ensure_ascii=False, separators=(",", ":"))
            in help_text
        )

    def test_the_help_names_a_former_option_below_the_options(self):
        command = _command(_option("b", deprecated_names=("addend",)))
        help_text = build_command_parser(command, "en").format_help()
        assert "--b NUMBER" in help_text
        options, _, former = help_text.partition(text("former_title", "en"))
        assert "addend" not in options
        assert text("former_name", "en", old="--addend", new="--b") in former


class TestCommandHelp:
    """The help of a command (AGI-3.7): sentence, enum meanings, examples last."""

    @pytest.mark.parametrize(("lang", "summary"), [("en", "Demo."), ("pl", "Demo PL.")])
    def test_starts_with_the_summary_in_the_language(self, lang, summary):
        help_text = build_command_parser(_command(_option("a")), lang).format_help()
        assert help_text.startswith(
            f"{summary}\n\n{text('usage_prefix', lang)}toy demo run"
        )

    @pytest.mark.parametrize(
        ("lang", "first", "second"),
        [("en", "First one", "Second one"), ("pl", "Pierwszy", "Drugi")],
    )
    def test_enum_values_are_listed_with_their_meanings(self, lang, first, second):
        parser = build_command_parser(_command(_option("mode", "choice")), lang)
        lines = parser.format_help().splitlines()
        start = lines.index("  --mode:")
        assert lines[start + 1].split(None, 1) == ["a", first]
        assert lines[start + 2].split(None, 1) == ["b", second]

    def test_examples_come_last(self):
        command = _command(
            _option("a"),
            _option("mode", "choice"),
            examples=({"a": 1}, {"a": 2, "mode": "b"}),
        )
        lines = build_command_parser(command, "en").format_help().splitlines()
        assert lines[-3:] == [
            text("examples", "en"),
            "  toy demo run --a 1",
            "  toy demo run --a 2 --mode b",
        ]

    def test_one_of_groups_are_spelled_in_the_usage_and_listed(self):
        command = _command(
            _option("a"),
            _option("b"),
            _option("c", "string"),
            one_of=(("a",), ("b", "c")),
        )
        help_text = build_command_parser(command, "en").format_help()
        assert "(--a NUMBER | --b NUMBER --c TEXT)" in help_text
        lines = help_text.splitlines()
        start = lines.index(text("one_of_title", "en"))
        assert lines[start + 1 : start + 3] == ["  --a NUMBER", "  --b NUMBER --c TEXT"]

    def test_general_options_include_verbosity(self):
        help_text = build_command_parser(_command(_option("a")), "en").format_help()
        assert "-v, --verbose" in help_text and "-q, --quiet" in help_text
        assert "--lang {pl,en}" in help_text
        assert "-V, --version" in help_text


class TestShortFlag:
    """``-o`` is the short form of ``--output-dir`` and of no other option (AGI-3.4)."""

    OUTPUT_DIR = _option("output_dir", "path", path_role="output")
    CHECK = _option("check", "boolean")

    def test_only_output_dir_has_a_short_flag(self):
        assert self.OUTPUT_DIR.short_flag == "-o"
        for name in ("output", "input_file", "outdir", "o", "output_dir_2"):
            kind = "path" if "file" in name or name.startswith("out") else "number"
            assert _option(name, kind).short_flag is None, name

    def test_the_short_and_the_long_flag_give_the_same_value(self):
        command = _command(self.OUTPUT_DIR, self.CHECK, _option("length_km"))

        short = parse_command_line(command, ["-o", "out/dir", "--length-km", "2"])
        long = parse_command_line(
            command, ["--output-dir", "out/dir", "--length-km", "2"]
        )

        assert short.options == long.options
        assert short.options["output_dir"] == "out/dir"

    def test_the_help_lists_both_spellings_of_the_option(self):
        command = _command(self.OUTPUT_DIR, self.CHECK)
        help_text = build_command_parser(command, "en").format_help()

        assert "-o" in help_text and "--output-dir" in help_text

    def test_an_option_without_a_short_flag_cannot_be_abbreviated_to_one(self):
        command = _command(_option("output", "path", path_role="output"), self.CHECK)

        with pytest.raises(UsageError):
            parse_command_line(command, ["-o", "x.csv"])
