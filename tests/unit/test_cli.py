"""Tests for the command line of a tool (``szkarpawa.cli.main``) on the toy tool.

Ported from Hydrolog's ``tests/unit/test_cli.py``: ``main(TOOL, argv)`` runs in the
test's process, ``TestModuleExecution`` and one test of ``SIGTERM`` run the toy's
program (``python -m tests.toy``) as a process. The helpers that read an envelope
(``_json_run``) or an error document (``_error``, ``_readable_error``) validate it
against Nogat's ``result-1`` or ``error-1``. The words of the readable output are the
CLI's texts (:func:`text`) and the registry's titles: the tests check where each
stands, not its wording.
"""

from __future__ import annotations

import importlib
import io
import json
import logging
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from szkarpawa._install import install_command
from szkarpawa.catalog.document import catalog_document
from szkarpawa.catalog.lines import format_command
from szkarpawa.cli import main
from szkarpawa.cli.texts import text
from szkarpawa.exceptions import ERROR_CODES, CalculationError, ForbiddenPathError
from szkarpawa.schemas import validator
from tests.toy import TOOL

# The module `szkarpawa.cli.main`; the attribute of that name is the function.
CLI_MAIN = importlib.import_module("szkarpawa.cli.main")
REPO_ROOT = Path(__file__).resolve().parents[2]
RECORD = REPO_ROOT / "tests" / "toy" / "data" / "record.json"
VERSION = f"{TOOL.name} {TOOL.version}\n"
ADD = ["calc", "add", "--a", "1.5", "--b", "2"]
SCALE = ["calc", "scale", "--value", "2", "--percent", "50"]
GUIDE = ["commands", "guide", "--format", "llms"]
FAILING = {"command": "calc divide", "options": {"numerator": 1, "denominator": 0}}
SUCCEEDING = {"command": "calc add", "options": {"a": 1, "b": 2}}


def _command(name):
    return TOOL.get_command(name)


@pytest.fixture(autouse=True)
def _stable_environment(monkeypatch):
    """A fixed terminal width (the settings are isolated by ``conftest``)."""
    monkeypatch.setenv("COLUMNS", "100")


def _run(capsys, *argv):
    code = main(TOOL, list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _json_run(capsys, *argv):
    """Run; return (exit code, the envelope on stdout, valid by ``result-1``)."""
    code, out, err = _run(capsys, *argv)
    assert err == ""
    document = json.loads(out)
    validator("result-1").validate(document)
    return code, document


def _error_document(line):
    document = json.loads(line)
    validator("error-1").validate(document)
    assert document["schema"] == "toy-error/1"
    return document


def _error(capsys, *argv):
    """Run with ``--json`` and return (exit code, error document)."""
    code, out, err = _run(capsys, "--json", *argv)
    assert out == ""
    lines = err.splitlines()
    assert len(lines) == 1, "with --json stderr holds only the error document"
    document = _error_document(lines[0])
    assert document["exit_code"] == code
    return code, document


def _readable_error(capsys, *argv):
    """Run without ``--json``; return (exit code, readable lines, error document)."""
    code, out, err = _run(capsys, *argv)
    assert out == ""
    *readable, last = err.splitlines()
    return code, readable, _error_document(last)


def _first_line(code, lang):
    """The first line of the readable error: ``Error (code): title``."""
    spec = ERROR_CODES[code]
    title = spec.title_en if lang == "en" else spec.title
    return f"{text('error', lang)} ({code}): {title}"


class TestEntryPoint:
    """``main`` is the body of a tool's console script."""

    def test_version(self, capsys):
        assert _run(capsys, "--version") == (0, VERSION, "")

    def test_version_is_available_after_the_command_too(self, capsys):
        assert _run(capsys, *ADD, "--version")[:2] == (0, VERSION)

    def test_short_version_flag(self, capsys):
        assert _run(capsys, "-V") == (0, VERSION, "")


class TestHelp:
    """Help is generated from the catalog, in Polish or English (AGI-3.7)."""

    def test_no_arguments_print_the_root_help(self, capsys):
        code, out, err = _run(capsys)
        assert code == 0 and err == ""
        assert out.startswith(f"{TOOL.title}: {TOOL.summary_pl}\n")
        assert f"\n{text('usage_prefix', 'pl')}toy " in out

    def test_root_help_lists_every_group_and_command(self, capsys):
        code, out, _ = _run(capsys, "--help")
        assert code == 0
        for command in TOOL.listed_commands():
            assert f"  {command.group} " in out
            assert command.subcommand in out
        assert "  mcp " in out and "  server " in out
        # the group of replaced commands only is no group of the help (ECO-108)
        assert "legacy" not in out

    def test_help_in_english(self, capsys):
        _, out, _ = _run(capsys, "--lang", "en", "--help")
        assert out.startswith(f"{TOOL.title}: {TOOL.summary}\n")
        assert f"\n{text('usage_prefix', 'en')}toy " in out
        assert f"{text('groups_title', 'en')}:" in out

    def test_language_from_the_environment(self, capsys, monkeypatch):
        monkeypatch.setenv("TOY_LANG", "en")
        _, out, _ = _run(capsys, "--help")
        assert out.startswith(f"{TOOL.title}: {TOOL.summary}\n")

    def test_group_help_lists_its_commands_with_summaries(self, capsys):
        _, out, _ = _run(capsys, "calc", "--help", "--lang", "en")
        lines = out.splitlines()
        assert lines[0] == text(
            "group_description", "en", group="calc", title=TOOL.title
        )
        calc = {c.subcommand: c for c in TOOL.listed_commands() if c.group == "calc"}
        for command in TOOL.commands():
            listed = [
                line for line in lines if line.startswith(f"  {command.subcommand} ")
            ]
            if command.subcommand in calc:
                summary = calc[command.subcommand].summary
                assert [line.split(None, 1)[1] for line in listed] == [summary]
            else:
                assert listed == [], command.name

    def test_language_may_precede_the_help_flag_in_equals_form(self, capsys):
        _, out, _ = _run(capsys, "--lang=en", "--help")
        assert f"\n{text('usage_prefix', 'en')}toy " in out

    def test_a_group_without_a_command_prints_its_help(self, capsys):
        code, out, _ = _run(capsys, "calc")
        assert code == 0
        assert out == _run(capsys, "calc", "--help")[1]

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_command_help_starts_with_what_the_command_does(self, capsys, lang):
        for name in ("calc add", "calc scale", "files write"):
            command = _command(name)
            _, out, _ = _run(capsys, *name.split(), "--help", "--lang", lang)
            lines = out.splitlines()
            assert lines[0] == command.summarize(lang)
            assert lines[1] == ""
            assert lines[2].startswith(f"{text('usage_prefix', lang)}toy {name} ")

    def test_command_help_documents_the_options(self, capsys):
        code, out, _ = _run(capsys, "calc", "divide", "--help")
        assert code == 0
        usage = f"{text('usage_prefix', 'pl')}toy calc divide --numerator NUMBER"
        assert usage in out
        assert f"{text('required_options', 'pl')}:" in out
        assert "--denominator NUMBER" in out
        assert "--json" in out and "--schema" in out and "--lang {pl,en}" in out
        assert "-v, --verbose" in out and "-q, --quiet" in out
        assert "[-o" not in out and "-o," not in out, "there is no short -o option"

    def test_command_help_in_english_uses_the_english_texts(self, capsys):
        _, out, _ = _run(capsys, "calc", "divide", "--help", "--lang", "en")
        assert out.startswith(_command("calc divide").summary + "\n")
        assert f"{text('required_options', 'en')}:" in out

    def test_help_is_the_same_before_and_after_the_command(self, capsys):
        after = _run(capsys, "calc", "divide", "--help")
        before = _run(capsys, "--help", "calc", "divide")
        assert after == before

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_help_lists_enum_values_with_their_meanings(self, capsys, lang):
        option = _command("calc mean").option("mode")
        meanings = option.meanings_pl if lang == "pl" else option.meanings
        _, out, _ = _run(capsys, "calc", "mean", "--help", "--lang", lang)
        assert "--mode {arithmetic,geometric}" in out
        block = out[out.index("  --mode:\n") :]
        for value in option.choices:
            line = next(item for item in block.splitlines() if f"  {value} " in item)
            assert line.split(None, 1) == [value, meanings[value]]

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_help_ends_with_the_examples(self, capsys, lang):
        for name in ("calc mean", "calc scale", "commands guide"):
            command = _command(name)
            _, out, _ = _run(capsys, *name.split(), "--help", "--lang", lang)
            lines = out.rstrip("\n").splitlines()
            expected = [
                format_command(TOOL, command, item) for item in command.examples
            ]
            assert [line.strip() for line in lines[-len(expected) :]] == expected
            assert lines[-len(expected) - 1] == text("examples", lang)

    def test_help_shows_defaults_and_boolean_pairs(self, capsys):
        _, out, _ = _run(capsys, "files", "write", "--help")
        assert "--force " in out and "--no-force" not in out
        assert "(" + text("default_note", "pl", value=text("no", "pl")) + ")" in out

    def test_writing_commands_offer_check_and_force(self, capsys):
        _, out, _ = _run(capsys, "commands", "guide", "--help", "--lang", "en")
        assert "--output PATH" in out
        assert "  --force " in out and "  --check " in out

    def test_help_explains_one_of_groups(self, capsys):
        _, out, _ = _run(capsys, "calc", "scale", "--help", "--lang", "en")
        assert "(--factor NUMBER | --percent NUMBER)" in out
        assert text("one_of_title", "en") in out.splitlines()

    def test_percent_signs_in_texts_do_not_break_the_help(self, capsys):
        # `calc scale` has an option with the unit "%".
        code, out, _ = _run(capsys, "calc", "scale", "--help")
        assert code == 0
        assert "[%]" in out


class TestRunning:
    """Running a command: summary, JSON, option syntax."""

    def test_human_summary(self, capsys):
        code, out, err = _run(capsys, *SCALE)
        assert code == 0 and err == ""
        lines = out.splitlines()
        assert lines[0] == f"calc scale: {_command('calc scale').summary_pl}"
        assert f"{text('input')}:" in lines and f"{text('result')}:" in lines
        assert "  percent: 50 %" in lines
        assert "  scaled: 1" in lines
        assert not any(line.startswith("  schema:") for line in lines)

    def test_json_is_the_envelope_on_one_line(self, capsys):
        code, out, err = _run(capsys, *ADD, "--json")
        assert code == 0 and err == ""
        assert out.count("\n") == 1
        expected = TOOL.run_command("calc add", {"a": 1.5, "b": 2}).to_dict()
        assert json.loads(out) == expected
        assert expected["schema"] == "toy-result/1"
        validator("result-1").validate(expected)

    @pytest.mark.parametrize(
        "argv",
        [
            ["--json", *ADD],
            ["calc", "--json", "add", "--a", "1.5", "--b", "2"],
            [*ADD, "--json"],
            ["calc", "add", "--json", "--a", "1.5", "--b", "2"],
        ],
    )
    def test_general_flags_are_accepted_everywhere(self, capsys, argv):
        code, document = _json_run(capsys, *argv)
        assert code == 0
        assert document["command"] == "calc add"

    def test_equals_form(self, capsys):
        _, equals = _json_run(capsys, "calc", "add", "--a=1.5", "--b=2", "--json")
        _, spaced = _json_run(capsys, *ADD, "--json")
        assert equals == spaced

    def test_number_list_and_negative_values(self, capsys):
        values = [-5, -3, 4, 1, 0, 2]
        _, document = _json_run(
            capsys,
            "calc",
            "mean",
            "--values",
            ",".join(map(str, values)),
            "--mode",
            "arithmetic",
            "--json",
        )
        expected = TOOL.run_command("calc mean", {"values": values})
        assert document == expected.to_dict()
        assert document["inputs"]["values"][0] == -5.0
        assert "values_removed" in [notice["code"] for notice in document["notices"]]

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("0.9", 0.9), ("0.95,0.68", [0.95, 0.68]), ("[0.68, 0.95]", [0.68, 0.95])],
    )
    def test_a_number_or_a_list(self, capsys, value, expected):
        _, document = _json_run(
            capsys, "calc", "scale", "--value", value, "--factor", "2", "--json"
        )
        assert document["inputs"]["value"] == expected
        scaled = document["result"]["scaled"]
        if isinstance(expected, list):
            assert scaled == [item * 2 for item in expected]
        else:
            assert scaled == expected * 2

    @pytest.mark.parametrize("flag", ["--value", "--value="])
    def test_negative_number_after_a_flag(self, capsys, flag):
        tail = [flag + "-5"] if flag.endswith("=") else [flag, "-5"]
        _, document = _json_run(
            capsys, "calc", "scale", *tail, "--factor", "2", "--json"
        )
        assert document["inputs"]["value"] == -5.0
        assert document["result"]["scaled"] == -10.0

    def test_boolean_flag_and_its_negation(self, capsys, tmp_path):
        base = ["files", "write", "--text", "x", "--output", str(tmp_path / "x.txt")]
        _, default = _json_run(capsys, *base, "--check", "--json")
        _, enabled = _json_run(capsys, *base, "--check", "--force", "--json")
        _, disabled = _json_run(capsys, *base, "--check", "--no-force", "--json")
        assert default["inputs"]["force"] is False
        assert enabled["inputs"]["force"] is True
        assert disabled["inputs"]["force"] is False

    @pytest.mark.parametrize(
        "given",
        [["1,2,3"], ["1", "2", "3"], ["1,2", "3"], ["[1, 2]", "3"]],
    )
    def test_the_values_of_a_list_add_up(self, capsys, given):
        words = [word for text in given for word in ("--values", text)]
        _, document = _json_run(capsys, "calc", "mean", *words, "--json")
        assert document["inputs"]["values"] == [1, 2, 3]

    def test_years_given_again_add_up(self, capsys):
        words = ["--years", "1991-2000", "--years", "2001-2020"]
        _, document = _json_run(capsys, "calc", "period", *words, "--json")
        assert document["inputs"]["years"] == "1991-2020"

    def test_a_text_that_may_hold_a_comma_is_never_split(self, capsys, tmp_path):
        base = ["files", "write", "--text", "x", "--output", str(tmp_path / "x.txt")]
        lines = ["Source: IMGW-PIB, 2024", "Copernicus, EU"]
        flags = [word for line in lines for word in ("--attribution", line)]
        array = ["--attribution", json.dumps(lines)]
        for words in (flags, array):
            _, document = _json_run(capsys, *base, "--check", *words, "--json")
            assert document["inputs"]["attribution"] == lines
        command = _command("files write")
        line = format_command(TOOL, command, {"attribution": lines})
        assert line.count("--attribution") == 2

    @pytest.mark.parametrize(
        ("words", "option", "flag"),
        [
            ([*ADD, "--a", "1.5"], "a", "--a"),
            ([*GUIDE, "--check", "--no-check"], "check", "--check"),
            (["--lang", "en", *ADD, "--lang", "en"], "lang", "--lang"),
        ],
    )
    def test_an_option_of_one_value_is_given_once(self, capsys, words, option, flag):
        code, document = _error(capsys, *words)
        assert code == 2
        assert document["details"] == {
            "option": option,
            "flag": flag,
            "reason": "repeated_option",
        }

    def test_an_error_names_the_flag_as_typed(self, capsys):
        for words, option, flag in (
            (["calc", "add", "--a", "x", "--b", "1"], "a", "--a"),
            (
                ["calc", "divide", "--numerator", "-1", "--denominator", "1"],
                "numerator",
                "--numerator",
            ),
            (["calc", "period", "--years", "2001,2010"], "years", "--years"),
        ):
            _, document = _error(capsys, *words)
            assert document["details"]["option"] == option
            assert document["details"]["flag"] == flag

    def test_json_text_options(self, capsys):
        calls = [SUCCEEDING, {"command": "commands list", "options": {"limit": 1}}]
        _, document = _json_run(
            capsys, "commands", "batch", "--calls", json.dumps(calls), "--json", "-q"
        )
        expected = TOOL.run_command("commands batch", {"calls": calls})
        assert document == expected.to_dict()

    def test_object_option_with_non_ascii_text(self, capsys):
        record = json.dumps({"label": "Młynówka", "n": 1}, ensure_ascii=False)
        _, document = _json_run(capsys, *SCALE, "--record", record, "--json")
        assert document["inputs"]["record"] == {"label": "Młynówka", "n": 1}
        assert document["result"]["label"] == "Młynówka"

    def test_defaults_are_applied_like_in_python(self, capsys):
        _, document = _json_run(capsys, "calc", "mean", "--values", "1,2,3", "--json")
        assert document["inputs"]["mode"] == "arithmetic"
        _, document = _json_run(capsys, "slow", "count", "--json")
        assert document["inputs"] == {"steps": 3, "delay_s": 0.0}

    def test_relative_paths_are_resolved_against_the_working_directory(
        self, capsys, monkeypatch
    ):
        monkeypatch.chdir(REPO_ROOT)
        _, document = _json_run(
            capsys,
            "files",
            "read",
            "--input-file",
            "tests/toy/data/record.json",
            "--json",
        )
        assert document["inputs"]["input_file"] == str(RECORD)

    def test_notices_go_to_stderr_in_the_language_and_quiet_leaves_them_out(
        self, capsys
    ):
        mean = ("calc", "mean", "--values=-1,2,3")
        code, out, err = _run(capsys, *mean)
        assert code == 0
        assert "values_removed" not in out
        warning = f"{text('level_warning').capitalize()} (values_removed): "
        assert any(line.startswith(warning) for line in err.splitlines())
        assert "usunięto" in err
        assert "were removed" in _run(capsys, *mean, "--lang", "en")[2]

        assert _run(capsys, *mean, "--quiet") == (0, out, "")
        _, document = _json_run(capsys, *mean, "--json")
        assert "values_removed" in {n["code"] for n in document["notices"]}

    def test_the_providers_lines_close_the_result(self, capsys):
        document = json.loads(RECORD.read_text(encoding="utf-8"))
        code, out, _ = _run(capsys, "files", "read", "--input-file", str(RECORD))
        assert code == 0
        lines = out.splitlines()
        start = lines.index(f"{text('sources')}:")
        lines_of_providers = [*document["attribution"], *document["terms_notice"]]
        assert lines[start + 1 :] == [f"  {line}" for line in lines_of_providers]

    def test_commands_list_pages_through_the_catalog(self, capsys):
        names = []
        argv = ["commands", "list", "--limit", "3", "--json"]
        while True:
            _, document = _json_run(capsys, *argv)
            names += [entry["name"] for entry in document["result"]["commands"]]
            cursor = document["page"]["next_cursor"]
            if not cursor:
                break
            argv = ["commands", "list", "--limit", "3", "--cursor", cursor, "--json"]
        assert names == [command.name for command in TOOL.listed_commands()]

    def test_commands_list_summary_is_a_table_with_the_page(self, capsys):
        _, out, _ = _run(capsys, "commands", "list", "--limit", "3")
        lines = out.splitlines()
        first = TOOL.listed_commands()[0]
        assert lines[1].split()[:2] == [text("command"), text("summary")]
        assert lines[3].split()[:2] == [first.group, first.subcommand]
        total = len(TOOL.listed_commands())
        assert lines[-2] == text("page_shown", shown=3, total=total)
        assert lines[-1].startswith(text("page_next", cursor=""))

    def test_commands_schema_describes_one_command(self, capsys):
        _, document = _json_run(
            capsys, "commands", "schema", "--command", "toy_calc_add", "--json"
        )
        assert document["result"]["commands"][0]["name"] == "calc add"
        _, out, _ = _run(
            capsys, "--lang", "en", "commands", "schema", "--command", "calc add"
        )
        assert out.startswith("calc add (toy_calc_add): ")
        assert any(line.split()[:2] == ["a", "number"] for line in out.splitlines())


class TestDeprecatedNames:
    """A former name of a command or an option runs it, with the notice (ECO-101)."""

    def test_the_former_names_run_the_command_with_the_notices(self, capsys):
        _, current = _json_run(capsys, "calc", "add", "--a", "1", "--b", "2", "--json")
        code, former = _json_run(
            capsys, "calc", "plus", "--a", "1", "--addend", "2", "--json"
        )
        assert code == 0
        assert former["command"] == "calc add"
        assert former["result"] == current["result"]
        assert [notice["code"] for notice in former["notices"]] == [
            "deprecated",
            "deprecated",
        ]
        assert [notice["details"] for notice in former["notices"]] == [
            {"name": "calc plus", "replacement": "calc add", "removed_in": "2.0.0"},
            {"name": "addend", "replacement": "b", "removed_in": "2.0.0"},
        ]

    def test_the_help_names_only_the_current_names(self, capsys):
        _, group, _ = _run(capsys, "calc", "--help")
        commands, _, former = group.partition(text("former_title"))
        assert "  add " in commands and "plus" not in commands
        line = {"new": "calc add", "version": "2.0.0"}
        assert text("former_name_removed", old="calc plus", **line) in former
        _, old, _ = _run(capsys, "calc", "plus", "--help")
        _, current, _ = _run(capsys, "calc", "add", "--help")
        assert old == current
        options, _, former = current.partition(text("former_title"))
        assert "--addend" not in options
        line = {"new": "--b", "version": "2.0.0"}
        assert text("former_name_removed", old="--addend", **line) in former
        assert (
            text(
                "former_name_removed", old="calc plus", new="calc add", version="2.0.0"
            )
            in former
        )

    @pytest.mark.parametrize("flag", [[], ["--json"]])
    def test_a_failed_run_warns_of_every_former_name(self, capsys, flag):
        """Before the error document, and where the words cannot be parsed too."""
        for wrong in (["--addend", "x"], ["--addend=1", "--bogus"], ["--addend"]):
            code, out, err = _run(
                capsys, "calc", "plus", "--a", "1", *wrong, *flag, "--lang", "en"
            )
            assert (code, out) == (2, "")
            lines = err.splitlines()
            assert [line.partition(";")[0] for line in lines[:2]] == [
                "Warning (deprecated): 'calc plus' is deprecated: use 'calc add'",
                "Warning (deprecated): '--addend' is deprecated: use '--b'",
            ]
            _error_document(lines[-1])

    def test_a_former_option_name_must_agree_with_the_option(self, capsys):
        code, _, err = _run(capsys, *ADD, "--addend", "3", "--json")
        assert code == 2
        assert _error_document(err.splitlines()[-1])["details"] == {
            "option": "addend",
            "reason": "conflict",
            "replacement": "b",
            "flag": "--addend",
        }


class TestReplacedCommands:
    """A command another program replaces runs, unlisted, with the notice (ECO-108)."""

    @pytest.mark.parametrize(
        ("argv", "name", "replacement"),
        [
            (("calc", "sum", "--a", "1", "--b", "2"), "calc sum", "abacus calc add"),
            (
                ("legacy", "mean", "--values", "1,2,3,6"),
                "legacy mean",
                "abacus series mean",
            ),
        ],
    )
    def test_it_runs_by_its_name_with_the_notice_first(
        self, capsys, argv, name, replacement
    ):
        code, document = _json_run(capsys, *argv, "--json")

        assert code == 0
        assert document["command"] == name
        assert document["notices"][0]["details"] == {
            "name": name,
            "replacement": replacement,
            "removed_in": "2.0.0",
        }
        assert document == TOOL.run_command(name, document["inputs"]).to_dict()

    def test_its_readable_output_ends_with_the_notice(self, capsys):
        argv = ("calc", "sum", "--a", "1", "--b", "2", "--lang", "en")
        code, _, err = _run(capsys, *argv)

        assert code == 0
        assert "'calc sum' is deprecated: use 'abacus calc add'" in err

    def test_the_help_of_its_group_says_what_replaces_it(self, capsys):
        for argv in (("legacy",), ("legacy", "--help")):
            code, out, _ = _run(capsys, *argv)
            assert code == 0, argv
            assert "legacy mean: " in out and "abacus series mean" in out
        code, out, _ = _run(capsys, "legacy", "--schema")
        assert (code, json.loads(out)["commands"]) == (0, [])

    def test_an_unknown_verb_is_not_answered_by_a_replaced_command(self, capsys):
        code, document = _error(capsys, "calc", "sums", "--a", "1", "--b", "2")

        assert code == 2
        assert "calc sum" not in document["details"]["suggestions"]

    def test_its_own_help_and_schema_still_describe_it(self, capsys):
        code, out, _ = _run(capsys, "calc", "sum", "--help", "--lang", "en")
        assert code == 0 and "--a" in out
        code, out, _ = _run(capsys, "legacy", "mean", "--schema")
        assert code == 0
        assert [entry["name"] for entry in json.loads(out)["commands"]] == [
            "legacy mean"
        ]


class TestBatch:
    """``commands batch`` ends with the exit code of its outcome (ERR §1)."""

    def _batch(self, capsys, calls, *flags):
        argv = ("commands", "batch", "--calls", json.dumps(calls), *flags)
        return _run(capsys, *argv)

    def test_each_call_is_a_line_of_progress_that_quiet_turns_off(self, capsys):
        calls = [SUCCEEDING, FAILING]
        _, _, err = self._batch(capsys, calls, "--json")
        assert err.splitlines() == [
            f"[{n}/2] {call['command']}" for n, call in enumerate(calls, start=1)
        ]
        assert self._batch(capsys, calls, "--json", "--quiet")[2] == ""

    def test_some_failed_calls_end_with_the_exit_code_of_partial(self, capsys):
        code, out, err = self._batch(capsys, [SUCCEEDING, FAILING], "--json", "-q")
        assert (code, err) == (10, "")
        document = json.loads(out)
        validator("result-1").validate(document)
        assert document["status"] == "partial"
        assert [item["status"] for item in document["items"]] == ["ok", "failed"]
        assert document["result"]["n_failed"] == 1

    def test_only_failed_calls_end_with_the_exit_code_of_failed(self, capsys):
        code, out, err = self._batch(capsys, [FAILING, FAILING], "--json", "-q")
        assert (code, err) == (11, "")
        document = json.loads(out)
        validator("result-1").validate(document)
        assert document["status"] == "failed"

    def test_a_batch_without_failures_is_a_success(self, capsys):
        code, out, _ = self._batch(capsys, [SUCCEEDING], "--json")
        assert code == 0
        assert json.loads(out)["status"] == "ok"

    def test_the_summary_of_a_partial_batch_is_printed_as_for_success(self, capsys):
        flags = ("--lang", "en", "-q")
        code, out, err = self._batch(capsys, [SUCCEEDING, FAILING], *flags)
        assert (code, err) == (10, "")
        assert out.startswith(f"commands batch: {_command('commands batch').summary}\n")


class TestOutputFiles:
    """``--output``, ``--force`` and ``--check`` with real files (AGI-3.4)."""

    @staticmethod
    def _guide_text():
        options = {"format": "llms"}
        return TOOL.run_command("commands guide", options).to_dict()["result"]["text"]

    def test_the_file_is_written_and_listed(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        code, out, err = _run(capsys, *GUIDE, "--output", str(target))
        assert (code, err) == (0, "")
        assert target.read_text(encoding="utf-8") == self._guide_text()
        assert f"{text('files')}:\n  {target}  ({text('file_written')}," in out

    def test_json_lists_the_written_file_in_the_result(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        _, document = _json_run(capsys, *GUIDE, "--output", str(target), "--json")
        (record,) = document["result"]["files"]
        assert record["path"] == str(target)
        assert record["status"] == "written"
        assert record["size_bytes"] == target.stat().st_size
        assert document["check"] is False and "files" not in document

    def test_an_existing_file_is_a_conflict_and_stays_untouched(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        target.write_text("mine", encoding="utf-8")
        code, readable, document = _readable_error(
            capsys, *GUIDE, "--output", str(target)
        )
        assert code == 4
        assert document["code"] == "conflict"
        assert document["details"] == {
            "reason": "output_exists",
            "paths": [str(target)],
        }
        assert document["command"] == "commands guide"
        assert readable == [
            _first_line("conflict", "pl"),
            "  " + text("conflict_output_exists", "pl"),
            f"    {target}",
            f"{text('hint', 'pl')}: {text('conflict_output_exists_hint', 'pl')}",
        ]
        assert target.read_text(encoding="utf-8") == "mine"

    def test_the_conflict_explanation_follows_the_language(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        target.write_text("mine", encoding="utf-8")
        code, readable, document = _readable_error(
            capsys, *GUIDE, "--output", str(target), "--lang", "en"
        )
        assert code == 4
        assert readable[0] == _first_line("conflict", "en")
        assert readable[1] == "  " + text("conflict_output_exists", "en")
        assert document["title"] == ERROR_CODES["conflict"].title_en

    def test_force_replaces_the_file(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        target.write_text("mine", encoding="utf-8")
        _, document = _json_run(
            capsys, *GUIDE, "--output", str(target), "--force", "--json"
        )
        assert document["result"]["files"][0]["status"] == "replaced"
        assert target.read_text(encoding="utf-8") == self._guide_text()

    def test_check_plans_a_new_file_and_writes_nothing(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        _, document = _json_run(
            capsys, *GUIDE, "--output", str(target), "--check", "--json"
        )
        assert document["check"] is True
        assert document["result"] == {
            "schema": "toy-plan/1",
            "targets": [{"option": "output", "path": str(target), "action": "write"}],
        }
        assert not target.exists()

    def test_check_with_a_conflict_is_still_a_success(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        target.write_text("mine", encoding="utf-8")
        code, document = _json_run(
            capsys, *GUIDE, "--output", str(target), "--check", "--json"
        )
        assert code == 0
        (entry,) = document["result"]["targets"]
        assert (entry["action"], entry["reason"]) == ("conflict", "output_exists")
        assert target.read_text(encoding="utf-8") == "mine"

    def test_check_with_force_plans_a_replacement(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        target.write_text("mine", encoding="utf-8")
        _, document = _json_run(
            capsys, *GUIDE, "--output", str(target), "--check", "--force", "--json"
        )
        assert document["result"]["targets"][0]["action"] == "replace"
        assert target.read_text(encoding="utf-8") == "mine"

    def test_the_plan_is_readable_and_says_nothing_was_written(self, capsys, tmp_path):
        target = tmp_path / "llms.txt"
        target.write_text("mine", encoding="utf-8")
        code, out, err = _run(
            capsys, *GUIDE, "--output", str(target), "--check", "--lang", "en"
        )
        assert (code, err) == (0, "")
        lines = out.splitlines()
        assert lines[1] == text("plan_title", "en")
        conflict = [text("plan_conflict", "en"), "output"]
        assert any(line.split()[:2] == conflict for line in lines)
        assert lines[-1] == text("plan_blocked", "en")

    def test_a_read_only_command_has_no_check_option(self, capsys):
        code, document = _error(capsys, *ADD, "--check")
        assert code == 2
        assert document["details"]["reason"] == "unknown_option"

    def test_an_unwritable_output_is_an_io_error(self, capsys, tmp_path):
        blocker = tmp_path / "blocker"
        blocker.write_text("a file where a directory is needed", encoding="utf-8")
        code, document = _error(capsys, *GUIDE, "--output", str(blocker / "llms.txt"))
        assert code == 9
        assert document["code"] == "io_error"


class TestLanguage:
    """``--lang``, the settings and machine output (AGI-9.2)."""

    def test_machine_output_is_english_whatever_the_language(self, capsys):
        for argv in (["--lang", "pl"], ["--lang", "en"], []):
            _, document = _json_run(capsys, "commands", "list", *argv, "--json")
            assert document["result"]["commands"][0]["summary"] == (
                TOOL.listed_commands()[0].summary
            )
            assert "inputs" in document and "lang" not in document["inputs"]

    def test_default_is_polish(self, capsys):
        _, out, _ = _run(capsys, "commands", "list")
        summary = _command("commands list").summary_pl
        assert out.startswith(f"commands list: {summary}\n")

    def test_lang_flag_selects_english(self, capsys):
        _, out, _ = _run(capsys, "commands", "list", "--lang", "en")
        assert out.startswith(f"commands list: {_command('commands list').summary}\n")
        assert out.splitlines()[1].split()[:2] == [
            text("command", "en"),
            text("summary", "en"),
        ]

    def test_lang_flag_before_the_command(self, capsys):
        before = _run(capsys, "--lang", "en", "commands", "list")
        after = _run(capsys, "commands", "list", "--lang", "en")
        assert before == after

    def test_lang_equals_form(self, capsys):
        _, out, _ = _run(capsys, "commands", "list", "--lang=en")
        assert out.splitlines()[1].split()[:2] == [
            text("command", "en"),
            text("summary", "en"),
        ]

    @pytest.mark.parametrize("variable", ["TOY_LANG", "NOGAT_LANG"])
    def test_environment_selects_the_language(self, capsys, monkeypatch, variable):
        monkeypatch.setenv(variable, "en")
        lines = _run(capsys, *SCALE)[1].splitlines()
        assert f"{text('input', 'en')}:" in lines
        assert f"{text('result', 'en')}:" in lines

    def test_the_tool_variable_wins_over_the_shared_one(self, capsys, monkeypatch):
        monkeypatch.setenv("TOY_LANG", "pl")
        monkeypatch.setenv("NOGAT_LANG", "en")
        assert f"{text('input', 'pl')}:" in _run(capsys, *SCALE)[1].splitlines()

    def test_the_settings_file_selects_the_language(
        self, capsys, monkeypatch, tmp_path
    ):
        settings = tmp_path / "nogat.toml"
        settings.write_text('[nogat]\nlang = "en"\n', encoding="utf-8")
        monkeypatch.setenv("NOGAT_CONFIG", str(settings))
        assert f"{text('input', 'en')}:" in _run(capsys, *SCALE)[1].splitlines()
        settings.write_text(
            '[nogat]\nlang = "en"\n[toy]\nlang = "pl"\n', encoding="utf-8"
        )
        assert f"{text('input', 'pl')}:" in _run(capsys, *SCALE)[1].splitlines()

    def test_a_broken_settings_file_is_told(self, capsys, monkeypatch, tmp_path):
        settings = tmp_path / "nogat.toml"
        settings.write_text('[toy]\nlang = en"\n', encoding="utf-8")
        monkeypatch.setenv("NOGAT_CONFIG", str(settings))

        _, document = _json_run(capsys, *SCALE, "--json")
        assert [n["code"] for n in document["notices"]] == ["settings_file_ignored"]
        code, _, err = _run(capsys, *SCALE)
        assert code == 0
        assert "nogat.toml jest pominięty" in err
        code, _, err = _run(capsys, "calc", "add", "--a", "x", "--json")
        assert code == 2
        assert "nogat.toml is ignored" in err

    def test_flag_wins_over_the_environment(self, capsys, monkeypatch):
        monkeypatch.setenv("TOY_LANG", "en")
        lines = _run(capsys, *SCALE, "--lang", "pl")[1].splitlines()
        assert f"{text('input', 'pl')}:" in lines

    @pytest.mark.parametrize(
        ("value", "lang"),
        [
            ("EN", "en"),
            ("en_US.UTF-8", "en"),
            ("pl_PL.UTF-8", "pl"),
            ("de", "pl"),
            ("", "pl"),
        ],
    )
    def test_environment_is_read_leniently(self, capsys, monkeypatch, value, lang):
        monkeypatch.setenv("TOY_LANG", value)
        assert f"{text('input', lang)}:" in _run(capsys, *SCALE)[1].splitlines()

    def test_config_show_reports_where_the_language_comes_from(
        self, capsys, monkeypatch
    ):
        monkeypatch.setenv("NOGAT_LANG", "en")
        _, document = _json_run(capsys, "config", "show", "--json")
        setting = next(
            item for item in document["result"]["settings"] if item["key"] == "lang"
        )
        assert (setting["value"], setting["source"]) == ("en", "env")
        assert setting["name"] == "NOGAT_LANG"
        assert [
            (item["name"], item["state"] == "present")
            for item in document["result"]["credentials"]
        ] == [
            ("TOY_FRONT_KEY", False),
            ("TOY_API_KEY", False),
            ("TOY_ADMIN_KEY", False),
            ("PROVIDER_TOKEN", False),
        ]
        assert document["result"]["store"] is None

    def test_config_show_summary(self, capsys, tmp_path):
        code, out, err = _run(capsys, "config", "show", "--lang", "en")
        assert (code, err) == (0, "")
        lines = out.splitlines()
        assert lines[1].split() == [
            text("config_setting", "en"),
            text("config_value", "en"),
            text("config_source", "en"),
        ]
        lang = next(line for line in lines if line.startswith("lang "))
        assert lang.split()[1:] == ["pl", text("source_default", "en")]
        settings_file = text(
            "config_file",
            "en",
            path=tmp_path / "absent.toml",
            state=text("config_file_absent", "en"),
        )
        assert settings_file in lines

        def missing(fixed, name):
            files = f"keys/{fixed}.key, {name}_FILE"
            return f"  {name}: {text('config_missing', 'en', files=files)}"

        assert lines[-6:] == [
            f"{text('config_credentials', 'en')}:",
            missing("toy-front", "TOY_FRONT_KEY"),
            missing("toy-api", "TOY_API_KEY"),
            missing("toy-admin", "TOY_ADMIN_KEY"),
            missing("toy-provider-token", "PROVIDER_TOKEN"),
            f"{text('config_store', 'en')}: {text('none', 'en')}",
        ]

    def test_invalid_lang_is_a_validation_error(self, capsys):
        code, document = _error(capsys, *ADD, "--lang", "de")
        assert code == 2
        assert document["details"] == {
            "option": "lang",
            "flag": "--lang",
            "reason": "not_allowed",
            "allowed": ["pl", "en"],
            "value": "de",
        }

    def test_lang_without_a_value(self, capsys):
        code, document = _error(capsys, *ADD, "--lang")
        assert code == 2
        assert document["details"]["reason"] == "missing_value"
        assert document["command"] == "calc add"

    def test_the_error_document_is_english_the_explanation_follows_the_language(
        self, capsys
    ):
        _, polish, polish_document = _readable_error(capsys, "calc", "add")
        _, english, english_document = _readable_error(
            capsys, "calc", "add", "--lang", "en"
        )
        assert polish[0] == _first_line("validation_error", "pl")
        assert english[0] == _first_line("validation_error", "en")
        assert polish_document == english_document
        assert polish_document["title"] == ERROR_CODES["validation_error"].title_en


class TestSchema:
    """``--schema`` prints the command description and runs nothing."""

    def test_schema_needs_no_options_and_in_any_position(self, capsys):
        expected = TOOL.command_schema("calc divide").to_dict()
        for argv in (
            ["--schema", "calc", "divide"],
            ["calc", "--schema", "divide"],
            ["calc", "divide", "--schema", "--json"],
        ):
            code, out, err = _run(capsys, *argv)
            assert (code, err) == (0, "")
            assert json.loads(out) == expected

    def test_schema_is_english_with_the_polish_texts_inside(self, capsys):
        _, out, _ = _run(capsys, "calc", "divide", "--schema", "--lang", "pl")
        document = json.loads(out)
        validator("commands-1").validate(document)
        assert document["schema"] == "toy-commands/1"
        (entry,) = document["commands"]
        assert entry["operation_id"] == "toy_calc_divide"
        assert entry["computation_version"] == 2
        assert entry["summary"] == _command("calc divide").summary
        assert entry["i18n"]["pl"]["summary"] == _command("calc divide").summary_pl

    def test_group_schema_has_only_its_commands(self, capsys):
        _, out, _ = _run(capsys, "calc", "--schema")
        document = json.loads(out)
        validator("commands-1").validate(document)
        names = [entry["name"] for entry in document["commands"]]
        assert names == [c.name for c in TOOL.listed_commands() if c.group == "calc"]

    def test_catalog_schema(self, capsys):
        _, out, _ = _run(capsys, "--schema")
        assert json.loads(out) == catalog_document(TOOL, TOOL.listed_commands())

    def test_only_the_schema_of_one_command_carries_its_typical_ranges(self, capsys):
        """The documents of a group and of the catalog leave them out (ADR-0017)."""
        _, one, _ = _run(capsys, "calc", "divide", "--schema")
        (entry,) = json.loads(one)["commands"]
        assert [
            (served["parameter"], served["minimum"], served["maximum"])
            for served in entry["typical_ranges"]
        ] == [("denominator", 0.5, 100.0)]
        for argv in (["calc", "--schema"], ["--schema"]):
            _, out, _ = _run(capsys, *argv)
            entries = json.loads(out)["commands"]
            assert [e["name"] for e in entries if "typical_ranges" in e] == [], argv

    def test_schema_does_not_run_the_command(self, capsys, tmp_path):
        target = tmp_path / "never.txt"
        code, out, _ = _run(capsys, *GUIDE, "--output", str(target), "--schema")
        assert code == 0
        assert json.loads(out)["commands"][0]["name"] == "commands guide"
        assert not target.exists()


class TestErrors:
    """Exit codes and error documents (AGI-3.3)."""

    def test_unknown_group_suggests_a_group(self, capsys):
        code, document = _error(capsys, "calcc", "add")
        assert code == 2
        assert document["code"] == "validation_error"
        assert document["details"]["reason"] == "unknown_command"
        assert document["details"]["suggestions"] == ["calc"]
        assert "command" not in document

    def test_operation_id_is_not_a_command_but_is_suggested(self, capsys):
        code, document = _error(capsys, "toy_calc_add")
        assert code == 2
        assert document["details"]["suggestions"] == ["calc add"]

    def test_a_mistyped_operation_id_suggests_the_command(self, capsys):
        code, document = _error(capsys, "calc_add")
        assert code == 2
        assert "calc add" in document["details"]["suggestions"]

    @pytest.mark.parametrize(("word", "meant"), [("servr", "server"), ("mpc", "mcp")])
    def test_a_mistyped_server_word_is_suggested(self, capsys, word, meant):
        code, document = _error(capsys, word)
        assert code == 2
        assert meant in document["details"]["suggestions"]

    def test_unknown_command_suggests_commands_of_the_group(self, capsys):
        code, document = _error(capsys, "calc", "addd", "--a", "1")
        assert code == 2
        assert document["details"]["suggestions"][0] == "calc add"
        assert "calc add" in document["hint"]

    def test_unknown_option_suggests_the_kebab_spelling(self, capsys):
        code, document = _error(capsys, "slow", "count", "--delay_s", "1")
        assert code == 2
        assert document["command"] == "slow count"
        assert document["details"]["reason"] == "unknown_option"
        assert document["details"]["option"] == "delay_s"
        assert document["details"]["flag"] == "--delay_s"
        assert "--delay-s" in document["hint"]

    def test_a_close_option_is_suggested(self, capsys):
        code, document = _error(capsys, *GUIDE, "--output-path", "x.txt")
        assert code == 2
        assert document["details"]["flag"] == "--output-path"
        assert "--output" in document["hint"]

    def test_there_is_no_short_o_option(self, capsys):
        code, document = _error(capsys, *GUIDE, "-o", "x.txt")
        assert code == 2
        assert document["details"]["reason"] in ("unknown_option", "usage")

    def test_leading_lang_without_a_value(self, capsys):
        code, document = _error(capsys, "--lang")
        assert code == 2
        assert document["details"]["reason"] == "missing_value"

    def test_unknown_option_before_the_command(self, capsys):
        code, document = _error(capsys, "--a", "5", "calc", "add")
        assert code == 2
        assert document["details"] == {
            "reason": "unknown_option",
            "option": "a",
            "flag": "--a",
        }

    def test_unexpected_word(self, capsys):
        code, document = _error(capsys, *ADD, "extra")
        assert code == 2
        assert document["details"]["reason"] == "unexpected_argument"

    def test_flag_without_its_value(self, capsys):
        code, document = _error(capsys, "calc", "add", "--a")
        assert code == 2
        assert document["details"]["reason"] == "missing_value"
        assert document["command"] == "calc add"

    def test_missing_required_option_comes_from_the_catalog(self, capsys):
        code, document = _error(capsys, "calc", "add", "--a", "1")
        assert code == 2
        assert document["details"] == {"option": "b", "reason": "missing_option"}
        assert "--b" in document["hint"]

    def test_text_of_the_wrong_type(self, capsys):
        code, document = _error(capsys, "calc", "add", "--a", "abc", "--b", "1")
        assert code == 2
        assert document["details"]["option"] == "a"
        assert document["details"]["reason"] == "wrong_type"
        assert document["command"] == "calc add"

    def test_value_out_of_range_comes_from_the_catalog(self, capsys):
        code, document = _error(
            capsys, "calc", "divide", "--numerator", "-1", "--denominator", "1"
        )
        assert code == 2
        assert document["details"]["reason"] == "out_of_range"

    def test_value_not_among_the_choices(self, capsys):
        code, document = _error(
            capsys, "calc", "mean", "--values", "1,2", "--mode", "median"
        )
        assert code == 2
        assert document["details"]["reason"] == "not_allowed"
        assert document["details"]["allowed"] == ["arithmetic", "geometric"]

    def test_one_of_violation(self, capsys):
        scale = ("calc", "scale", "--value", "2")
        for words, reason in (
            (scale, "missing_option"),
            ((*scale, "--factor", "2", "--percent", "5"), "one_of"),
        ):
            code, document = _error(capsys, *words)
            assert code == 2
            assert document["details"]["reason"] == reason

    def test_missing_input_file_is_not_found(self, capsys, tmp_path):
        code, document = _error(
            capsys, "files", "read", "--input-file", str(tmp_path / "no.json")
        )
        assert code == 3
        assert document["code"] == "not_found"

    def test_malformed_input_file_is_a_data_error(self, capsys, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        code, document = _error(capsys, "files", "read", "--input-file", str(bad))
        assert code == 7
        assert document["code"] == "data_error"

    @pytest.mark.parametrize(
        "argv",
        [
            ["calc", "mean", "--values=-1"],
            ["calc", "divide", "--numerator", "1", "--denominator", "0"],
        ],
    )
    def test_impossible_calculation(self, capsys, argv):
        code, document = _error(capsys, *argv)
        assert code == 13
        assert document["code"] == "calculation_error"

    def test_a_forbidden_path_has_its_own_exit_code(self, capsys, monkeypatch):
        def refused(*args, **kwargs):
            raise ForbiddenPathError(
                "Path is outside the allowed directories",
                details={"option": "output", "path": "/etc/x"},
            )

        monkeypatch.setattr(CLI_MAIN, "run_command", refused)
        code, document = _error(capsys, *ADD)
        assert code == 12
        assert document["code"] == "forbidden"

    def test_a_bug_is_an_internal_error(self, capsys, monkeypatch):
        def broken(*args, **kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(CLI_MAIN, "run_command", broken)
        code, document = _error(capsys, *ADD)
        assert code == 1
        assert document["code"] == "internal_error"
        assert document["details"] == {"exception": "RuntimeError"}
        assert document["command"] == "calc add"

    def test_calculation_errors_keep_their_class_through_the_cli(
        self, capsys, monkeypatch
    ):
        def failing(*args, **kwargs):
            raise CalculationError("no result", details={"reason": "degenerate"})

        monkeypatch.setattr(CLI_MAIN, "run_command", failing)
        code, document = _error(capsys, *ADD)
        assert (code, document["code"]) == (13, "calculation_error")
        assert document["details"] == {"reason": "degenerate"}

    @pytest.mark.parametrize("flag", [[], ["--json"]])
    def test_the_last_line_of_stderr_is_the_error_document(self, capsys, flag):
        code, out, err = _run(capsys, "calc", "add", "--a", "1", *flag)
        assert code == 2 and out == ""
        document = _error_document(err.splitlines()[-1])
        assert document["exit_code"] == code
        assert err.endswith("\n")

    def test_readable_error_comes_before_the_document(self, capsys):
        argv = ("calc", "add", "--a", "1")
        code, readable, document = _readable_error(capsys, *argv, "--lang", "en")
        assert code == 2
        assert document["code"] == "validation_error"
        assert readable == [
            _first_line("validation_error", "en"),
            "  " + document["message"],
            f"{text('hint', 'en')}: {document['hint']}",
        ]

    @pytest.mark.parametrize(
        ("argv", "said"),
        [
            (("calc", "add", "--a", "1"), "Brak wymaganej opcji --b"),
            (("calc", "add", "--a", "x", "--b", "1"), "--a: x to nie jest liczba"),
            (("calc", "add", "--a", "1", "--bogus", "2"), "--bogus"),
            (("calc", "add", "--a", "1", "--a", "2", "--b", "1"), "--a"),
            (("calc", "mean", "--values", "1", "--mode", "median"), "median"),
            (("calc", "divide", "--numerator", "-1", "--denominator", "1"), "-1"),
            (("cal",), "cal"),
            (("files", "read", "--input-file", "absent.json"), "absent.json"),
        ],
    )
    def test_a_polish_reader_gets_the_error_and_the_hint_in_polish(
        self, capsys, argv, said
    ):
        _, readable, document = _readable_error(capsys, *argv)
        assert said in readable[1]
        assert document["message"] not in "\n".join(readable)
        assert document["hint"] not in "\n".join(readable)

    def test_with_json_stderr_holds_only_the_document(self, capsys):
        code, out, err = _run(capsys, "calc", "add", "--a", "1", "--json")
        assert code == 2 and out == ""
        assert len(err.splitlines()) == 1

    def test_json_flag_anywhere_selects_the_json_only_error(self, capsys):
        # --json after a broken option: the error has no readable part.
        code, out, err = _run(capsys, "calc", "add", "--bogus", "--json")
        assert code == 2 and out == ""
        assert _error_document(err)["code"] == "validation_error"

    def test_a_usage_error_is_reported_like_the_others(self, capsys):
        code, readable, document = _readable_error(capsys, "calc", "add", "--bogus")
        assert code == 2
        assert readable[0] == _first_line("validation_error", "pl")
        assert document["details"]["reason"] == "unknown_option"

    def test_ctrl_c_is_an_outcome_without_an_error_document(self, capsys, monkeypatch):
        def interrupted(*args, **kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(CLI_MAIN, "run_command", interrupted)
        code, out, err = _run(capsys, *ADD)
        assert (code, out, err) == (130, "", text("interrupted", "pl") + "\n")
        code, out, err = _run(capsys, *ADD, "--json", "--lang", "en")
        assert (code, out, err) == (130, "", text("interrupted", "en") + "\n")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
class TestSigterm:
    """``SIGTERM`` ends the command with the registry code ``terminated``."""

    @staticmethod
    def _terminate(*args, **kwargs):
        os.kill(os.getpid(), signal.SIGTERM)
        raise AssertionError("the handler should have raised")

    def test_the_signal_becomes_the_terminated_error(self, capsys, monkeypatch):
        monkeypatch.setattr(CLI_MAIN, "run_command", self._terminate)
        code, readable, document = _readable_error(capsys, *ADD)
        assert code == 143
        assert document["code"] == "terminated"
        assert document["exit_code"] == 143
        assert document["command"] == "calc add"
        assert readable[0] == _first_line("terminated", "pl")

    def test_with_json_only_the_document_is_printed(self, capsys, monkeypatch):
        monkeypatch.setattr(CLI_MAIN, "run_command", self._terminate)
        code, document = _error(capsys, *ADD)
        assert (code, document["code"]) == (143, "terminated")

    def test_the_previous_handler_is_restored(self, capsys, monkeypatch):
        def previous(signum, frame):
            raise AssertionError("not called")

        monkeypatch.setattr(CLI_MAIN, "run_command", self._terminate)
        old = signal.signal(signal.SIGTERM, previous)
        try:
            assert _run(capsys, *ADD, "--json")[0] == 143
            assert signal.getsignal(signal.SIGTERM) is previous
            assert _run(capsys, "--version")[0] == 0
            assert signal.getsignal(signal.SIGTERM) is previous
        finally:
            signal.signal(signal.SIGTERM, old)

    def test_a_real_process_exits_with_143(self):
        code = (
            "import importlib, os, signal, sys\n"
            "from tests.toy import TOOL\n"
            "m = importlib.import_module('szkarpawa.cli.main')\n"
            "def run(*a, **k):\n"
            "    os.kill(os.getpid(), signal.SIGTERM)\n"
            "m.run_command = run\n"
            "sys.exit(m.main(TOOL, ['calc', 'add', '--a', '1', '--b', '2']))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            check=False,
        )
        assert result.returncode == 143
        assert result.stdout == ""
        assert _error_document(result.stderr.splitlines()[-1])["code"] == "terminated"


class TestLogging:
    """``-v``, ``-q`` and ``TOY_LOG_LEVEL`` set the log on stderr (DEV-12.2)."""

    @staticmethod
    def _noisy(monkeypatch):
        """Make the operation log at every level, in a logger of the tool's package."""
        original = CLI_MAIN.run_command

        def run(tool, command, options=None):
            logger = logging.getLogger("tests.toy.noise")
            logger.debug("a debug note")
            logger.info("an info note")
            logger.warning("a warning note")
            logger.error("an error note")
            return original(tool, command, options)

        monkeypatch.setattr(CLI_MAIN, "run_command", run)

    def test_default_shows_warnings_and_errors(self, capsys, monkeypatch):
        self._noisy(monkeypatch)
        code, out, err = _run(capsys, *ADD, "--json")
        assert code == 0
        assert json.loads(out)["command"] == "calc add"
        assert "WARNING tests.toy.noise: a warning note" in err
        assert "ERROR tests.toy.noise: an error note" in err
        assert "an info note" not in err and "a debug note" not in err

    def test_verbose_shows_debug(self, capsys, monkeypatch):
        self._noisy(monkeypatch)
        code, out, err = _run(capsys, *ADD, "--json", "-v")
        assert code == 0
        assert out.count("\n") == 1, "logs never reach stdout"
        assert "DEBUG tests.toy.noise: a debug note" in err
        lines = err.splitlines()
        assert any(line.startswith("DEBUG szkarpawa.cli.main: ") for line in lines)

    def test_verbose_flag_may_come_before_the_command(self, capsys, monkeypatch):
        self._noisy(monkeypatch)
        _, _, err = _run(capsys, "--verbose", *ADD)
        assert "a debug note" in err

    def test_quiet_shows_errors_only(self, capsys, monkeypatch):
        self._noisy(monkeypatch)
        _, _, err = _run(capsys, *ADD, "--quiet")
        assert "an error note" in err
        assert "a warning note" not in err

    @pytest.mark.parametrize("variable", ["TOY_LOG_LEVEL", "NOGAT_LOG_LEVEL"])
    def test_the_environment_sets_the_level(self, capsys, monkeypatch, variable):
        self._noisy(monkeypatch)
        monkeypatch.setenv(variable, "info")
        _, _, err = _run(capsys, *ADD)
        assert "an info note" in err and "a debug note" not in err

    def test_the_flags_win_over_the_environment(self, capsys, monkeypatch):
        self._noisy(monkeypatch)
        monkeypatch.setenv("TOY_LOG_LEVEL", "debug")
        _, _, err = _run(capsys, *ADD, "-q")
        assert "a debug note" not in err and "a warning note" not in err

    def test_the_settings_file_sets_the_level(self, capsys, monkeypatch, tmp_path):
        self._noisy(monkeypatch)
        settings = tmp_path / "nogat.toml"
        settings.write_text('[toy]\nlog_level = "error"\n', encoding="utf-8")
        monkeypatch.setenv("NOGAT_CONFIG", str(settings))
        _, _, err = _run(capsys, *ADD)
        assert "a warning note" not in err and "an error note" in err

    def test_an_invalid_level_in_the_environment_is_an_error(self, capsys, monkeypatch):
        monkeypatch.setenv("TOY_LOG_LEVEL", "loud")
        code, document = _error(capsys, *ADD)
        assert code == 2
        assert document["details"]["reason"] == "invalid_level"
        assert document["details"]["name"] == "TOY_LOG_LEVEL"

    def test_verbose_and_quiet_exclude_each_other(self, capsys):
        code, document = _error(capsys, *ADD, "-v", "-q")
        assert code == 2
        assert document["details"]["reason"] == "exclusive_options"

    def test_the_error_document_stays_the_last_line_with_logs(self, capsys):
        code, out, err = _run(capsys, "calc", "add", "--a", "1", "-v")
        assert code == 2 and out == ""
        lines = err.splitlines()
        assert _error_document(lines[-1])["code"] == "validation_error"
        assert any(line.startswith("DEBUG szkarpawa.cli.main: ") for line in lines)

    def test_the_loggers_are_left_as_they_were(self, capsys, monkeypatch):
        loggers = [logging.getLogger(name) for name in ("tests.toy", "szkarpawa")]
        before = [(list(logger.handlers), logger.level) for logger in loggers]
        self._noisy(monkeypatch)
        _run(capsys, *ADD, "-v")
        _run(capsys, "calc", "add", "-q")  # an error
        assert [(list(logger.handlers), logger.level) for logger in loggers] == before

    def test_nothing_is_logged_by_help_and_schema(self, capsys):
        for argv in (["--help"], ["calc", "add", "--schema", "-v"], ["-V"]):
            _, _, err = _run(capsys, *argv)
            assert err == ""


class TestStreams:
    """Output encoding and closed pipes."""

    def test_unencodable_summary_is_degraded_not_fatal(self, monkeypatch):
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="ascii", write_through=True)
        monkeypatch.setattr(sys, "stdout", stdout)
        assert main(TOOL, ["commands", "list"]) == 0
        printed = stdout.buffer.getvalue().decode("ascii")
        assert printed.startswith("commands list: ")
        assert "?" in printed

    def test_unencodable_json_is_escaped_and_lossless(self, monkeypatch):
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="ascii", write_through=True)
        monkeypatch.setattr(sys, "stdout", stdout)
        argv = ["commands", "schema", "--command", "calc add", "--json"]
        assert main(TOOL, argv) == 0
        raw = stdout.buffer.getvalue().decode("ascii")
        assert "\\u" in raw
        expected = TOOL.run_command("commands schema", {"command": "calc add"})
        assert json.loads(raw) == expected.to_dict()

    def test_a_stream_without_an_encoding_keeps_the_text(self, monkeypatch):
        stdout = io.StringIO()
        monkeypatch.setattr(sys, "stdout", stdout)
        argv = ["commands", "schema", "--command", "calc add", "--json"]
        assert main(TOOL, argv) == 0
        raw = stdout.getvalue()
        assert "ś" in raw and "\\u" not in raw

    def test_closed_pipe_ends_quietly(self, monkeypatch, capsys):
        class ClosedPipe(io.StringIO):
            def write(self, text):
                raise BrokenPipeError

        monkeypatch.setattr(sys, "stdout", ClosedPipe())
        assert main(TOOL, ["commands", "list"]) == 0
        assert capsys.readouterr().err == ""


def _headline(key, lang, **values):
    """The first sentence of a description: the first line of its help (AGI-3.7)."""
    return text(key, lang, **values).partition(". ")[0] + "."


@pytest.fixture
def mcp_stub(monkeypatch):
    """Replace the MCP server of ``szkarpawa.mcp.server``; record its starts."""
    server = importlib.import_module("szkarpawa.mcp.server")
    starts = []

    def run_stdio(tool, **kwargs):
        starts.append(tool)

    monkeypatch.setattr(server, "run_stdio", run_stdio)
    return starts


class TestMcp:
    """``toy mcp`` starts the MCP server; it is not a catalog command.

    The options of the server reach it: ``tests/integration/test_mcp.py`` serves the
    toy through ``toy mcp`` in a process (``TestCommandLine``).
    """

    def test_starts_the_server_and_prints_nothing(self, capsys, mcp_stub):
        assert _run(capsys, "mcp") == (0, "", "")
        assert len(mcp_stub) == 1

    def test_help_flag_before_the_word(self, capsys, mcp_stub):
        code, out, _ = _run(capsys, "--help", "mcp")
        assert code == 0
        assert "--allow-dir DIR" in out
        assert mcp_stub == []

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_help_starts_with_what_the_command_does(self, capsys, mcp_stub, lang):
        code, out, _ = _run(capsys, "mcp", "--help", "--lang", lang)
        assert code == 0
        assert out.splitlines()[0] == _headline("mcp_description", lang)
        assert "--allow-writes" in out and "--tools FAMILIES" in out
        assert mcp_stub == []

    def test_unknown_argument(self, capsys, mcp_stub):
        code, document = _error(capsys, "mcp", "--bogus")
        assert code == 2
        assert document["details"]["reason"] == "unknown_option"
        assert mcp_stub == []

    @pytest.mark.parametrize(
        "argv", [("mcp", "--lang", "en"), ("--lang", "pl", "mcp"), ("mcp", "--lang=en")]
    )
    def test_the_general_flag_lang_is_accepted(self, capsys, mcp_stub, argv):
        assert _run(capsys, *argv) == (0, "", "")
        assert len(mcp_stub) == 1

    def test_the_language_setting_of_the_environment_does_not_matter(
        self, capsys, mcp_stub, monkeypatch
    ):
        monkeypatch.setenv("TOY_LANG", "en")
        assert _run(capsys, "mcp") == (0, "", "")
        assert len(mcp_stub) == 1

    def test_a_missing_sdk_is_a_missing_dependency_with_the_extra(
        self, capsys, monkeypatch
    ):
        # A None entry makes an import fail like an uninstalled package; the SDK
        # modules may be cached by other tests, so every one of them is blocked.
        for name in ("mcp", "mcp.server", "mcp.server.stdio", "mcp_types", "anyio"):
            monkeypatch.setitem(sys.modules, name, None)
        code, readable, document = _readable_error(capsys, "mcp")
        assert code == 6
        assert document["code"] == "missing_dependency"
        assert document["details"]["extra"] == "mcp"
        assert install_command("mcp") in document["hint"]
        assert readable[0] == _first_line("missing_dependency", "pl")


@pytest.fixture
def serve_stub(monkeypatch):
    """Replace ``szkarpawa.server.serve``; record the warnings it is started with."""
    server = importlib.import_module("szkarpawa.server")
    starts = []

    def serve(tool, *, host, port, warnings=(), **kwargs):
        starts.append([code for code, _ in warnings])
        return {}

    monkeypatch.setattr(server, "serve", serve)
    return starts


class TestServer:
    """``toy server`` starts the REST server; it is not a catalog command."""

    @pytest.mark.parametrize("argv", [("server", "--help"), ("--help", "server")])
    def test_help_names_the_options(self, capsys, serve_stub, argv):
        code, out, err = _run(capsys, *argv)
        assert (code, err) == (0, "")
        assert "--host HOST" in out and "--port PORT" in out
        assert serve_stub == []

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_help_starts_with_what_the_command_does(self, capsys, serve_stub, lang):
        _, out, _ = _run(capsys, "server", "--help", "--lang", lang)
        headline = _headline(
            "server_description", lang, tool="toy", variable="TOY_API_KEY_FILE"
        )
        assert out.splitlines()[0] == headline
        assert "TOY_API_KEY_FILE" in out, "the help names the file of the run key"

    @pytest.mark.parametrize(
        "argv",
        [
            ("server", "--lang", "en"),
            ("--lang", "pl", "server"),
            ("server", "--lang=en"),
        ],
    )
    def test_the_general_flag_lang_is_accepted(self, capsys, serve_stub, argv):
        assert _run(capsys, *argv)[0] == 0
        assert len(serve_stub) == 1

    @pytest.mark.parametrize(
        ("argv", "reason"),
        [
            (("--bogus",), "unknown_option"),
            (("--port",), "missing_value"),
            (("--port", "70000"), "out_of_range"),
            (("--port", "eighty"), "wrong_type"),
            (("--port", "-1"), "wrong_type"),
        ],
    )
    def test_a_wrong_argument_is_a_validation_error(
        self, capsys, serve_stub, argv, reason
    ):
        code, document = _error(capsys, "server", *argv)
        assert code == 2
        assert document["details"]["reason"] == reason
        assert serve_stub == []

    def test_a_server_of_this_computer_has_no_warning(self, capsys, serve_stub):
        assert _run(capsys, "server", "--port", "0") == (0, "", "")
        assert serve_stub == [[]]

    def test_a_server_beyond_this_computer_warns_that_nothing_protects_it(
        self, capsys, serve_stub
    ):
        assert _run(capsys, "server", "--host", "0.0.0.0", "--port", "0")[0] == 0
        assert serve_stub == [["exposed_without_auth"]]

    def test_a_server_that_asks_its_clients_for_a_key_has_no_such_warning(
        self, capsys, serve_stub, keys
    ):
        (keys / "toy-front.key").write_text(f"latarnik {'1a' * 32}\n")
        assert _run(capsys, "server", "--host", "0.0.0.0", "--port", "0")[0] == 0
        assert serve_stub == [[]]

    def test_the_setting_gives_the_port(self, capsys, serve_stub, monkeypatch):
        monkeypatch.setenv("TOY_PORT", "8123")
        _, out, _ = _run(capsys, "server", "--help", "--lang", "en")
        assert text("server_port", "en", port=8123) in " ".join(out.split())

    def test_a_missing_extra_is_a_missing_dependency_with_the_extra(
        self, capsys, monkeypatch
    ):
        for name in ("starlette", "uvicorn"):
            monkeypatch.setitem(sys.modules, name, None)
        code, readable, document = _readable_error(capsys, "server", "--port", "0")
        assert code == 6
        assert document["code"] == "missing_dependency"
        assert document["details"]["extra"] == "server"
        assert install_command("server") in document["hint"]
        assert readable[0] == _first_line("missing_dependency", "pl")


class TestModuleExecution:
    """The toy's program (``python -m tests.toy``) reports its status to the OS."""

    def _python(self, *argv):
        return subprocess.run(
            [sys.executable, "-m", "tests.toy", *argv],
            capture_output=True,
            text=True,
            cwd=REPO_ROOT,
            check=False,
        )

    def test_version(self):
        result = self._python("--version")
        assert result.returncode == 0
        assert result.stdout == VERSION
        assert result.stderr == ""

    def test_exit_status_is_the_error_code(self):
        result = self._python("calc", "add", "--a", "1", "--json")
        assert result.returncode == 2
        assert result.stdout == ""
        assert _error_document(result.stderr)["code"] == "validation_error"

    def test_the_last_stderr_line_is_the_document_without_json_too(self):
        result = self._python("calc", "add", "--a", "1")
        assert result.returncode == 2
        assert result.stdout == ""
        assert _error_document(result.stderr.splitlines()[-1])["exit_code"] == 2
        assert len(result.stderr.splitlines()) > 1

    def test_calculation_error_exit_status(self):
        result = self._python("calc", "mean", "--values=-1", "--json")
        assert result.returncode == 13

    def test_a_partial_batch_exit_status(self):
        calls = json.dumps([SUCCEEDING, FAILING])
        result = self._python("commands", "batch", "--calls", calls, "--json")
        assert result.returncode == 10
        assert json.loads(result.stdout)["status"] == "partial"
