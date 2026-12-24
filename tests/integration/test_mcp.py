"""Tests for the MCP server (AGI section 5): tools, schemas, modes, calls, stdio.

The SDK client talks to the server of the toy tool in memory
(``Client(create_server(TOOL, ...))``); the classes at the end start the server as a
real process on stdio. Everything runs the toy's real catalog and operations.
"""

import contextlib
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("mcp")

import anyio
import mcp.types as types
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.shared.exceptions import MCPError

from szkarpawa import Tool, schemas
from szkarpawa.catalog import input_schema
from szkarpawa.exceptions import ERROR_CODES, InvalidParameterError, NotFoundError
from szkarpawa.guide import principles
from szkarpawa.mcp import create_server
from szkarpawa.mcp._instructions import MAX_CHARS
from szkarpawa.mcp.server import main, run_arguments
from tests.toy import TOOL

ROOT = Path(__file__).resolve().parents[2]
RECORD = ROOT / "tests" / "toy" / "data" / "record.json"
# The MCP tool list names the listed commands: a replaced one (``calc sum``, the group
# ``legacy``) is left out but still answers a call (Nogat ECO-108).
COMMANDS = TOOL.listed_commands()
TOOLS = [c for c in COMMANDS if c.agent_tool]
WRITING = [c for c in COMMANDS if c.writes]
ALWAYS_LOAD = ["toy_commands_list", "toy_commands_schema"]
HEAVY_MODULES = ("numpy", "scipy", "pandas", "matplotlib")
OPERATIONS = "tests.toy.operations"
MODES = ["legacy", "auto"]

MINI = Tool(
    name="mini",
    title="Mini",
    version="0.1.0",
    package="tests.integration",
    ref="tests.integration.test_mcp:MINI",
    summary="A tool with the commands of the framework only.",
    summary_pl="Narzędzie z samymi komendami frameworku.",
    groups=(),
)
"""A second tool: no guide, no own instructions, no commands of its own."""

VERBOSE = Tool(
    name="verbose",
    title="Verbose",
    version="0.1.0",
    package="tests.integration",
    ref="tests.integration.test_mcp:VERBOSE",
    summary="A tool that says too much.",
    summary_pl="Narzędzie, które mówi za dużo.",
    groups=(),
    mcp_instructions="Words. " * 600,
)
"""A tool whose own instructions alone exceed the budget of the instructions."""


# --- helpers --------------------------------------------------------------------------


@contextlib.asynccontextmanager
async def connected(mode="auto", tool=TOOL, **server_kwargs):
    """An initialized SDK client of an in-memory server."""
    async with Client(create_server(tool, **server_kwargs), mode=mode) as client:
        yield client


def listing(mode="auto", **server_kwargs):
    """``(tools, instructions)`` a client sees after connecting."""

    async def scenario():
        async with connected(mode, **server_kwargs) as client:
            return (await client.list_tools()).tools, client.instructions

    return anyio.run(scenario)


def call(tool, arguments=None, *, mode="auto", **server_kwargs):
    """Result of one tool call on a fresh in-memory server."""

    async def scenario():
        async with connected(mode, **server_kwargs) as client:
            return await client.call_tool(tool, arguments)

    return anyio.run(scenario)


@functools.cache
def default_listing():
    return listing()


def tools_by_name(**server_kwargs):
    tools, _ = listing(**server_kwargs)
    return {tool.name: tool for tool in tools}


def inline_refs(schema):
    """The result schema with its ``$ref`` to the other schemas of Nogat copied in."""
    schema = json.loads(json.dumps(schema))
    definitions = schema["$defs"]

    def walk(node):
        if isinstance(node, dict):
            reference = node.get("$ref", "")
            if reference and not reference.startswith("#"):
                file_name, _, pointer = reference.partition("#")
                name = pointer.rsplit("/", 1)[1]
                assert name not in definitions
                other = schemas.load(file_name.removesuffix(".schema.json"))
                definitions[name] = other["$defs"][name]
                walk(definitions[name])
                node["$ref"] = f"#/$defs/{name}"
            for value in list(node.values()):
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    return schema


def envelope_of(result):
    """The structured content of a call, after checking the text block repeats it."""
    assert result.structured_content is not None
    assert len(result.content) == 1
    assert json.loads(result.content[0].text) == result.structured_content
    return result.structured_content


def assert_valid_envelope(result):
    """The envelope of a call, valid by the tools' outputSchema and by Nogat's."""
    document = envelope_of(result)
    Draft202012Validator(default_listing()[0][0].output_schema).validate(document)
    schemas.validator("result-1").validate(document)
    assert document["schema"] == "toy-result/1"
    return document


def error_of(result):
    assert result.is_error is True
    document = envelope_of(result)
    assert document["schema"] == "toy-error/1"
    schemas.validator("error-1").validate(document)
    return document


def record_arguments(directory):
    """Call of ``files read`` on a copy of the toy's record inside ``directory``."""
    shutil.copy(RECORD, directory)
    return {"input_file": str(Path(directory) / "record.json")}


def environment():
    """The environment of a server process: the tests' own, with the repository root
    importable (the toy tool is ``tests.toy``)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        item for item in (str(ROOT), env.get("PYTHONPATH")) if item
    )
    return env


# --- tools: names, descriptions, annotations ------------------------------------------


class TestToolList:
    """``tools/list``: names (AGI-5.2), descriptions (AGI-5.3), annotations (5.4)."""

    @pytest.mark.parametrize("mode", MODES)
    def test_every_agent_tool_of_the_catalog_is_one_tool_in_catalog_order(self, mode):
        tools, _ = listing(mode)

        assert [tool.name for tool in tools] == [c.operation_id for c in TOOLS]
        assert [tool.name for tool in listing(mode)[0]] == [t.name for t in tools]

    def test_a_command_that_a_person_starts_is_no_tool(self, tmp_path):
        tools = tools_by_name(allowed_dirs=[tmp_path], allow_writes=True)

        assert "toy_view_serve" not in tools
        assert TOOL.get_command("view serve").agent_tool is False

    def test_names_are_short_lowercase_identifiers_with_the_tool_prefix(self):
        for tool in default_listing()[0]:
            assert re.fullmatch(r"toy_[a-z0-9_]+", tool.name), tool.name
            assert len(tool.name) <= 48, tool.name

    def test_descriptions_are_the_catalog_text_within_the_budget(self):
        by_name = {c.operation_id: c for c in COMMANDS}
        for tool in default_listing()[0]:
            command = by_name[tool.name]
            assert tool.description.startswith(command.summary), tool.name
            assert command.description in tool.description, tool.name
            for rule in command.rules:
                assert rule in tool.description, tool.name
            assert len(tool.description) <= 600, tool.name
            assert tool.title == command.summary

    def test_every_tool_has_the_five_annotations(self):
        for tool in default_listing()[0]:
            annotations = tool.annotations
            assert annotations is not None, tool.name
            assert annotations.title
            for hint in (
                annotations.read_only_hint,
                annotations.destructive_hint,
                annotations.idempotent_hint,
                annotations.open_world_hint,
            ):
                assert isinstance(hint, bool), tool.name
            # Only ``net fetch`` reaches beyond this computer
            open_world = tool.name == "toy_net_fetch"
            assert annotations.open_world_hint is open_world, tool.name
            assert annotations.idempotent_hint is True

    def test_a_read_only_server_reports_every_tool_read_only(self):
        for tool in default_listing()[0]:
            assert tool.annotations.read_only_hint is True, tool.name
            assert tool.annotations.destructive_hint is False, tool.name

    def test_a_server_with_writes_reports_the_writing_tools_as_destructive(
        self, tmp_path
    ):
        tools = tools_by_name(allowed_dirs=[tmp_path], allow_writes=True)

        writing = {c.operation_id for c in WRITING}
        assert writing == {
            "toy_commands_batch",
            "toy_commands_guide",
            "toy_files_write",
        }
        for name, tool in tools.items():
            expected_write = name in writing
            assert tool.annotations.read_only_hint is not expected_write, name
            assert tool.annotations.destructive_hint is expected_write, name

    @pytest.mark.parametrize("mode", MODES)
    def test_only_the_two_discovery_tools_are_always_loaded(self, mode):
        tools, _ = listing(mode)

        always = [t.name for t in tools if (t.meta or {}).get("anthropic/alwaysLoad")]
        assert always == ALWAYS_LOAD
        assert all(
            "anthropic/alwaysLoad" not in (t.meta or {})
            for t in tools
            if t.name not in ALWAYS_LOAD
        )

    def test_the_server_is_named_after_its_tool(self):
        async def scenario(tool):
            async with connected(tool=tool) as client:
                tools = (await client.list_tools()).tools
                return client.server_info, [t.name for t in tools]

        for tool in (TOOL, MINI):
            info, names = anyio.run(scenario, tool)

            assert (info.name, info.title, info.version) == (
                tool.name,
                tool.title,
                tool.version,
            )
            listed = tool.listed_commands()
            assert names == [c.operation_id for c in listed if c.agent_tool]
            assert all(name.startswith(f"{tool.name}_") for name in names)


class TestSchemas:
    """``inputSchema`` (AGI-5.5) and ``outputSchema`` of the tools."""

    def test_input_schemas_are_closed_documented_2020_12_objects(self):
        for tool in default_listing()[0]:
            schema = tool.input_schema
            Draft202012Validator.check_schema(schema)
            assert schema["type"] == "object", tool.name
            assert schema["additionalProperties"] is False, tool.name
            for name, definition in schema["properties"].items():
                assert definition.get("description"), f"{tool.name}.{name}"
            for keyword in ("oneOf", "anyOf", "allOf"):
                assert keyword not in schema, tool.name

    def test_the_examples_of_a_schema_are_valid_arguments(self):
        for tool in default_listing()[0]:
            validator = Draft202012Validator(tool.input_schema)
            for example in tool.input_schema["examples"]:
                validator.validate(example)

    def test_the_options_of_a_one_of_group_name_the_alternatives(self):
        catalog = input_schema(TOOL.get_command("calc scale"))["properties"]
        properties = tools_by_name()["toy_calc_scale"].input_schema["properties"]

        for name, other in (("factor", "percent"), ("percent", "factor")):
            description = properties[name]["description"]
            assert description.startswith(catalog[name]["description"]), name
            assert f"`{other}`" in description, name
        for name in ("value", "record"):
            assert properties[name] == catalog[name], name

    def test_a_number_or_list_option_is_one_number_or_distinct_numbers(self):
        schema = tools_by_name()["toy_calc_scale"].input_schema
        validator = Draft202012Validator(schema)

        for good in (2, 2.5, [1, 2]):
            assert validator.is_valid({"value": good, "factor": 2}), good
        for bad in ([], [1, 1], "2", [1, "2"]):
            assert not validator.is_valid({"value": bad, "factor": 2}), bad

    def test_the_output_schema_is_nogats_result_schema_made_self_contained(self):
        expected = inline_refs(schemas.load("result-1"))
        expected.pop("$id")
        expected["title"] = "toy-result/1"

        for tool in default_listing()[0]:
            assert tool.output_schema == expected, tool.name
        assert tools_by_name(tool=MINI)["mini_commands_list"].output_schema == {
            **expected,
            "title": "mini-result/1",
        }

    @pytest.mark.parametrize(
        ("tool", "arguments"),
        [
            ("toy_calc_add", {"a": 1.5, "b": 2}),
            ("toy_calc_divide", {"numerator": 3, "denominator": 1.5}),
            ("toy_calc_divide", {"numerator": 1, "denominator": 0.2}),
            ("toy_calc_mean", {"values": [4, -1], "mode": "geometric"}),
            ("toy_calc_scale", {"value": [1, 2], "percent": 50}),
            ("toy_calc_scale", {"value": 2, "factor": 30, "record": {"label": "x"}}),
            ("toy_slow_count", {"steps": 2}),
            ("toy_net_fetch", {"key": "abc"}),
            ("toy_config_show", {}),
            ("toy_commands_list", {}),
            ("toy_commands_schema", {"command": "calc add"}),
            ("toy_commands_guide", {"format": "llms"}),
        ],
    )
    def test_the_structured_content_of_a_call_validates_against_the_output_schema(
        self, tool, arguments
    ):
        result = call(tool, arguments)

        assert result.is_error is False
        document = assert_valid_envelope(result)
        assert document["command"] == TOOL.get_command(tool).name

    def test_a_plan_validates_against_the_output_schema_too(self, tmp_path):
        result = call(
            "toy_files_write",
            {"text": "hello", "output": str(tmp_path / "hello.txt")},
            allowed_dirs=[tmp_path],
        )

        document = assert_valid_envelope(result)
        assert document["result"]["schema"] == "toy-plan/1"


class TestInstructions:
    """The server ``instructions`` (AGI-5.10, DOC-1.7)."""

    def test_they_fit_the_budget_and_are_english(self, tmp_path):
        for kwargs in (
            {},
            {"allowed_dirs": [tmp_path], "allow_writes": True, "families": ["core"]},
            {"tool": MINI},
        ):
            _, instructions = listing(**kwargs)

            assert instructions
            assert len(instructions) <= MAX_CHARS
            assert not re.search("[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", instructions)

    def test_they_name_the_discovery_tools_and_hold_the_texts_of_the_tool(self):
        _, instructions = default_listing()

        for name in ALWAYS_LOAD:
            assert f"`{name}`" in instructions
        assert TOOL.summary in instructions
        assert TOOL.mcp_instructions in instructions
        rules = principles(TOOL)
        assert rules
        for rule in rules:
            assert rule in instructions

    def test_they_are_built_from_the_tool_they_serve(self):
        _, instructions = listing(tool=MINI)

        assert "`mini_commands_list`" in instructions
        assert "`mini_commands_schema`" in instructions
        assert MINI.summary in instructions
        assert "toy" not in instructions.lower()

    def test_they_follow_the_state_of_the_server(self, tmp_path):
        def instructions(**kwargs):
            return listing(**kwargs)[1]

        plain = instructions()
        with_dir = instructions(allowed_dirs=[tmp_path])
        writing = instructions(allowed_dirs=[tmp_path], allow_writes=True)
        families = instructions(
            allowed_dirs=[tmp_path], allow_writes=True, families=["calc", "core"]
        )

        assert str(tmp_path.resolve()) not in plain
        assert str(tmp_path.resolve()) in with_dir
        assert len({plain, with_dir, writing, families}) == 4
        assert "calc" not in writing
        assert "calc" in families

    def test_many_directories_keep_them_within_the_budget(self, tmp_path):
        directories = []
        for number in range(40):
            directory = tmp_path / f"{number:02d}-{'d' * 100}"
            directory.mkdir()
            directories.append(directory)
        arguments = record_arguments(directories[-1])

        async def scenario():
            async with connected(allowed_dirs=directories) as client:
                answer = await client.call_tool("toy_files_read", arguments)
                return client.instructions, answer

        instructions, answer = anyio.run(scenario)

        assert len(instructions) <= MAX_CHARS
        assert answer.is_error is False

    def test_a_tool_whose_texts_exceed_the_budget_gets_no_server(self):
        with pytest.raises(ValueError):
            create_server(VERBOSE)


# --- calls ----------------------------------------------------------------------------


class TestCalls:
    """Results and errors (AGI-5.5, AGI-5.7)."""

    @pytest.mark.parametrize("mode", MODES)
    def test_a_read_only_call_returns_the_envelope_as_structured_content_and_text(
        self, mode
    ):
        arguments = {"a": 1.5, "b": 2}

        result = call("toy_calc_add", arguments, mode=mode)

        assert result.is_error is False
        document = assert_valid_envelope(result)
        assert document == TOOL.run_command("calc add", arguments).to_dict()
        assert document["result"]["sum"] == 3.5
        assert document["computation_version"] == 1

    def test_the_envelope_carries_the_computation_version_and_the_notices(self):
        arguments = {"numerator": 1, "denominator": 0.2}

        document = assert_valid_envelope(call("toy_calc_divide", arguments))

        assert document == TOOL.run_command("calc divide", arguments).to_dict()
        assert document["computation_version"] == 2
        assert "outside_applicability" in [n["code"] for n in document["notices"]]

    def test_a_former_tool_name_answers_with_the_notice_deprecated(self):
        new = envelope_of(call("toy_calc_add", {"a": 1, "b": 2}))

        old = envelope_of(call("toy_calc_plus", {"a": 1, "addend": 2}))

        assert old["result"] == new["result"]
        assert [(n["code"], n["details"]["name"]) for n in old["notices"]] == [
            ("deprecated", "toy_calc_plus"),
            ("deprecated", "addend"),
        ]
        assert [n["details"]["replacement"] for n in old["notices"]] == [
            "toy_calc_add",
            "b",
        ]
        listed = tools_by_name()
        assert "toy_calc_add" in listed
        assert "toy_calc_plus" not in listed
        assert "addend" not in listed["toy_calc_add"].input_schema["properties"]

    def test_a_former_tool_name_outside_the_selected_families_is_unknown(self):
        async def scenario():
            async with connected(families=["files"]) as client:
                with pytest.raises(MCPError) as caught:
                    await client.call_tool("toy_calc_plus", {"a": 1, "b": 2})
                return caught.value

        assert anyio.run(scenario).error.code == types.INVALID_PARAMS

    @pytest.mark.parametrize(
        ("name", "arguments"),
        [
            ("toy_calc_sum", {"a": 1, "b": 2}),
            ("toy_legacy_mean", {"values": [1, 2, 3, 6]}),
        ],
    )
    def test_a_replaced_command_answers_unlisted_with_the_notice_deprecated(
        self, name, arguments
    ):
        command = TOOL.get_command(name)

        document = assert_valid_envelope(call(name, arguments))

        assert document == TOOL.run_command(command.name, arguments).to_dict()
        assert document["notices"][0]["code"] == "deprecated"
        assert document["notices"][0]["details"] == {
            "name": command.name,
            "replacement": command.replaced_by,
            "removed_in": TOOL.removed_in,
        }
        assert name not in tools_by_name()

    def test_a_replaced_command_answers_in_its_group_family_only(self):
        async def scenario():
            async with connected(families=["calc"]) as client:
                summed = await client.call_tool("toy_calc_sum", {"a": 1, "b": 2})
                with pytest.raises(MCPError) as caught:
                    await client.call_tool("toy_legacy_mean", {"values": [1]})
                return summed, caught.value

        summed, refused = anyio.run(scenario)

        assert envelope_of(summed)["result"]["sum"] == 3.0
        assert refused.error.code == types.INVALID_PARAMS
        assert refused.error.message.startswith("Unknown tool 'toy_legacy_mean'")

    def test_the_default_pages_of_the_discovery_tools_fit_the_result_budget(self):
        """DOC-1.7: a default page is at most 20,000 characters, a whole response at
        most 50,000. The pages carry no ``typical_ranges``; the document of one
        command, which does, is one whole response."""
        for tool in ALWAYS_LOAD:
            result = call(tool, {})

            assert result.is_error is False
            assert len(result.content[0].text) <= 20_000, tool
        page = envelope_of(call("toy_commands_schema", {}))["result"]
        assert [c["name"] for c in page["commands"] if "typical_ranges" in c] == []

        async def documents():
            async with connected() as client:
                return {
                    command.name: await client.call_tool(
                        "toy_commands_schema", {"command": command.name}
                    )
                    for command in TOOLS
                }

        answers = anyio.run(documents)
        for name, result in answers.items():
            assert result.is_error is False, name
            assert len(result.content[0].text) <= 50_000, name
        divide = envelope_of(answers["calc divide"])["result"]["commands"][0]
        assert divide["typical_ranges"]

    def test_the_discovery_tools_page_the_catalog(self):
        first = envelope_of(call("toy_commands_list", {"limit": 5}))
        second = envelope_of(
            call(
                "toy_commands_list",
                {"limit": 5, "cursor": first["page"]["next_cursor"]},
            )
        )

        assert first["page"]["truncated"] is True
        assert first["page"]["total"] == len(COMMANDS)
        assert first["result"]["commands"][0] != second["result"]["commands"][0]

    def test_an_invalid_option_is_an_error_result_with_code_hint_and_details(self):
        result = call("toy_calc_mean", {"values": [1, 2], "mode": "median"})

        error = error_of(result)
        assert error["code"] == "validation_error"
        assert error["exit_code"] == ERROR_CODES["validation_error"].exit_code
        assert error["command"] == "calc mean"
        assert error["hint"]
        assert error["details"]["option"] == "mode"
        assert error["details"]["reason"] == "not_allowed"
        assert error["details"]["allowed"] == ["arithmetic", "geometric"]

    def test_an_unknown_option_is_a_validation_error_not_a_protocol_error(self):
        error = error_of(call("toy_calc_add", {"a": 1, "b": 2, "bogus": 1}))

        assert error["code"] == "validation_error"
        assert error["details"]["reason"] == "unknown_option"

    def test_a_one_of_group_is_still_enforced(self):
        error = error_of(
            call("toy_calc_scale", {"value": 2, "factor": 2, "percent": 5})
        )

        assert error["code"] == "validation_error"
        assert error["details"]["reason"] == "one_of"

    def test_a_calculation_error_is_an_error_result(self):
        error = error_of(call("toy_calc_divide", {"numerator": 1, "denominator": 0}))

        assert error["code"] == "calculation_error"
        assert error["exit_code"] == ERROR_CODES["calculation_error"].exit_code
        assert error["command"] == "calc divide"

    def test_the_error_title_is_english(self):
        error = error_of(call("toy_calc_mean", {"values": [1], "mode": "median"}))

        assert error["title"] == ERROR_CODES["validation_error"].title_en

    def test_a_bug_of_an_operation_is_an_internal_error_result(self, caplog):
        def broken(tool, command, options=None, *, allowed_dirs=None):
            raise ZeroDivisionError("a bug")

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("szkarpawa.mcp._calls.run_command", broken)
            result = call("toy_calc_add", {"a": 1, "b": 2})

        error = error_of(result)
        assert error["code"] == "internal_error"
        assert error["details"]["exception"] == "ZeroDivisionError"
        assert "Traceback" not in result.content[0].text
        assert any(record.exc_info for record in caplog.records)

    def test_an_unknown_tool_is_a_protocol_error_with_a_suggestion(self):
        async def scenario():
            async with connected() as client:
                with pytest.raises(MCPError) as caught:
                    await client.call_tool("toy_calc_ad", {})
                return caught.value

        error = anyio.run(scenario)

        assert error.error.code == types.INVALID_PARAMS
        assert "toy_calc_add" in error.error.message

    def test_a_tool_outside_the_selected_families_is_a_protocol_error(self):
        async def scenario():
            async with connected(families=["files"]) as client:
                with pytest.raises(MCPError) as caught:
                    await client.call_tool("toy_calc_add", {"a": 1, "b": 2})
                return caught.value

        assert anyio.run(scenario).error.code == types.INVALID_PARAMS

    def test_two_calls_of_one_connection_run_at_the_same_time(self):
        """A call runs in a worker thread: a second one is served meanwhile."""
        inside = threading.Barrier(2)
        from szkarpawa.catalog.dispatch import run_command as original

        def meeting(tool, command, options=None, *, allowed_dirs=None):
            inside.wait(timeout=20)  # returns only when both calls are inside
            return original(tool, command, options, allowed_dirs=allowed_dirs)

        async def scenario():
            answers = []

            async def one(client, b):
                answers.append(await client.call_tool("toy_calc_add", {"a": 1, "b": b}))

            async with connected() as client, anyio.create_task_group() as group:
                group.start_soon(one, client, 2)
                group.start_soon(one, client, 3)
            return answers

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("szkarpawa.mcp._calls.run_command", meeting)
            answers = anyio.run(scenario)

        assert [a.is_error for a in answers] == [False, False]


class TestBatch:
    """``commands batch`` over MCP: its calls obey the server's policy (AGI-5.8)."""

    def test_the_calls_of_a_batch_obey_the_allowed_directories(self, tmp_path):
        allowed = tmp_path / "allowed"
        allowed.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        calls = [
            {"command": "calc add", "options": {"a": 1, "b": 2}},
            {"command": "files read", "options": record_arguments(allowed)},
            {"command": "files read", "options": record_arguments(outside)},
        ]

        result = call(
            "toy_commands_batch",
            {"calls": calls},
            allowed_dirs=[allowed],
            allow_writes=True,
        )

        document = assert_valid_envelope(result)
        assert result.is_error is False
        assert document["status"] == "partial"
        assert [(i["id"], i["status"]) for i in document["items"]] == [
            (1, "ok"),
            (2, "ok"),
            (3, "failed"),
        ]
        assert document["items"][2]["code"] == "forbidden"
        results = document["result"]["results"]
        assert results[0] == TOOL.run_command("calc add", {"a": 1, "b": 2}).to_dict()
        assert results[2]["code"] == "forbidden"

    def test_a_read_only_server_only_plans_a_batch(self):
        calls = [{"command": "calc add", "options": {"a": 1, "b": 2}}]

        document = assert_valid_envelope(call("toy_commands_batch", {"calls": calls}))

        assert document["check"] is True
        assert document["result"]["schema"] == "toy-plan/1"
        assert "items" not in document

    def test_the_output_of_a_batch_must_lie_in_an_allowed_directory(self, tmp_path):
        allowed = tmp_path / "allowed"
        allowed.mkdir()
        calls = [{"command": "calc add", "options": {"a": 1, "b": 2}}]

        error = error_of(
            call(
                "toy_commands_batch",
                {"calls": calls, "output": str(tmp_path / "results.jsonl")},
                allowed_dirs=[allowed],
                allow_writes=True,
            )
        )

        assert error["code"] == "forbidden"
        assert not (tmp_path / "results.jsonl").exists()


# --- paths and writes -----------------------------------------------------------------


class TestPathPolicy:
    """``--allow-dir`` (AGI-5.8): every path option is checked."""

    def test_without_allowed_directories_every_path_option_is_forbidden(self, tmp_path):
        arguments = record_arguments(tmp_path)

        error = error_of(call("toy_files_read", arguments))

        assert error["code"] == "forbidden"
        assert error["exit_code"] == ERROR_CODES["forbidden"].exit_code
        assert error["details"]["option"] == "input_file"
        assert error["details"]["allowed_dirs"] == []
        assert error["hint"]

    def test_commands_that_take_values_work_without_allowed_directories(self):
        result = call("toy_calc_mean", {"values": [1.0, 2.0, 4.0, 3.0, 6]})

        assert result.is_error is False

    def test_a_file_inside_an_allowed_directory_is_read(self, tmp_path):
        arguments = record_arguments(tmp_path)

        result = call("toy_files_read", arguments, allowed_dirs=[tmp_path])

        document = assert_valid_envelope(result)
        assert result.is_error is False
        assert document["inputs"]["input_file"] == str(
            (tmp_path / "record.json").resolve()
        )
        assert document["result"]["keys"] == sorted(json.loads(RECORD.read_text()))

    def test_a_file_outside_the_allowed_directories_is_forbidden(self, tmp_path):
        allowed = tmp_path / "allowed"
        allowed.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        arguments = record_arguments(outside)

        error = error_of(call("toy_files_read", arguments, allowed_dirs=[allowed]))

        assert error["code"] == "forbidden"
        assert error["details"]["allowed_dirs"] == [str(allowed.resolve())]
        assert error["details"]["path"] == str((outside / "record.json").resolve())

    def test_a_relative_path_cannot_escape_through_dot_dot(self, tmp_path):
        allowed = tmp_path / "allowed"
        allowed.mkdir()
        record_arguments(tmp_path)

        error = error_of(
            call(
                "toy_files_read",
                {"input_file": str(allowed / ".." / "record.json")},
                allowed_dirs=[allowed],
            )
        )

        assert error["code"] == "forbidden"

    def test_a_missing_allowed_directory_is_refused_when_the_server_is_created(
        self, tmp_path
    ):
        file = tmp_path / "file.txt"
        file.write_text("x", encoding="utf-8")

        with pytest.raises(NotFoundError):
            create_server(TOOL, allowed_dirs=[tmp_path / "missing"])
        with pytest.raises(InvalidParameterError):
            create_server(TOOL, allowed_dirs=[""])
        with pytest.raises(InvalidParameterError) as caught:
            create_server(TOOL, allowed_dirs=[file])
        assert caught.value.details["reason"] == "not_a_directory"


class TestWriteModes:
    """``--allow-writes`` (AGI-5.8, DEV-19.3): plans without it, writes with it."""

    write = staticmethod(
        lambda directory, **extra: {
            "text": "hello",
            "output": str(Path(directory) / "hello.txt"),
            **extra,
        }
    )

    def test_without_allow_writes_a_writing_tool_only_plans(self, tmp_path):
        arguments = self.write(tmp_path, force=True, check=False)

        result = call("toy_files_write", arguments, allowed_dirs=[tmp_path])

        document = envelope_of(result)
        assert result.is_error is False
        assert document["check"] is True
        assert document["result"]["schema"] == "toy-plan/1"
        assert [t["action"] for t in document["result"]["targets"]] == ["write"]
        assert not (tmp_path / "hello.txt").exists()

    def test_without_allow_writes_force_is_ignored(self, tmp_path):
        target = tmp_path / "hello.txt"
        target.write_text("mine", encoding="utf-8")

        result = call(
            "toy_files_write",
            self.write(tmp_path, force=True),
            allowed_dirs=[tmp_path],
        )

        targets = envelope_of(result)["result"]["targets"]
        assert targets[0]["action"] == "conflict"
        assert targets[0]["reason"] == "output_exists"
        assert target.read_text(encoding="utf-8") == "mine"

    def test_a_plan_still_obeys_the_allowed_directories(self, tmp_path):
        allowed = tmp_path / "allowed"
        allowed.mkdir()

        error = error_of(
            call("toy_files_write", self.write(tmp_path), allowed_dirs=[allowed])
        )

        assert error["code"] == "forbidden"

    def test_the_schema_of_a_plan_only_tool_says_so(self, tmp_path):
        catalog = input_schema(TOOL.get_command("files write"))["properties"]
        read_only = tools_by_name()["toy_files_write"].input_schema["properties"]
        writing = tools_by_name(allowed_dirs=[tmp_path], allow_writes=True)[
            "toy_files_write"
        ].input_schema["properties"]

        assert read_only["check"]["default"] is True
        assert writing["check"]["default"] is False
        for name in ("check", "force", "output"):
            description = read_only[name]["description"]
            assert description.startswith(catalog[name]["description"]), name
            assert description != catalog[name]["description"], name
            assert description != writing[name]["description"], name
        assert writing["check"] == catalog["check"]
        assert writing["force"] == catalog["force"]

    def test_with_allow_writes_the_file_is_written_and_reported(self, tmp_path):
        result = call(
            "toy_files_write",
            self.write(tmp_path),
            allowed_dirs=[tmp_path],
            allow_writes=True,
        )

        document = assert_valid_envelope(result)
        target = tmp_path / "hello.txt"
        assert result.is_error is False
        assert document["check"] is False
        record = document["result"]["files"][0]
        assert record["path"] == str(target.resolve())
        assert record["status"] == "written"
        assert record["size_bytes"] == target.stat().st_size

    def test_with_allow_writes_an_existing_file_is_a_conflict_without_force(
        self, tmp_path
    ):
        target = tmp_path / "hello.txt"
        target.write_text("mine", encoding="utf-8")

        error = error_of(
            call(
                "toy_files_write",
                self.write(tmp_path),
                allowed_dirs=[tmp_path],
                allow_writes=True,
            )
        )

        assert error["code"] == "conflict"
        assert error["details"]["reason"] == "output_exists"
        assert error["details"]["paths"] == [str(target.resolve())]
        assert target.read_text(encoding="utf-8") == "mine"

    def test_with_allow_writes_force_replaces_the_file(self, tmp_path):
        target = tmp_path / "hello.txt"
        target.write_text("mine", encoding="utf-8")

        result = call(
            "toy_files_write",
            self.write(tmp_path, force=True),
            allowed_dirs=[tmp_path],
            allow_writes=True,
        )

        assert result.is_error is False
        assert envelope_of(result)["result"]["files"][0]["status"] == "replaced"
        assert target.read_text(encoding="utf-8") == "hello"

    def test_with_allow_writes_check_still_plans(self, tmp_path):
        result = call(
            "toy_files_write",
            self.write(tmp_path, check=True),
            allowed_dirs=[tmp_path],
            allow_writes=True,
        )

        assert envelope_of(result)["check"] is True
        assert not (tmp_path / "hello.txt").exists()

    def test_with_allow_writes_the_output_must_lie_in_an_allowed_directory(
        self, tmp_path
    ):
        allowed = tmp_path / "allowed"
        allowed.mkdir()

        error = error_of(
            call(
                "toy_files_write",
                self.write(tmp_path),
                allowed_dirs=[allowed],
                allow_writes=True,
            )
        )

        assert error["code"] == "forbidden"
        assert not (tmp_path / "hello.txt").exists()

    def test_a_server_without_directories_writes_nothing_even_with_allow_writes(
        self, tmp_path
    ):
        error = error_of(
            call("toy_files_write", self.write(tmp_path), allow_writes=True)
        )

        assert error["code"] == "forbidden"
        assert not (tmp_path / "hello.txt").exists()


# --- families -------------------------------------------------------------------------


class TestFamilies:
    """``--tools`` (AGI-5.8) and the ``core`` family (AGI-5.12)."""

    def test_a_group_family_exposes_the_commands_of_the_group(self):
        tools = tools_by_name(families=["calc"])

        assert list(tools) == [
            c.operation_id for c in COMMANDS if c.name.startswith("calc ")
        ]

    def test_the_core_family_has_at_most_ten_tools_including_discovery(self):
        tools = tools_by_name(families=["core"])

        assert list(tools) == [c.operation_id for c in COMMANDS if c.core]
        assert 0 < len(tools) <= 10
        assert set(ALWAYS_LOAD) <= set(tools)

    def test_several_families_are_joined_in_catalog_order(self):
        tools = tools_by_name(families=["files", "calc", "core"])

        assert list(tools) == [
            c.operation_id
            for c in COMMANDS
            if c.core or c.name.split()[0] in ("calc", "files")
        ]

    def test_an_unknown_family_lists_the_allowed_ones(self):
        with pytest.raises(InvalidParameterError) as caught:
            create_server(TOOL, families=["calcs"])

        error = caught.value
        assert error.details["reason"] == "not_allowed"
        assert error.details["value"] == ["calcs"]
        assert error.details["allowed"] == [
            "calc",
            "files",
            "slow",
            "net",
            "config",
            "commands",
            "core",
        ]

    def test_the_group_of_replaced_commands_only_is_no_family(self):
        """``legacy`` has no listed command, so ``--tools legacy`` is refused."""
        with pytest.raises(InvalidParameterError) as caught:
            create_server(TOOL, families=["legacy"])

        assert caught.value.details["reason"] == "not_allowed"
        assert "legacy" not in caught.value.details["allowed"]

    def test_a_command_that_is_no_tool_is_no_family(self):
        with pytest.raises(InvalidParameterError) as caught:
            create_server(TOOL, families=["view"])

        assert caught.value.details["reason"] == "not_allowed"

    def test_an_empty_list_of_families_is_refused(self):
        with pytest.raises(InvalidParameterError) as caught:
            create_server(TOOL, families=[])

        assert caught.value.details["reason"] == "empty"


# --- console script and ``<tool> mcp`` ------------------------------------------------


def launcher_arguments(launcher, *server_arguments, prelude=""):
    """Arguments of ``sys.executable`` that serve the toy: through
    :func:`szkarpawa.mcp.server.main`, the body of a ``toy-mcp`` console script, or
    through the word ``mcp`` of its command line."""
    entry = (
        "from szkarpawa.mcp.server import main; sys.exit(main(TOOL, sys.argv[1:]))"
        if launcher == "console"
        else "from szkarpawa.cli import main; "
        "sys.exit(main(TOOL, ['mcp', *sys.argv[1:]]))"
    )
    code = f"{prelude}import sys; from tests.toy import TOOL; {entry}"
    return ["-c", code, *server_arguments]


LAUNCHERS = ["console", "cli"]


class TestCommandLine:
    """The options are the same in ``toy-mcp`` and in ``toy mcp``."""

    def test_an_unknown_family_is_a_validation_error_on_stderr(self, capsys):
        status = main(TOOL, ["--tools", "bogus"])

        captured = capsys.readouterr()
        document = json.loads(captured.err)
        assert status == 2
        assert captured.out == ""
        assert document["schema"] == "toy-error/1"
        assert document["code"] == "validation_error"
        assert "core" in document["details"]["allowed"]

    def test_a_missing_directory_is_a_not_found_error_on_stderr(self, capsys, tmp_path):
        status = main(TOOL, ["--allow-dir", str(tmp_path / "missing")])

        assert status == 3
        assert json.loads(capsys.readouterr().err)["code"] == "not_found"

    def test_the_server_has_no_language_option(self, capsys):
        status = main(TOOL, ["--lang", "en"])

        captured = capsys.readouterr()
        document = json.loads(captured.err)
        assert (status, captured.out) == (2, "")
        assert document["code"] == "validation_error"
        assert document["details"]["reason"] == "usage"

    def test_help_lists_the_three_server_options(self, capsys):
        status = main(TOOL, ["--help"])

        assert status == 0
        output = capsys.readouterr().out
        for option in ("--allow-dir", "--allow-writes", "--tools"):
            assert option in output

    def test_the_word_mcp_raises_its_errors_for_the_command_line(self, capsys):
        with pytest.raises(InvalidParameterError) as usage:
            run_arguments(TOOL, ["--bogus"])
        with pytest.raises(InvalidParameterError) as family:
            run_arguments(TOOL, ["--tools", "bogus"])

        assert usage.value.details["reason"] == "usage"
        assert family.value.details["reason"] == "not_allowed"
        assert capsys.readouterr() == ("", "")

    @pytest.mark.parametrize("launcher", LAUNCHERS)
    def test_a_process_serves_the_selected_tools_over_a_pipe(self, launcher, tmp_path):
        server = StdioServerParameters(
            command=sys.executable,
            args=launcher_arguments(
                launcher, "--allow-dir", str(tmp_path), "--tools", "core"
            ),
            env=environment(),
            cwd=ROOT,
        )

        async def scenario(log):
            async with Client(stdio_client(server, errlog=log)) as client:
                tools = (await client.list_tools()).tools
                answer = await client.call_tool("toy_calc_add", {"a": 1.5, "b": 2})
                return tools, client.instructions, answer

        with (tmp_path / "stderr.log").open("w+", encoding="utf-8") as log:
            tools, instructions, answer = anyio.run(scenario, log)

        assert [t.name for t in tools] == [c.operation_id for c in COMMANDS if c.core]
        assert str(tmp_path.resolve()) in instructions
        assert answer.is_error is False
        assert assert_valid_envelope(answer)["result"]["sum"] == 3.5

    @pytest.mark.parametrize("launcher", LAUNCHERS)
    def test_a_process_obeys_the_directories_and_the_write_mode_of_its_command_line(
        self, launcher, tmp_path
    ):
        allowed = tmp_path / "allowed"
        allowed.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        server = StdioServerParameters(
            command=sys.executable,
            args=launcher_arguments(
                launcher, "--allow-dir", str(allowed), "--allow-writes"
            ),
            env=environment(),
            cwd=ROOT,
        )

        async def scenario(log):
            async with Client(stdio_client(server, errlog=log)) as client:
                tools = (await client.list_tools()).tools
                written = await client.call_tool(
                    "toy_files_write",
                    {"text": "hello", "output": str(allowed / "hello.txt")},
                )
                refused = await client.call_tool(
                    "toy_files_write",
                    {"text": "hello", "output": str(outside / "hello.txt")},
                )
                return tools, written, refused

        with (tmp_path / "stderr.log").open("w+", encoding="utf-8") as log:
            tools, written, refused = anyio.run(scenario, log)

        writer = next(t for t in tools if t.name == "toy_files_write")
        assert writer.annotations.read_only_hint is False
        assert written.is_error is False
        assert (allowed / "hello.txt").read_text(encoding="utf-8") == "hello"
        assert error_of(refused)["code"] == "forbidden"
        assert not (outside / "hello.txt").exists()

    @pytest.mark.parametrize("launcher", LAUNCHERS)
    def test_the_process_ends_cleanly_without_a_byte_on_stdout_when_stdin_closes(
        self, launcher, tmp_path
    ):
        finished = subprocess.run(
            [
                sys.executable,
                *launcher_arguments(launcher, "--allow-dir", str(tmp_path)),
            ],
            input=b"",
            capture_output=True,
            cwd=ROOT,
            env=environment(),
            timeout=120,
            check=False,
        )

        assert (finished.returncode, finished.stdout) == (0, b""), finished.stderr

    @pytest.mark.parametrize("launcher", LAUNCHERS)
    def test_a_process_without_the_sdk_reports_the_missing_extra(self, launcher):
        """Hiding ``mcp`` from the import system gives ``missing_dependency``."""
        prelude = "import sys; sys.modules['mcp'] = sys.modules['mcp_types'] = None; "
        finished = subprocess.run(
            [sys.executable, *launcher_arguments(launcher, prelude=prelude)],
            input=b"",
            capture_output=True,
            cwd=ROOT,
            env=environment(),
            timeout=120,
            check=False,
        )

        assert finished.returncode == ERROR_CODES["missing_dependency"].exit_code
        assert finished.stdout == b""
        if launcher == "console":
            document = json.loads(finished.stderr)
            assert document["code"] == "missing_dependency"
            assert document["details"]["extra"] == "mcp"


# --- cold start -----------------------------------------------------------------------

COLD_START_SERVER = """\
import atexit, json, sys
from szkarpawa.mcp.server import main
from tests.toy import TOOL

WATCHED = {watched!r}
atexit.register(
    lambda: print(
        "LOADED " + json.dumps([m for m in WATCHED if m in sys.modules]),
        file=sys.stderr,
    )
)
sys.exit(main(TOOL, sys.argv[1:]))
"""


def cold_start_server(tmp_path):
    """Parameters of a toy server that reports the watched modules it loaded."""
    script = tmp_path / "server.py"
    script.write_text(
        COLD_START_SERVER.format(watched=(*HEAVY_MODULES, OPERATIONS)),
        encoding="utf-8",
    )
    return StdioServerParameters(
        command=sys.executable, args=[str(script)], env=environment(), cwd=ROOT
    )


def loaded_modules(log):
    log.seek(0)
    report = [ln for ln in log.read().splitlines() if ln.startswith("LOADED ")]
    assert report, "the server did not report its modules at exit"
    return json.loads(report[-1].removeprefix("LOADED "))


class TestColdStart:
    """Cold start and ``tools/list`` take under 5 seconds (AGI-5.11)."""

    def test_the_start_and_the_tool_list_are_fast_and_import_no_operation(
        self, tmp_path
    ):
        server = cold_start_server(tmp_path)

        async def scenario(log):
            started = time.perf_counter()
            async with Client(stdio_client(server, errlog=log)) as client:
                tools = (await client.list_tools()).tools
                elapsed = time.perf_counter() - started
            return tools, elapsed

        with (tmp_path / "stderr.log").open("w+", encoding="utf-8") as log:
            tools, elapsed = anyio.run(scenario, log)
            loaded = loaded_modules(log)

        assert len(tools) == len(TOOLS)
        assert elapsed < 5, f"start + tools/list took {elapsed:.1f} s"
        assert loaded == []

    def test_a_call_loads_the_operation_lazily(self, tmp_path):
        """The operations come with the first call that needs them, not before."""
        server = cold_start_server(tmp_path)

        async def scenario(log):
            async with Client(stdio_client(server, errlog=log)) as client:
                return await client.call_tool(
                    "toy_calc_divide", {"numerator": 3, "denominator": 1.5}
                )

        with (tmp_path / "stderr.log").open("w+", encoding="utf-8") as log:
            result = anyio.run(scenario, log)
            loaded = loaded_modules(log)

        assert result.is_error is False
        assert OPERATIONS in loaded


# --- stdout belongs to the protocol ---------------------------------------------------

NOISY_SERVER = """\
import sys
from szkarpawa import Command, Tool
from szkarpawa.mcp.server import main


def noisy():
    print("stray text of an operation")
    return {"ok": True}


COMMANDS = (
    Command(
        name="demo noisy",
        operation_id="noisy_demo_noisy",
        summary="Prints to stdout.",
        summary_pl="Drukuje na stdout.",
        description="Prints a line to stdout and returns.",
        description_pl="Drukuje linię na stdout i wraca.",
        function="__main__.noisy",
        options=(),
        examples=({},),
        example_results=({},),
        result_schema="noisy-demo-noisy/1",
    ),
)
TOOL = Tool(
    name="noisy",
    title="Noisy",
    version="0.1.0",
    package="noisy",
    ref="__main__:TOOL",
    summary="Prints to stdout.",
    summary_pl="Drukuje na stdout.",
    groups=("__main__",),
)
sys.exit(main(TOOL, []))
"""


class TestStdout:
    def test_stray_output_of_an_operation_goes_to_stderr_never_to_the_client(
        self, tmp_path
    ):
        """A ``print`` inside an operation must not add a line to the protocol stream,
        neither during the session nor when the server shuts down."""
        script = tmp_path / "noisy_server.py"
        script.write_text(NOISY_SERVER, encoding="utf-8")
        process = subprocess.Popen(
            [sys.executable, str(script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            # clients start servers without PYTHONUNBUFFERED: stdout is block-buffered
            env={k: v for k, v in environment().items() if k != "PYTHONUNBUFFERED"},
        )
        watchdog = threading.Timer(120, process.kill)
        watchdog.start()

        def send(message):
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()

        try:
            send(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "test", "version": "0"},
                    },
                }
            )
            assert json.loads(process.stdout.readline())["id"] == 1
            send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            send(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "noisy_demo_noisy", "arguments": {}},
                }
            )
            answer = json.loads(process.stdout.readline())
            rest, errors = process.communicate(timeout=120)  # closes stdin: shutdown
        finally:
            watchdog.cancel()
            process.kill()

        assert answer["id"] == 2
        assert answer["result"]["isError"] is False
        assert answer["result"]["structuredContent"]["result"] == {
            "schema": "noisy-demo-noisy/1",
            "ok": True,
        }
        assert rest == ""
        assert "stray text of an operation" in errors
        assert process.returncode == 0
