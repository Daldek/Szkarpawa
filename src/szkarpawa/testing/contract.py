"""The contract suite: what the standard asks of every interface of a tool.

A tool on Szkarpawa runs the suite on itself by subclassing :class:`ToolContract` in
its tests; pytest collects the inherited tests, one per command where a test is about
a command::

    from szkarpawa.testing.contract import ToolContract

    from demo.tool import TOOL

    class TestContract(ToolContract):
        tool = TOOL

It checks the tool as it is installed and served, never its declaration alone:

* the command line (ERR-3, ERR-4, AGI-3.3): each command of the catalog refuses an
  option it does not have, and each command that reads a file refuses a missing one;
  the last line of standard error is a valid ``<tool>-error/1``, with and without
  ``--json``, the exit code is the registry's and standard output is empty. The suite
  calls the function of the console script ``<tool>``;
* the MCP server (AGI-5.13): ``<tool> mcp`` starts as a process, and an SDK client
  compares its tools with the catalog, reads one result and one error, and measures
  the start (AGI-5.11) and the budgets of DOC-1.7;
* the REST server (AGI-6.6): the ``openapi.json`` it answers is a valid OpenAPI 3.1
  document whose operations and options are the catalog's;
* the server's layer (AGI-6.13): with a file of its clients' keys and without one, the
  server passes Tuga's conformance suite (``tuga.testing``): who may call an operation,
  the hosts, the limits, the errors and what the logs hold;
* the library (AGI-7.1): every name of ``__all__``, of the top level and of each
  module of :attr:`Tool.public_modules`, imports; importing the top level loads no such
  module and no heavy library (AGI-7.3); a consumer passes ``mypy --strict`` and a
  wrong use of the library does not;
* the install commands (REL-5.1) of the sources, the documents, the guides and the
  metadata: each names a Git address with a tag or a commit, and the tool's own the
  version that runs;
* the computation versions (CMP-2.9): no document gives a command's as a number.

The suite needs the extras ``mcp`` and ``server`` and, of the tool's development
dependencies, ``pytest``, ``mypy``, ``jsonschema``, ``openapi-spec-validator`` and
``httpx``. It runs offline from the repository's root, which the examples of the
catalog name their files from, and reads the environment as it finds it: a tool's tests
isolate it from the settings of the machine for every test, and so for the suite.
"""

from __future__ import annotations

import contextlib
import functools
import importlib
import importlib.metadata
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Final

from szkarpawa.catalog.document import input_schema
from szkarpawa.catalog.spec import API_BASE, TOOL_NAME_MAX_CHARS, Command
from szkarpawa.schemas import error_registry, validator
from szkarpawa.testing._installs import install_problems
from szkarpawa.testing._versions import stated_versions
from szkarpawa.testing.interface import _isolated

if TYPE_CHECKING:
    import mcp.types
    import pytest

    from szkarpawa.tool import Tool

__all__ = ["ToolContract"]

START_MAX_S: Final = 5.0
"""The longest start of the MCP server with its first ``tools/list`` [s] (AGI-5.11)."""
DESCRIPTION_MAX_CHARS: Final = 600
INSTRUCTIONS_MAX_CHARS: Final = 4_096
RESULT_MAX_CHARS: Final = 20_000
"""The budgets of an MCP tool's description, of the server's instructions and of a
result's default page (DOC-1.7)."""
HEAVY: Final = (
    "mcp",
    "numpy",
    "osgeo",
    "pandas",
    "pyarrow",
    "rasterio",
    "scipy",
    "starlette",
)
"""Libraries that importing a tool's package does not load (AGI-7.3)."""

_UNKNOWN: Final = "no-such-option"
_SESSION_MAX_S: Final = 120.0
_METHODS: Final = frozenset({"get", "put", "post", "delete", "patch", "head"})

_NO_CALLS: Final[dict[str, Any]] = {"calls": []}
"""The options of ``commands batch``, the keyed command every tool has."""

_CATALOG_CONSUMER: Final = """\
from typing import Any

import {package}
from szkarpawa import CommandResult, Document, ParsedCommand

listing: Document = {package}.list_commands()
schema: Document = {package}.command_schema("commands list")
options: dict[str, Any] = {package}.validate_command("commands list", limit=1)
result: CommandResult = {package}.run_command("commands list", limit=1)
plan: CommandResult = {package}.check_command("commands batch", calls=[])
line: str = {package}.format_command("commands list", {{"limit": 1}})
call: ParsedCommand = {package}.parse_command(line)
"""
"""A consumer of the functions of AGI-2.1, which every tool's package has."""
_MISUSE: Final = """\
import {package}

number: int = {package}.run_command("commands list")
"""
"""One type error, which mypy reports only when it reads the package's types."""


# --- the parts of the tool under test -------------------------------------------------


@dataclass(frozen=True)
class _Ended:
    """How a command line ended."""

    status: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class _Session:
    """What an SDK client saw of ``<tool> mcp``."""

    start_s: float
    instructions: str
    tools: tuple[mcp.types.Tool, ...]
    results: Mapping[str, mcp.types.CallToolResult]
    refusal: mcp.types.CallToolResult


def _require(subject: str, problems: Iterable[str]) -> None:
    """Fail with every problem of ``subject``, one a line."""
    found = list(problems)
    if found:
        raise AssertionError("\n  ".join((f"{subject}:", *found)))


def _run(script: str, arguments: list[str]) -> _Ended:
    """Call the function of a console script as the installed script does."""
    module, _, attribute = script.partition(":")
    function = getattr(importlib.import_module(module), attribute)
    stdout, stderr = io.StringIO(), io.StringIO()
    argv = sys.argv
    sys.argv = [attribute, *arguments]
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                ended = function()
            except SystemExit as exit_request:
                ended = exit_request.code
    finally:
        sys.argv = argv
    status = 0 if ended is None else ended if isinstance(ended, int) else 1
    return _Ended(status, stdout.getvalue(), stderr.getvalue())


def _start(tool: Tool, script: str) -> _Session:
    """Start ``<tool> mcp`` and return what the checks need of it."""
    import anyio
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    module, _, attribute = script.partition(":")
    code = f"import sys; from {module} import {attribute} as run; sys.exit(run())"
    server = StdioServerParameters(
        command=sys.executable, args=["-c", code, "mcp"], env=dict(os.environ)
    )
    listing = f"{tool.name}_commands_list"
    schema = f"{tool.name}_commands_schema"

    async def scenario(log: Any) -> _Session:
        started = time.perf_counter()
        with anyio.fail_after(_SESSION_MAX_S):
            async with Client(stdio_client(server, errlog=log)) as client:
                tools = (await client.list_tools()).tools
                return _Session(
                    start_s=time.perf_counter() - started,
                    instructions=client.instructions or "",
                    tools=tuple(tools),
                    results={
                        name: await client.call_tool(name, {})
                        for name in (listing, schema)
                    },
                    refusal=await client.call_tool(listing, {_UNKNOWN: 1}),
                )

    with tempfile.TemporaryFile("w+", encoding="utf-8") as log:
        try:
            return anyio.run(scenario, log)
        except Exception as error:
            log.seek(0)
            raise AssertionError(
                f"`{tool.name} mcp` did not serve a client; its standard error ends "
                f"with: {log.read()[-2_000:]}"
            ) from error


_session = functools.cache(_start)
"""The one start that every check but that of its time reads."""


@functools.cache
def _openapi(tool: Tool) -> dict[str, Any]:
    """Return the ``openapi.json`` that the tool's server answers."""
    from starlette.testclient import TestClient

    from szkarpawa.server import create_app

    with _isolated(tool.name):  # without the key files of the machine
        app = create_app(tool, workers=1)
    try:
        client = TestClient(app, base_url="http://localhost")
        answer = client.get(f"{API_BASE}/openapi.json")
    finally:
        app.state.server.close()
    if answer.status_code != 200:
        raise AssertionError(f"openapi.json answers {answer.status_code}")
    document: dict[str, Any] = answer.json()
    return document


def _key_file(directory: Path, name: str, *lines: str) -> str:
    """Write a key file that only its owner can read; return its path."""
    path = directory / name
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    path.chmod(0o600)
    return str(path)


# --- the checks: each yields the problems it finds ------------------------------------


def _error_problems(
    tool: Tool, command: Command, ended: _Ended, code: str
) -> Iterator[str]:
    """Check how a refused call of ``command`` ended (AGI-3.3, ERR-4)."""
    if ended.stdout:
        yield f"standard output is not empty: {ended.stdout[:200]!r}"
    last = ended.stderr.splitlines()[-1] if ended.stderr else ""
    try:
        document = json.loads(last)
    except ValueError:
        yield f"the last line of standard error is no JSON document: {last[:200]!r}"
        return
    for error in validator("error-1").iter_errors(document):
        yield f"not a valid error-1 at {error.json_path}: {error.message}"
    if not isinstance(document, dict):
        return
    expected = {
        "schema": f"{tool.name}-error/1",
        "code": code,
        "command": command.name,
        "exit_code": ended.status,
    }
    for name, value in expected.items():
        if document.get(name) != value:
            yield f"{name} is {document.get(name)!r}, not {value!r}"
    registry = {e["code"]: e["exit_code"] for e in error_registry()["errors"]}
    if ended.status != registry[code]:
        yield f"exit code {ended.status}; the registry gives {code} {registry[code]}"


def _missing_file_options(
    command: Command, option: str, directory: Path
) -> dict[str, Any] | None:
    """Return a call of ``command`` whose file ``option`` does not exist.

    It is the first example that gives the option, else the option alone where that is
    a call (an alternative of its own in ``one_of``, nothing else required); ``None``
    without either. The outputs are in ``directory``, and a command that uses the
    network only plans (``check``), which is offline.
    """
    given = next((e for e in command.examples if option in e), None)
    if given is None:
        required = any(declared.required for declared in command.options)
        if required or (option,) not in command.one_of:
            return None
        given = {option: "input.json"}
    options = dict(given)
    for declared in command.options:
        if declared.writes and declared.name in options:
            options[declared.name] = str(directory / "output")
    suffix = Path(str(given[option])).suffix
    options[option] = str(directory / f"no-such-file{suffix}")
    if command.network:
        options["check"] = True
    return options


def _missing_file_cases(tool: Tool) -> list[tuple[Command, str]]:
    """Return each command that reads a file with its option; none goes online."""
    return [
        (command, option.name)
        for command in tool.commands()
        if command.check is not None or not command.network
        for option in command.options
        if option.path_role == "input"
        and _missing_file_options(command, option.name, Path()) is not None
    ]


def _schema_problems(
    command: Command, properties: Mapping[str, Any], names: Iterable[str]
) -> Iterator[str]:
    """Check that ``properties`` are the options ``names`` of the catalog.

    Descriptions may say more than the catalog's; everything else is the same.
    """
    expected = input_schema(command)["properties"]
    wanted = list(names)
    if set(properties) != set(wanted):
        yield f"options {sorted(properties)}, in the catalog {sorted(wanted)}"
    for name in wanted:
        served, declared = dict(properties.get(name, {})), dict(expected[name])
        text = served.pop("description", "")
        if not text.startswith(declared.pop("description")):
            yield f"{name}: the description is not the catalog's: {text!r}"
        # a read-only MCP server plans every write: its `check` is always true
        if name == "check":
            served.pop("default", None)
            declared.pop("default", None)
        if name in properties and served != declared:
            yield f"{name}: {served}, in the catalog {declared}"


def _required_problems(command: Command, required: Iterable[str]) -> Iterator[str]:
    """Check the required options; an alternative of ``one_of`` may be one of them."""
    found = set(required)
    declared = {option.name for option in command.options if option.required}
    alternatives = {name for group in command.one_of for name in group}
    if not declared <= found <= declared | alternatives:
        yield f"required {sorted(found)}, in the catalog {sorted(declared)}"


def _mcp_tool_problems(
    tool: Tool, command: Command, served: mcp.types.Tool
) -> Iterator[str]:
    """Check one tool of ``tools/list`` against its command (AGI-5.2 to AGI-5.5)."""
    from jsonschema import Draft202012Validator

    pattern = rf"{tool.name}_[a-z0-9_]+"
    if not re.fullmatch(pattern, served.name) or len(served.name) > TOOL_NAME_MAX_CHARS:
        yield f"the name {served.name!r} is not AGI-5.2's"
    description = served.description or ""
    if description != command.mcp_description:
        yield f"the description is not the catalog's: {description!r}"
    if len(description) > DESCRIPTION_MAX_CHARS:
        yield f"the description has {len(description)} characters"
    hints = served.annotations
    if hints is None:
        yield "no annotations"
    else:
        effects = command.effects
        # `<tool> mcp` without --allow-writes: a command that writes only plans
        expected = {
            "title": command.summary,
            "read_only_hint": True,
            "destructive_hint": False,
            "idempotent_hint": effects.idempotent,
            "open_world_hint": effects.network,
        }
        for name, value in expected.items():
            if getattr(hints, name) != value:
                yield f"{name} is {getattr(hints, name)!r}, not {value!r}"
    schema = served.input_schema
    Draft202012Validator.check_schema(schema)
    if (
        schema.get("type") != "object"
        or schema.get("additionalProperties") is not False
    ):
        yield "inputSchema is no closed object"
    names = [option.name for option in command.options]
    yield from _schema_problems(command, schema.get("properties", {}), names)
    yield from _required_problems(command, schema.get("required", []))
    output = served.output_schema
    if output is None:
        yield "no outputSchema"
    else:
        Draft202012Validator.check_schema(output)
        if output.get("title") != f"{tool.name}-result/1":
            yield f"outputSchema is {output.get('title')!r}"


def _answer_problems(
    result: mcp.types.CallToolResult, schema: str, validators: Iterable[Any]
) -> Iterator[str]:
    """Check the document of an MCP answer: structured, repeated as text, valid."""
    document = result.structured_content
    if document is None or document.get("schema") != schema:
        yield f"the structured content is no {schema}: {str(document)[:200]}"
        return
    texts = [getattr(block, "text", "") for block in result.content]
    if len(texts) != 1 or json.loads(texts[0]) != document:
        yield "the text block does not repeat the structured content"
    if len("".join(texts)) > RESULT_MAX_CHARS:
        yield f"the default page has {len(''.join(texts))} characters"
    for check in validators:
        for error in check.iter_errors(document):
            yield f"{error.json_path}: {error.message}"


def _references(node: object) -> Iterator[str]:
    """Yield every ``$ref`` of a document."""
    if isinstance(node, dict):
        if isinstance(node.get("$ref"), str):
            yield node["$ref"]
        node = list(node.values())
    if isinstance(node, list):
        for value in node:
            yield from _references(value)


def _resolves(document: object, reference: str) -> bool:
    """Tell whether ``reference`` is a JSON pointer to a part of ``document``."""
    root, *parts = reference.split("/")
    node = document
    for part in parts:
        name = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or name not in node:
            return False
        node = node[name]
    return root == "#"


def _operations(document: Mapping[str, Any]) -> dict[str, tuple[str, str, Any]]:
    """Return each operation by its id: its method, its path and itself."""
    return {
        operation.get("operationId", f"{method} {path}"): (method, path, operation)
        for path, item in document["paths"].items()
        for method, operation in item.items()
        if method in _METHODS
    }


def _route_problems(tool: Tool, document: Mapping[str, Any]) -> Iterator[str]:
    """Check that the operations are those of the catalog and the server's own."""
    found = _operations(document)
    for command in tool.listed_commands():
        route = command.rest
        if route is None:
            continue
        operation = found.pop(command.operation_id, None)
        expected = (route.method.lower(), route.path.removeprefix(API_BASE))
        if operation is None:
            yield f"no operation {command.operation_id}"
        elif operation[:2] != expected:
            yield f"{command.operation_id} is {operation[:2]}, not {expected}"
    for name, (_, _, operation) in found.items():
        if "server" not in operation.get("tags", []):
            yield f"{name} is no command of the catalog with a route"


def _operation_problems(
    command: Command, operation: Mapping[str, Any]
) -> Iterator[str]:
    """Check the options of an operation: the catalog's without the local paths."""
    names = [option.name for option in command.options if option.path_role is None]
    query = {
        p["name"]: p for p in operation.get("parameters", []) if p["in"] == "query"
    }
    if command.rest is not None and command.rest.method == "GET":
        properties = {
            name: {**p.get("schema", {}), "description": p.get("description", "")}
            for name, p in query.items()
        }
        required = [name for name, p in query.items() if p.get("required")]
    else:
        body = operation["requestBody"]["content"]["application/json"]["schema"]
        properties, required = body["properties"], body.get("required", [])
        if body.get("additionalProperties") is not False:
            yield "the body is no closed object"
        planned = {"check"} if command.check is not None else set()
        if set(query) != planned:
            yield f"query parameters {sorted(query)}, not {sorted(planned)}"
    yield from _schema_problems(command, properties, names)
    yield from _required_problems(command, required)


def _module_problems(name: str) -> Iterator[str]:
    """Check that every public name of a module imports (AGI-7.1)."""
    module = importlib.import_module(name)
    names = getattr(module, "__all__", None)
    if names is None:
        yield "no __all__"
        return
    if len(set(names)) != len(names):
        yield "__all__ repeats a name"
    for public in names:
        try:
            getattr(module, public)
        except AttributeError:
            yield f"__all__ names {public!r}, which the module does not have"


def _mypy(files: Mapping[str, str], directory: Path) -> dict[str, list[str]]:
    """Return the errors that ``mypy --strict`` finds in each file."""
    from mypy import api

    paths = {name: directory / name for name in files}
    for name, text in files.items():
        paths[name].write_text(text, encoding="utf-8")
    options = ["--strict", "--no-incremental", "--follow-imports=silent"]
    options += ["--cache-dir", str(directory / "mypy-cache"), "--config-file", ""]
    # without the summary, a line of the output that is no error is a note
    options += ["--no-error-summary", "--show-absolute-path", "--no-pretty"]
    stdout, stderr, _ = api.run([*options, *map(str, paths.values())])
    if stderr:
        raise AssertionError(f"mypy failed: {stderr}")
    errors = [line for line in stdout.splitlines() if ": error:" in line]
    return {
        name: [
            line for line in errors if Path(line.split(".py:", 1)[0]).name == path.stem
        ]
        for name, path in paths.items()
    }


# --- the suite ------------------------------------------------------------------------


class ToolContract:
    """The tests a tool runs on itself (see the module).

    Attributes
    ----------
    tool : Tool
        The tool under test.
    consumer : str
        The source of a module that uses the tool's own public names as its consumers
        do, type-checked with ``mypy --strict``. Empty (the default), only the functions
        of AGI-2.1 are checked, as they always are; a tool whose library others import
        (AGI-7.1) gives its snippet.
    script : str or None
        The function of the tool's command line, ``"<module>:<function>"``. ``None``
        (the default) is that of the console script ``<tool>`` its package installs.
    root : Path or None
        The repository whose install commands are read; ``None`` (the default) is the
        root directory that pytest finds.

    Examples
    --------
    A tool that other tools compute with::

        class TestContract(ToolContract):
            tool = TOOL
            consumer = '''
        import demo

        mean: float = demo.mean([1.0, 2.0])
        '''
    """

    tool: ClassVar[Tool]
    consumer: ClassVar[str] = ""
    script: ClassVar[str | None] = None
    root: ClassVar[Path | None] = None

    def pytest_generate_tests(self, metafunc: pytest.Metafunc) -> None:
        """Give each test about a command or a module its cases."""
        tool = self.tool
        listed = tool.listed_commands()
        cases: dict[str, list[Any]] = {
            "command": [*tool.commands()],
            "agent_command": [c for c in listed if c.agent_tool],
            "served_command": [c for c in listed if c.rest is not None],
            "reads": _missing_file_cases(tool),
            "module": [tool.package, *tool.public_modules],
        }

        def named(case: Any) -> str:
            if isinstance(case, Command):
                return case.name
            return case if isinstance(case, str) else f"{case[0].name}-{case[1]}"

        for name, values in cases.items():
            if name in metafunc.fixturenames:
                metafunc.parametrize(name, values, ids=named)

    def _script(self) -> str:
        """Return the function of the tool's console script."""
        if self.script is not None:
            return self.script
        for entry in importlib.metadata.entry_points(group="console_scripts"):
            package = entry.module.partition(".")[0]
            if entry.name == self.tool.name and package == self.tool.package:
                return f"{entry.module}:{entry.attr}"
        raise AssertionError(
            f"{self.tool.package} installs no console script {self.tool.name!r}"
        )

    def _refused(self, command: Command, arguments: list[str], code: str) -> None:
        """Require a call to end with ``code``, without and with ``--json``."""
        for mode in ([], ["--json"]):
            line = [*command.name.split(), *arguments, *mode]
            _require(
                shlex.join([self.tool.name, *line]),
                _error_problems(self.tool, command, _run(self._script(), line), code),
            )

    # --- the command line ---------------------------------------------------------

    def test_cli_refuses_an_unknown_option(self, command: Command) -> None:
        """Every command: ``validation_error``."""
        self._refused(command, [f"--{_UNKNOWN}"], "validation_error")

    def test_cli_reports_a_missing_file(
        self, reads: tuple[Command, str], tmp_path: Path
    ) -> None:
        """Every command that reads a file: ``not_found``, an error it declares."""
        command, option = reads
        options = _missing_file_options(command, option, tmp_path)
        line = self.tool.format_command(command, options)
        self._refused(command, shlex.split(line)[3:], "not_found")
        if "not_found" not in command.errors:
            raise AssertionError(f"{command.name} does not declare not_found")

    # --- the MCP server -----------------------------------------------------------

    def test_mcp_starts_in_time(self) -> None:
        """AGI-5.11: the start and the first ``tools/list``.

        A slow start is measured again, up to twice, and the fastest counts: a machine
        busy with something else slows one start, a heavy import each of them.
        """
        script = self._script()
        fastest = _session(self.tool, script).start_s
        for _ in range(2):
            if fastest < START_MAX_S:
                return
            fastest = min(fastest, _start(self.tool, script).start_s)
        if fastest >= START_MAX_S:
            raise AssertionError(f"start and tools/list took {fastest:.1f} s")

    def test_mcp_lists_the_agent_tools_of_the_catalog(self) -> None:
        """AGI-5.2: one tool per command, in the order of the catalog."""
        served = [t.name for t in _session(self.tool, self._script()).tools]
        expected = [c.operation_id for c in self.tool.listed_commands() if c.agent_tool]
        if served != expected:
            raise AssertionError(f"tools/list is {served}, the catalog {expected}")

    def test_mcp_tool_is_its_command(self, agent_command: Command) -> None:
        """AGI-5.2 to AGI-5.5: the name, description, annotations and schemas."""
        name = agent_command.operation_id
        tools = {t.name: t for t in _session(self.tool, self._script()).tools}
        if name not in tools:
            raise AssertionError(f"no MCP tool {name}")
        _require(name, _mcp_tool_problems(self.tool, agent_command, tools[name]))

    def test_mcp_instructions_are_within_the_budget(self) -> None:
        """AGI-5.10, DOC-1.7."""
        length = len(_session(self.tool, self._script()).instructions)
        if not 0 < length <= INSTRUCTIONS_MAX_CHARS:
            raise AssertionError(f"the instructions have {length} characters")

    def test_mcp_answers_the_envelope(self) -> None:
        """AGI-5.5, DOC-1.7: the default pages of the two discovery commands."""
        from jsonschema import Draft202012Validator

        session = _session(self.tool, self._script())
        outputs = {t.name: t.output_schema for t in session.tools}
        for name, result in session.results.items():
            if result.is_error:
                raise AssertionError(f"{name} answers {result.structured_content}")
            checks = (Draft202012Validator(outputs[name]), validator("result-1"))
            schema = f"{self.tool.name}-result/1"
            _require(name, _answer_problems(result, schema, checks))

    def test_mcp_refuses_an_unknown_option(self) -> None:
        """AGI-5.7: ``isError`` with the error document and a hint."""
        refusal = _session(self.tool, self._script()).refusal
        schema = f"{self.tool.name}-error/1"
        problems = list(_answer_problems(refusal, schema, (validator("error-1"),)))
        document = refusal.structured_content or {}
        if not refusal.is_error:
            problems.append("isError is not true")
        if document.get("code") != "validation_error" or not document.get("hint"):
            problems.append(f"no validation_error with a hint: {document}")
        _require("an unknown option", problems)

    # --- the REST server ----------------------------------------------------------

    def test_openapi_is_valid(self) -> None:
        """AGI-6.6: the whole document as served, every reference resolved."""
        from openapi_spec_validator import OpenAPIV31SpecValidator

        document = _openapi(self.tool)
        problems = [
            f"{error.json_path}: {error.message}"
            for error in OpenAPIV31SpecValidator(document).iter_errors()
        ]
        if not str(document.get("openapi")).startswith("3.1."):
            problems.append(f"openapi is {document.get('openapi')!r}")
        # the validator does not follow the references of request bodies
        problems += [
            f"{reference} names nothing"
            for reference in sorted(set(_references(document)))
            if not _resolves(document, reference)
        ]
        _require("openapi.json", problems)

    def test_openapi_operations_are_the_catalogs(self) -> None:
        """AGI-6.6: the listed commands with a route and the server's own routes."""
        _require("openapi.json", _route_problems(self.tool, _openapi(self.tool)))

    def test_openapi_options_are_the_catalogs(self, served_command: Command) -> None:
        """AGI-6.6: every option but the paths, which the server refuses."""
        name = served_command.operation_id
        found = _operations(_openapi(self.tool)).get(name)
        if found is None:
            raise AssertionError(f"no operation {name}")
        _require(name, _operation_problems(served_command, found[2]))

    def test_server_conforms_to_the_layer(self, tmp_path: Path) -> None:
        """AGI-6.13: Tuga's conformance suite, with a key file and without one.

        Its cases about a long job, an owned dependency and an OGC API are skipped:
        the tool does not say here what it has of them.
        """
        from tuga.testing import Server, assert_conforms

        from szkarpawa.nogat_logging import ServerLog
        from szkarpawa.server import create_app

        tool = self.tool
        run_key, first, second = "a1" * 32, "b2" * 32, "c3" * 32
        variable = tool.name.upper()
        logs = tmp_path / "logs"
        apps = []
        with _isolated(tool.name):  # the server reads its keys when it is made
            os.environ[f"{variable}_API_KEY_FILE"] = _key_file(tmp_path, "api", run_key)
            try:
                apps.append(create_app(tool, workers=1))
                os.environ[f"{variable}_FRONT_KEY_FILE"] = _key_file(
                    tmp_path, "front", f"suite {first}", f"suite {second}"
                )
                log = ServerLog(tool.name, tool.version, logs)
                apps.append(create_app(tool, workers=1, log=log))
                local, front = apps
                assert_conforms(
                    Server(
                        app=front,
                        keys=(first, second),
                        local=local,
                        run_key=run_key,
                        keyed_job={"command": "commands batch", "options": _NO_CALLS},
                        logs=logs,
                    )
                )
            finally:
                for app in apps:
                    app.state.server.close()

    # --- the library --------------------------------------------------------------

    def test_public_names_import(self, module: str) -> None:
        """AGI-7.1: every name of ``__all__``."""
        _require(module, _module_problems(module))

    def test_import_loads_no_public_module_and_nothing_heavy(self) -> None:
        """AGI-7.1, AGI-7.3: what ``import <package>`` leaves in ``sys.modules``."""
        watched = (*self.tool.public_modules, *HEAVY)
        code = (
            f"import sys, {self.tool.package}; "
            f"print(*[m for m in {watched!r} if m in sys.modules])"
        )
        done = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, check=False
        )
        if done.returncode or done.stdout.strip():
            raise AssertionError(
                f"import {self.tool.package} loads: {done.stdout.strip()}{done.stderr}"
            )

    def test_consumer_passes_mypy_strict(self, tmp_path: Path) -> None:
        """AGI-7.1: the consumers type-check, and a wrong use of the types does not."""
        package = self.tool.package
        errors = _mypy(
            {
                "catalog_consumer.py": _CATALOG_CONSUMER.format(package=package),
                "consumer.py": self.consumer,
                "misuse.py": _MISUSE.format(package=package),
            },
            tmp_path,
        )
        misuse = errors.pop("misuse.py")
        _require("mypy --strict", [line for lines in errors.values() for line in lines])
        if len(misuse) != 1:
            raise AssertionError(f"mypy does not read the types of {package}: {misuse}")

    # --- the repository -----------------------------------------------------------

    def test_install_commands_are_exact(self, pytestconfig: pytest.Config) -> None:
        """REL-5.1: a Git address with a tag or a commit, the tool's of this version."""
        root = self.root or pytestconfig.rootpath
        tool = self.tool
        _require("installs", install_problems(root, tool.title, tool.version))

    def test_documents_state_no_computation_version(
        self, pytestconfig: pytest.Config
    ) -> None:
        """CMP-2.9: a number in a text stays when the command's version rises."""
        root = self.root or pytestconfig.rootpath
        _require(
            f"numbers that `{self.tool.name} commands schema` gives",
            stated_versions(root),
        )
