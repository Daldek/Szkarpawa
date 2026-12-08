"""Contract tests of the command catalog (AGI-2, AGI-4, DEV-19) on the toy tool.

Every command of the toy's catalog, the framework's among them, is exercised through
its own examples: each one runs offline from the repository root, produces a
``toy-result/1`` envelope that validates against Nogat's ``result-1`` (the copy that
Szkarpawa ships) and contains the ``example_results`` excerpt that the catalog
publishes. The catalog documents validate against ``commands-1`` and
``command-list-1`` and carry the ``computation_version`` of every command.

Ported from Hydrolog's ``tests/contract/test_catalog.py``.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import pytest

from szkarpawa import Command, Option, RangeCheck, Tool, TypicalRange
from szkarpawa.catalog.document import catalog_document
from szkarpawa.schemas import error_registry, validator
from tests.toy import TOOL

ROOT = Path(__file__).resolve().parents[2]
"""The repository root, which the examples name their input files from."""
COMMANDS = TOOL.commands()
# What the catalog documents list: a replaced command is left out (Nogat ECO-108).
LISTED = TOOL.listed_commands()
ERROR_CODES = {entry["code"] for entry in error_registry()["errors"]}
RELATIVE_TOLERANCE = 1e-5


def contains(actual: Any, excerpt: Any, path: str = "result") -> list[str]:
    """List how ``excerpt`` is not contained in ``actual`` (empty when it is).

    Containment: a mapping is a subset of the actual mapping, a list is a prefix of
    the actual list, numbers are equal within a relative tolerance of ``1e-5`` and
    everything else is equal.
    """
    if isinstance(excerpt, dict):
        if not isinstance(actual, dict):
            return [f"{path}: expected an object, got {type(actual).__name__}"]
        problems: list[str] = []
        for key, value in excerpt.items():
            if key not in actual:
                problems.append(f"{path}.{key}: missing")
            else:
                problems += contains(actual[key], value, f"{path}.{key}")
        return problems
    if isinstance(excerpt, list):
        if not isinstance(actual, list):
            return [f"{path}: expected a list, got {type(actual).__name__}"]
        if len(actual) < len(excerpt):
            return [f"{path}: {len(actual)} items, excerpt has {len(excerpt)}"]
        problems = []
        for index, value in enumerate(excerpt):
            problems += contains(actual[index], value, f"{path}[{index}]")
        return problems
    if isinstance(excerpt, bool) or excerpt is None or isinstance(excerpt, str):
        return (
            []
            if actual == excerpt and type(actual) is type(excerpt)
            else [f"{path}: {actual!r} != {excerpt!r}"]
        )
    if isinstance(actual, bool) or not isinstance(actual, int | float):
        return [f"{path}: {actual!r} is not a number"]
    if math.isclose(actual, excerpt, rel_tol=RELATIVE_TOLERANCE, abs_tol=0.0):
        return []
    return [f"{path}: {actual!r} != {excerpt!r}"]


def _violations(schema: str, document: dict[str, Any]) -> list[str]:
    return [error.message for error in validator(schema).iter_errors(document)]


class TestContains:
    """The containment rule that the example results are checked with."""

    def test_a_mapping_is_a_subset(self):
        assert contains({"a": 1, "b": 2}, {"a": 1}) == []
        assert contains({"a": 1}, {"b": 1}) != []

    def test_a_list_is_a_prefix(self):
        assert contains([1, 2, 3], [1, 2]) == []
        assert contains([1, 2, 3], [2, 3]) != []
        assert contains([1], [1, 2]) != []

    def test_numbers_are_equal_within_the_relative_tolerance(self):
        assert contains(100000.0, 100000.5) == []
        assert contains(100000.0, 100002.0) != []
        assert contains(1, 1.0) == []

    def test_a_bool_is_not_a_number_and_strings_are_exact(self):
        assert contains(1, True) != []
        assert contains(True, 1) != []
        assert contains("a", "a") == []
        assert contains("a", "A") != []
        assert contains(None, None) == []


def _is_output(command: Command, name: str) -> bool:
    return command.option(name).path_role == "output"


def _example_options(
    command: Command, example: dict[str, Any], tmp_path: Path
) -> dict[str, Any]:
    """The options of an example with every output path moved into ``tmp_path``."""
    options = dict(example)
    for name, value in example.items():
        if _is_output(command, name):
            options[name] = str(tmp_path / Path(str(value)).name)
    return options


def _writing_example(command: Command, tmp_path: Path) -> dict[str, Any]:
    """The first example of ``command`` that names an output, as a real run.

    The example without ``check``, its outputs moved into ``tmp_path``; a command
    none of whose examples names an output is skipped.
    """
    for example in command.examples:
        if any(_is_output(command, name) for name in example):
            run = {name: value for name, value in example.items() if name != "check"}
            return _example_options(command, run, tmp_path)
    pytest.skip("no example of the command names an output")


def _examples() -> list[Any]:
    return [
        pytest.param(command, number, id=f"{command.name}#{number}")
        for command in COMMANDS
        for number in range(len(command.examples))
    ]


def _run(command: Command, options: dict[str, Any]) -> dict[str, Any]:
    return TOOL.run_command(command, options).to_dict()


@pytest.fixture
def repository_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run from the repository root: examples name their input files relative to it."""
    monkeypatch.chdir(ROOT)


@pytest.mark.usefixtures("repository_root")
class TestExamples:
    """Each example of each command runs and yields what the catalog promises."""

    @pytest.mark.parametrize(("command", "number"), _examples())
    def test_the_example_runs_and_contains_its_excerpt(self, command, number, tmp_path):
        example = dict(command.examples[number])
        envelope = _run(command, _example_options(command, example, tmp_path))
        assert envelope["status"] == "ok"
        assert envelope["command"] == command.name
        problems = contains(envelope["result"], dict(command.example_results[number]))
        assert problems == []

    @pytest.mark.parametrize(("command", "number"), _examples())
    def test_the_envelope_validates_against_result_1(self, command, number, tmp_path):
        example = dict(command.examples[number])
        envelope = _run(command, _example_options(command, example, tmp_path))
        assert _violations("result-1", envelope) == []

    @pytest.mark.parametrize(("command", "number"), _examples())
    def test_the_result_schema_is_the_declared_one(self, command, number, tmp_path):
        example = dict(command.examples[number])
        envelope = _run(command, _example_options(command, example, tmp_path))
        expected = "toy-plan/1" if example.get("check") else command.result_schema
        assert envelope["result"]["schema"] == expected
        assert envelope["check"] is bool(example.get("check", False))

    @pytest.mark.parametrize(("command", "number"), _examples())
    def test_the_envelope_carries_the_computation_version_of_the_command(
        self, command, number, tmp_path
    ):
        example = dict(command.examples[number])
        envelope = _run(command, _example_options(command, example, tmp_path))
        assert envelope["computation_version"] == command.computation_version

    @pytest.mark.parametrize(("command", "number"), _examples())
    def test_the_inputs_echo_the_example_options(self, command, number, tmp_path):
        example = dict(command.examples[number])
        envelope = _run(command, _example_options(command, example, tmp_path))
        assert set(example) <= set(envelope["inputs"])
        for option in command.options:
            if option.default is not None:
                assert option.name in envelope["inputs"], option.name

    @pytest.mark.parametrize(
        "command", [c for c in COMMANDS if c.writes], ids=lambda c: c.name
    )
    def test_a_writing_command_lists_its_files_inside_the_result(
        self, command, tmp_path
    ):
        options = _writing_example(command, tmp_path)
        envelope = _run(command, options)
        listed = envelope["result"].get("files", [])
        outputs = [name for name in options if _is_output(command, name)]
        assert sorted(record["path"] for record in listed) == sorted(
            str(Path(options[name]).resolve()) for name in outputs
        )
        for record in listed:
            assert record["status"] == "written"
            assert record["size_bytes"] == Path(record["path"]).stat().st_size
        assert "files" not in envelope
        assert sorted(os.listdir(tmp_path)) == sorted(
            Path(record["path"]).name for record in listed
        )
        assert _violations("result-1", envelope) == []

    @pytest.mark.parametrize(
        "command", [c for c in COMMANDS if c.writes], ids=lambda c: c.name
    )
    def test_check_plans_the_writing_example_and_writes_nothing(
        self, command, tmp_path
    ):
        options = _writing_example(command, tmp_path)
        envelope = TOOL.check_command(command, options).to_dict()
        assert envelope["check"] is True
        assert envelope["result"]["schema"] == "toy-plan/1"
        assert {t["action"] for t in envelope["result"]["targets"]} == {"write"}
        assert "files" not in envelope["result"]
        assert os.listdir(tmp_path) == []
        assert _violations("result-1", envelope) == []


RANGES_TOOL = Tool(
    name="toy",
    title="Toy",
    version="1.0.0",
    package="tests.toy",
    ref="tests.toy:TOOL",
    summary="A tool of the tests.",
    summary_pl="Narzędzie testów.",
    groups=(),
    ranges=(
        TypicalRange(
            "toy_lag",
            "timestep",
            0.0,
            0.25,
            "min",
            "A share of a source of the tests",
            "Udział ze źródła testów",
            relative_to="time_to_peak",
        ),
        TypicalRange(
            "toy_record",
            "years",
            30.0,
            None,
            "years",
            "A length of a source of the tests",
            "Długość ze źródła testów",
            notice="short_list",
        ),
    ),
)
"""A tool whose table has a range of shares and a range with one bound."""
RANGES_COMMAND = Command(
    name="demo ranges",
    operation_id="toy_demo_ranges",
    summary="Demo.",
    summary_pl="Demo PL.",
    description="Demo description.",
    description_pl="Opis demonstracyjny.",
    function="tests.toy.operations.calc_add",
    options=(Option("timestep", "number", "A timestep.", "Krok czasu."),),
    examples=({},),
    example_results=({},),
    result_schema="toy-demo-ranges/1",
    typical_ranges=(
        RangeCheck("toy_lag", "timestep", inputs=("timestep",)),
        RangeCheck("toy_record", "years", result="n_years"),
    ),
)


class TestCatalogDocument:
    """The ``toy-commands/1`` and ``toy-command-list/1`` documents."""

    def test_it_validates_against_commands_1(self):
        assert _violations("commands-1", catalog_document(TOOL, COMMANDS)) == []

    def test_every_single_command_document_validates_too(self):
        for command in COMMANDS:
            document = catalog_document(TOOL, (command,), typical_ranges=True)
            assert _violations("commands-1", document) == [], command.name

    def test_the_command_list_validates_against_command_list_1(self):
        assert _violations("command-list-1", TOOL.list_commands().to_dict()) == []
        page = TOOL.run_command("commands list", {"limit": 2}).to_dict()["result"]
        assert _violations("command-list-1", page) == []

    def test_both_documents_carry_the_computation_version_of_each_command(self):
        declared = {command.name: command.computation_version for command in LISTED}
        listed = TOOL.list_commands().to_dict()["commands"]
        described = catalog_document(TOOL, LISTED)["commands"]
        for entries in (listed, described):
            assert {e["name"]: e["computation_version"] for e in entries} == declared
        assert declared["calc divide"] == 2

    @pytest.mark.parametrize(
        ("command", "method", "parameter", "inputs", "notice", "verified"),
        [
            (
                "calc divide",
                "toy_ratio",
                "denominator",
                ["denominator"],
                "outside_applicability",
                True,
            ),
            # a field of the record beside the option: the inputs need not be options
            (
                "calc scale",
                "scale",
                "factor",
                ["factor", "limit"],
                "outside_unverified_range",
                False,
            ),
        ],
    )
    def test_the_document_of_one_command_serves_its_typical_ranges(
        self,
        command: str,
        method: str,
        parameter: str,
        inputs: list[str],
        notice: str,
        verified: bool,
    ) -> None:
        """What a client reads instead of keeping numbers: the bounds, the inputs the
        value comes from, the source in both languages and whether it is verified."""
        envelope = TOOL.run_command("commands schema", {"command": command}).to_dict()
        (entry,) = envelope["result"]["commands"]
        assert TOOL.command_schema(command).to_dict()["commands"] == [entry]
        table = TOOL.typical_range(method, parameter)
        found = {(r["method"], r["parameter"]): r for r in entry["typical_ranges"]}
        assert found[(method, parameter)] == {
            "method": method,
            "parameter": parameter,
            "inputs": inputs,
            "minimum": table.minimum,
            "maximum": table.maximum,
            "unit": table.unit,
            "notice": notice,
            "verified": verified,
            "source": table.source,
            "i18n": {"pl": {"source": table.source_pl}},
        }

    def test_a_range_of_shares_and_a_range_of_a_result_field(self):
        """Bounds that are shares of a result field, and a value of the result with
        one bound and a notice of its own."""
        (entry,) = RANGES_TOOL.command_schema(RANGES_COMMAND).to_dict()["commands"]
        shares, record = entry["typical_ranges"]
        assert shares["inputs"] == ["timestep"]
        assert (shares["minimum"], shares["maximum"]) == (0.0, 0.25)
        assert shares["relative_to"] == "time_to_peak"
        assert "result" not in shares
        assert (record["inputs"], record["result"]) == ([], "n_years")
        assert (record["minimum"], record["maximum"]) == (30.0, None)
        assert (record["notice"], record["verified"]) == ("short_list", True)
        assert "relative_to" not in record
        document = catalog_document(RANGES_TOOL, (RANGES_COMMAND,), typical_ranges=True)
        assert _violations("commands-1", document) == []

    def test_no_page_of_the_catalog_carries_typical_ranges(self) -> None:
        """Not even a page of one command: only the document of one command does."""
        entries: list[dict[str, Any]] = []
        options: dict[str, Any] = {"limit": 1}
        while True:
            envelope = TOOL.run_command("commands schema", options).to_dict()
            entries += envelope["result"]["commands"]
            if not envelope["page"]["truncated"]:
                break
            options = {"limit": 1, "cursor": envelope["page"]["next_cursor"]}
        assert [entry["name"] for entry in entries] == [c.name for c in LISTED]
        assert [entry["name"] for entry in entries if "typical_ranges" in entry] == []
        assert "typical_ranges" not in catalog_document(TOOL, COMMANDS)["commands"][1]

    def test_it_lists_every_command_once_in_catalog_order(self):
        names = [
            entry["name"] for entry in catalog_document(TOOL, COMMANDS)["commands"]
        ]
        assert names == [command.name for command in COMMANDS]
        assert len(set(names)) == len(names)


class TestInvariants:
    """Rules that every declaration of the catalog obeys."""

    def test_operation_ids_are_unique_prefixed_and_short(self):
        ids = [command.operation_id for command in COMMANDS]
        assert len(set(ids)) == len(ids)
        for command in COMMANDS:
            assert command.operation_id.startswith("toy_")
            assert command.result_schema.startswith("toy-")
            assert len(command.operation_id) <= 48

    def test_the_core_family_has_at_most_ten_commands(self):
        core = [c.name for c in COMMANDS if "core" in c.families]
        assert 0 < len(core) <= 10

    def test_effects_derive_from_the_path_roles(self):
        for command in COMMANDS:
            writes = any(o.path_role == "output" for o in command.options)
            assert command.effects.read_only is (not writes), command.name
            assert command.effects.writes == ("replace" if writes else "none")
            assert command.effects.destructive is writes
            # only the toy's provider is online
            network = command.name == "net fetch"
            assert command.effects.network is network, command.name

    def test_a_command_with_check_is_its_own_check_and_the_others_have_none(self):
        """Every writing command plans itself."""
        for command in COMMANDS:
            options = {o.name for o in command.options}
            if command.writes:
                assert {"force", "check"} <= options, command.name
                assert command.option("force").type == "boolean"
            else:
                assert "force" not in options, command.name
            if "check" in options:
                assert command.check == command.name
                assert command.option("check").type == "boolean"
            else:
                assert command.check is None
        assert [c.name for c in COMMANDS if c.check and not c.writes] == []

    def test_errors_are_registry_codes(self):
        for command in COMMANDS:
            assert set(command.errors) <= ERROR_CODES, command.name
            assert "internal_error" not in command.errors

    def test_a_writing_command_declares_the_conflict(self):
        for command in COMMANDS:
            if command.writes:
                assert "conflict" in command.errors, command.name

    def test_the_result_schema_is_unique_per_command(self):
        schemas = [command.result_schema for command in COMMANDS]
        assert len(set(schemas)) == len(schemas)

    def test_every_choice_has_a_meaning_in_both_languages(self):
        for command in COMMANDS:
            for option in command.options:
                if option.type == "choice":
                    assert set(option.meanings) == set(option.choices), option.name
                    assert set(option.meanings_pl) == set(option.choices), option.name

    def test_every_example_is_a_valid_call(self):
        for command in COMMANDS:
            for example in command.examples:
                TOOL.validate_command(command, example)

    def test_machine_texts_are_english_and_translations_exist(self):
        """The catalog document has no Polish outside ``i18n``."""
        for entry in catalog_document(TOOL, COMMANDS)["commands"]:
            assert entry["i18n"]["pl"]["summary"] != entry["summary"], entry["name"]
            assert len(entry["i18n"]["pl"]["rules"]) == len(entry["rules"])
