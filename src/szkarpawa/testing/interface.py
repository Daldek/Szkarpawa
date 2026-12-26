r"""The interface snapshot of a tool on Szkarpawa: ``interface/`` (Nogat AGI-4.5).

Every Nogat project commits ``interface/``, the snapshot of its public interfaces in
the format ``nogat-interface/1``, so a change of an interface shows in a commit and
Nogat's conformance checker reads it at a candidate's commits (AGI-4.7, ECO-123). This
module writes it for a :class:`~szkarpawa.Tool` by wrapping
:mod:`szkarpawa.nogat_interface`, Nogat's reference module, which Szkarpawa ships for
every tool on it (ECO-106):

* ``catalog.json``: the unchanged commands of ``<tool> commands schema --json``,
  assembled command by command (``--command``), since without one the answer is a
  page of the catalog (AGI-4.6);
* ``cli.json``: the command line, ``<tool>`` with its general options, each catalog
  command (a replaced one too: it still runs), ``<tool> mcp`` and ``<tool> server``,
  read from their parsers (its values are checked after parsing, so every value
  option is a ``string``; ``catalog.json`` has their types), each option with the
  unit its catalog declares, and each name kept after a renaming ``deprecated`` with
  the name that replaces it (AGI-3.20); beside it ``<tool>-mcp`` where the package
  installs that console script (any other script of the package is an error: it has no
  parser here);
* ``mcp.json``: the tool list an in-memory MCP client sees of ``<tool> mcp`` with its
  defaults (needs the ``mcp`` extra);
* ``openapi.json`` and ``routes.json``: the OpenAPI document and every route of the
  server's app (needs the ``server`` extra), or of the apps the tool names (its GUI);
* ``library.json``: the signatures of the names in its package's ``__all__`` and in
  that of each module it names public (:attr:`Tool.public_modules`, AGI-7.1);
* ``config.json``: ``<tool> config show --json`` without a configuration file or a
  setting in the environment, the default directories written ``<data_dir>`` and
  ``<state_dir>``, a whole number as one, each credential ``secret`` with its
  ``files`` and without a value;
* ``errors.json``: the codes of the error registry a call can end with, their exit
  codes and HTTP statuses;
* ``calls.json``: the calls of other tools that the tool stores, from the function
  it names; without one the member is absent, with its reason in
  ``interface/README.md``.

Every member is read in this process; while it is read, no ``NOGAT_*`` or
``<TOOL>_*`` variable is set, ``NOGAT_CONFIG`` names a file that does not exist and
the user's key files are out of reach, so the snapshot is the same on every machine.

Use from a tool's tests, the freshness check of its gate::

    from szkarpawa.testing import interface

    def test_interface_snapshot_is_fresh():
        interface.assert_fresh(ROOT / "interface", TOOL)

and to write it again after a change of an interface::

    python -m szkarpawa.testing.interface write --tool statystyk.tool:TOOL \
        --directory interface

Without ``--tool`` the command writes Szkarpawa's own snapshot: its library, with the
modules it names public (:data:`PUBLIC_MODULES`), and the error codes; Szkarpawa has no
command line, server or configuration of its own.
"""

from __future__ import annotations

import argparse
import contextlib
import filecmp
import importlib
import importlib.metadata
import io
import os
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from szkarpawa import nogat_interface
from szkarpawa._errors import CODES

if TYPE_CHECKING:
    from szkarpawa.tool import Tool

__all__ = [
    "PUBLIC_MODULES",
    "assert_fresh",
    "framework_snapshot",
    "main",
    "snapshot",
    "stale",
    "write",
]

Members = tuple[dict[str, Any], dict[str, str]]
"""The members available, by file name, and the absent ones with their reasons."""

NO_CALLS: Final = "the tool stores no calls of other tools"
"""The reason of an absent ``calls.json`` when the tool names no function of calls."""

PUBLIC_MODULES: Final = (
    "szkarpawa.cli",
    "szkarpawa.guide",
    "szkarpawa.mcp",
    "szkarpawa.nogat_cli",
    "szkarpawa.nogat_formulas",
    "szkarpawa.nogat_logging",
    "szkarpawa.schemas",
    "szkarpawa.server",
    "szkarpawa.testing.contract",
    "szkarpawa.testing.corpus",
    "szkarpawa.testing.formulas",
    "szkarpawa.testing.interface",
    "szkarpawa.testing.schemas",
)
"""The modules Szkarpawa names public beside its top level (AGI-7.1); docs/USAGE.md says
what each is for."""

_PROGRAM: Final = "python -m szkarpawa.testing.interface"


class _Failed(RuntimeError):
    """A command of the tool ended with an error while its snapshot was read."""


@contextlib.contextmanager
def _isolated(tool: str | None) -> Iterator[None]:
    """Hide every setting of the environment and the configuration file."""
    prefixes = ("NOGAT_",) + ((f"{tool.upper()}_",) if tool else ())
    # where platformdirs and Tuga look for the user's configuration, and so the keys
    homes = ("XDG_CONFIG_HOME", "LOCALAPPDATA")
    saved = dict(os.environ)
    with tempfile.TemporaryDirectory(prefix="szkarpawa-interface-") as empty:
        for name in [n for n in os.environ if n.startswith(prefixes)]:
            del os.environ[name]
        os.environ["NOGAT_CONFIG"] = str(Path(empty) / "nogat.toml")
        os.environ.update(dict.fromkeys(homes, empty))
        try:
            yield
        finally:
            os.environ.clear()
            os.environ.update(saved)


def _runner(tool: Tool) -> Callable[[list[str]], str]:
    """Run a command line of the tool in this process; return its stdout."""
    from szkarpawa.cli.main import main as cli_main

    def run(argv: list[str]) -> str:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = cli_main(tool, argv[1:])
        if status != 0:
            raise _Failed(
                f"{' '.join(argv)} ended with {status}: {stderr.getvalue().strip()}"
            )
        return stdout.getvalue()

    return run


def _console_scripts(tool: Tool) -> set[str]:
    """Return the console scripts that the tool's package installs."""
    return {
        entry.name
        for entry in importlib.metadata.entry_points(group="console_scripts")
        if entry.module.partition(".")[0] == tool.package
    }


def _cli(tool: Tool) -> dict[str, Any]:
    """Read the tool's command lines from the parsers they are parsed with."""
    from szkarpawa.cli.parser import (
        build_command_parser,
        build_mcp_parser,
        build_root_parser,
        build_server_parser,
    )

    def options(parser: argparse.ArgumentParser) -> list[dict[str, Any]]:
        read = nogat_interface.read_argparse(
            parser, tool.name, program=tool.name, removed_in=tool.removed_in
        )
        found: list[dict[str, Any]] = read["programs"][0]["commands"][0]["options"]
        return found

    ends = {} if tool.removed_in is None else {"removed_in": tool.removed_in}
    # The root parser is the help of the groups too: its positionals are the groups.
    general = [o for o in options(build_root_parser(tool, "en")) if o["name"][0] == "-"]
    commands: list[dict[str, Any]] = [{"name": tool.name, "options": general}]
    for word, parser in (
        ("mcp", build_mcp_parser(tool, "en")),
        ("server", build_server_parser(tool, "en")),
    ):
        own = options(parser)
        named = {o["name"] for o in own}
        inherited = [o for o in general if o["name"] not in named]
        commands.append(
            {"name": word, "options": sorted(inherited + own, key=lambda o: o["name"])}
        )
    for command in tool.commands():
        # The parser takes strings; the unit of each option is the catalog's.
        units = {
            declared.flag: declared.unit
            for option in command.options
            for declared in (option, *option.former)
            if declared.unit
        }
        read = options(build_command_parser(command, "en"))
        for entry in read:
            if entry["name"] in units:
                entry["unit"] = units[entry["name"]]
        entry = {"name": command.name, "options": read}
        if command.replaced_by is not None:
            entry |= {"deprecated": True, "replaced_by": command.replaced_by, **ends}
        commands.append(entry)
        commands.extend(
            {
                "name": old,
                "options": [],
                "deprecated": True,
                "replaced_by": command.name,
                **ends,
            }
            for old in command.deprecated_names
        )
    programs: list[dict[str, Any]] = [
        {
            "name": tool.name,
            "commands": sorted(commands, key=lambda c: str(c["name"])),
        }
    ]
    mcp = f"{tool.name}-mcp"
    scripts = _console_scripts(tool)
    if unknown := scripts - {tool.name, mcp}:
        raise _Failed(f"no parser of the console scripts {', '.join(sorted(unknown))}")
    if mcp in scripts:
        from szkarpawa.mcp.server import _parser

        script = nogat_interface.read_argparse(
            _parser(tool, mcp), tool.name, program=mcp
        )
        programs += script["programs"]
    return {"schema": f"{tool.name}-cli/1", "programs": programs}


def _mcp_tools(tool: Tool) -> list[Any]:
    """Return the tools an in-memory MCP client lists of the tool's server."""
    from szkarpawa.mcp import create_server

    server = create_server(tool)
    import anyio
    from mcp import Client

    async def listing() -> list[Any]:
        async with Client(server) as client:
            return list((await client.list_tools()).tools)

    return anyio.run(listing)


def _config(tool: Tool, run: Callable[[list[str]], str]) -> dict[str, Any]:
    """Read ``config show --json`` in the shape of :func:`read_config`."""
    import json

    from szkarpawa._settings import default_data_dir, default_state_dir

    envelope = json.loads(run([tool.name, "config", "show", "--json"]))
    shown = envelope["result"]
    document = {
        "keys": {
            item["key"]: {
                "value": int(item["value"])
                if item["value"].isdigit()
                else item["value"],
                "source": item["source"],
            }
            for item in shown["settings"]
        },
        "credentials": {item["name"]: item for item in shown["credentials"]},
    }
    return nogat_interface.read_config(
        document,
        tool.name,
        placeholders={
            "<data_dir>": default_data_dir(),
            "<state_dir>": default_state_dir(),
        },
    )


def _library(package: str, project: str, modules: Sequence[str]) -> dict[str, Any]:
    """Return the signatures of a package's public names and its public modules'."""
    return nogat_interface.read_library(
        importlib.import_module(package),
        project,
        modules=[importlib.import_module(name) for name in modules],
    )


def _errors(project: str) -> dict[str, Any]:
    """Return the codes of the error registry with their exit and HTTP codes."""
    return {
        "schema": f"{project}-errors/1",
        "errors": [
            {"code": c.code, "exit_code": c.exit_code, "http_status": c.http_status}
            for c in sorted(CODES, key=lambda c: c.code)
        ],
    }


def snapshot(
    tool: Tool,
    *,
    apps: Mapping[str, Any] | None = None,
    calls: Callable[[], Mapping[str, Any]] | None = None,
) -> Members:
    """Read the nine members of a tool's ``interface/``.

    Parameters
    ----------
    tool : Tool
        The tool.
    apps : Mapping, optional
        The ASGI apps whose routes ``routes.json`` lists, by name; by default the
        tool's server, ``{"api": create_app(tool)}``. A tool with a GUI names both.
    calls : callable, optional
        The function that returns the calls of other tools the tool stores
        (:func:`~szkarpawa.nogat_interface.read_calls`); without it ``calls.json``
        is absent.

    Returns
    -------
    tuple
        The members by file name and the absent ones with their reasons.

    Raises
    ------
    MissingDependencyError
        If the ``mcp`` or the ``server`` extra is not installed.
    RuntimeError
        If ``commands list``, ``commands schema`` or ``config show`` fails, or the
        package installs a console script other than ``<tool>`` and ``<tool>-mcp``.
    """
    from szkarpawa.mcp.server import _require_sdk
    from szkarpawa.server import create_app, require_server_extra
    from szkarpawa.server._openapi import openapi_document

    _require_sdk()
    require_server_extra()
    with _isolated(tool.name):
        run = _runner(tool)
        members: dict[str, Any] = {
            # A page of the catalog is the whole answer: assemble it per command.
            "catalog.json": nogat_interface.read_catalog(
                [tool.name], requires_command=True, run=run
            ),
            "cli.json": _cli(tool),
            "mcp.json": nogat_interface.read_mcp(_mcp_tools(tool), tool.name),
            "openapi.json": nogat_interface.read_openapi(dict(openapi_document(tool))),
            "routes.json": nogat_interface.read_routes(
                apps if apps is not None else {"api": create_app(tool)}, tool.name
            ),
            "library.json": _library(tool.package, tool.name, tool.public_modules),
            "config.json": _config(tool, run),
            "errors.json": _errors(tool.name),
        }
        absent: dict[str, str] = {}
        if calls is None:
            absent["calls.json"] = NO_CALLS
        else:
            members["calls.json"] = nogat_interface.read_calls(calls, tool.name)
    return members, absent


def framework_snapshot() -> Members:
    """Read Szkarpawa's own ``interface/``: its library and its error codes.

    Returns
    -------
    tuple
        The members by file name and the absent ones with their reasons.

    Raises
    ------
    MissingDependencyError
        If the ``server`` extra, which the hooks of a GUI need, is not installed.
    """
    library = "it is a library; each tool on it writes these of its own"
    members = {
        "library.json": _library("szkarpawa", "szkarpawa", PUBLIC_MODULES),
        "errors.json": _errors("szkarpawa"),
    }
    absent = {
        "catalog.json": f"Szkarpawa has no command catalog: {library}",
        "cli.json": (
            f"Szkarpawa has no command line: {library}; the modules "
            f"`szkarpawa.testing.corpus` and `szkarpawa.testing.interface` are test "
            f"helpers run with `python -m`"
        ),
        "mcp.json": f"Szkarpawa has no MCP server: {library}",
        "openapi.json": f"Szkarpawa has no server: {library}",
        "routes.json": f"Szkarpawa has no server: {library}",
        "config.json": f"Szkarpawa has no `config show`: {library}",
        "calls.json": "Szkarpawa stores no calls of other tools",
    }
    return members, absent


def _members(
    tool: Tool | None,
    apps: Mapping[str, Any] | None,
    calls: Callable[[], Mapping[str, Any]] | None,
) -> Members:
    if tool is None:
        return framework_snapshot()
    return snapshot(tool, apps=apps, calls=calls)


def write(
    directory: str | os.PathLike[str],
    tool: Tool | None = None,
    *,
    apps: Mapping[str, Any] | None = None,
    calls: Callable[[], Mapping[str, Any]] | None = None,
) -> None:
    """Write ``interface/`` of a tool, or Szkarpawa's own without one.

    Parameters
    ----------
    directory : str or os.PathLike
        The directory, ``interface`` at the root of the repository.
    tool : Tool, optional
        The tool; ``None`` writes Szkarpawa's own snapshot.
    apps, calls
        As in :func:`snapshot`.
    """
    members, absent = _members(tool, apps, calls)
    nogat_interface.write_interface(Path(directory), members, absent=absent)


def stale(
    directory: str | os.PathLike[str],
    tool: Tool | None = None,
    *,
    apps: Mapping[str, Any] | None = None,
    calls: Callable[[], Mapping[str, Any]] | None = None,
) -> list[str]:
    """Return the files of ``interface/`` that differ from a fresh snapshot.

    Parameters
    ----------
    directory : str or os.PathLike
        The committed snapshot.
    tool : Tool, optional
        The tool; ``None`` compares Szkarpawa's own snapshot.
    apps, calls
        As in :func:`snapshot`.

    Returns
    -------
    list of str
        The names of the files that differ, are missing or are left over, sorted;
        empty when the snapshot is fresh.
    """
    committed = Path(directory)
    with tempfile.TemporaryDirectory(prefix="szkarpawa-interface-") as fresh:
        write(fresh, tool, apps=apps, calls=calls)
        expected = {p.name for p in Path(fresh).iterdir()}
        found = {p.name for p in committed.iterdir()} if committed.is_dir() else set()
        return sorted(
            name
            for name in expected | found
            if name not in expected
            or name not in found
            or not filecmp.cmp(Path(fresh) / name, committed / name, shallow=False)
        )


def assert_fresh(
    directory: str | os.PathLike[str],
    tool: Tool | None = None,
    *,
    apps: Mapping[str, Any] | None = None,
    calls: Callable[[], Mapping[str, Any]] | None = None,
) -> None:
    """Fail when the committed ``interface/`` differs from a fresh snapshot.

    Parameters
    ----------
    directory : str or os.PathLike
        The committed snapshot.
    tool : Tool, optional
        The tool; ``None`` checks Szkarpawa's own snapshot.
    apps, calls
        As in :func:`snapshot`.

    Raises
    ------
    AssertionError
        Naming the files that differ and the command that writes them again.
    """
    differing = stale(directory, tool, apps=apps, calls=calls)
    if differing:
        where = f" --tool {tool.ref}" if tool is not None else ""
        raise AssertionError(
            f"interface/ is not fresh: {', '.join(differing)} differ; write it "
            f"again with `{_PROGRAM} write{where} --directory {directory}`"
        )


def _reference(ref: str) -> Any:
    module, _, attribute = ref.partition(":")
    return getattr(importlib.import_module(module), attribute)


def main(argv: Sequence[str] | None = None) -> int:
    """Write or check an ``interface/`` from the command line.

    ``python -m szkarpawa.testing.interface write|check [--tool <module>:<attribute>]
    --directory interface [--app NAME=<module>:<attribute>]... [--calls
    <module>:<attribute>]``; an ``--app`` names an ASGI app, or a function without
    arguments that returns one.

    Parameters
    ----------
    argv : sequence of str, optional
        The arguments; ``sys.argv[1:]`` by default.

    Returns
    -------
    int
        0 when written or fresh, 1 when the check finds files that differ.
    """
    from szkarpawa.tool import load_tool

    parser = argparse.ArgumentParser(
        prog=_PROGRAM,
        description="Write or check the interface snapshot of a tool (AGI-4.5).",
    )
    parser.add_argument("action", choices=("write", "check"))
    parser.add_argument(
        "--tool", help="<module>:<attribute> of a Tool; without it, Szkarpawa's own"
    )
    parser.add_argument("--directory", required=True, help="the interface directory")
    parser.add_argument(
        "--app",
        action="append",
        default=[],
        metavar="NAME=REF",
        help="an ASGI app of routes.json, or a function returning one (repeatable)",
    )
    parser.add_argument("--calls", help="<module>:<attribute> of the calls function")
    arguments = parser.parse_args(argv)
    tool = load_tool(arguments.tool) if arguments.tool else None
    apps: dict[str, Any] | None = None
    if arguments.app:
        apps = {}
        for given in arguments.app:
            name, _, ref = given.partition("=")
            app = _reference(ref)
            apps[name] = app() if callable(app) and not hasattr(app, "router") else app
    calls = _reference(arguments.calls) if arguments.calls else None
    if arguments.action == "write":
        write(arguments.directory, tool, apps=apps, calls=calls)
        return 0
    differing = stale(arguments.directory, tool, apps=apps, calls=calls)
    for name in differing:
        print(name, file=sys.stderr)
    return 1 if differing else 0


if __name__ == "__main__":
    raise SystemExit(main())
