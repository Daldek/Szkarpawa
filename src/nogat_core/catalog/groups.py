"""The command groups of a tool's catalog and how they are collected.

A *group* is a module that exports ``COMMANDS``, a tuple of
:class:`~nogat_core.Command` whose names share the first word (the group: ``tc
kirpich`` and ``tc nrcs`` belong to ``tc``), or a function ``commands(tool: str)``
that returns such a tuple for a tool's name (the framework's own groups,
:mod:`nogat_core.catalog.config` and :mod:`nogat_core.catalog.meta`, whose
``operation_id`` carry the tool's prefix). The modules a :class:`~nogat_core.Tool`
names make up its catalog; their order is the order of groups in the help, in the
agent guide and in the catalog (commands inside a group are sorted by name). Modules
are imported when the catalog is first read.
"""

from __future__ import annotations

import importlib
from collections.abc import Sequence
from types import ModuleType

from nogat_core.catalog.spec import Command

__all__ = ["collect_commands"]


def _module_commands(module: ModuleType, tool: str) -> object:
    """Return what a group module declares: ``COMMANDS`` or ``commands(tool)``."""
    commands = getattr(module, "COMMANDS", None)
    if commands is None and callable(getattr(module, "commands", None)):
        commands = module.commands(tool)
    return commands


def collect_commands(
    modules: Sequence[str | ModuleType], *, tool: str
) -> tuple[Command, ...]:
    """Collect and check the commands of a tool's group modules.

    Parameters
    ----------
    modules : sequence of str or module
        Group modules, by import name or as module objects, each exporting
        ``COMMANDS`` or ``commands(tool)``.
    tool : str
        Name of the tool: the prefix every ``operation_id`` and result schema must
        carry.

    Returns
    -------
    tuple of Command
        Commands ordered by group (the order of ``modules``), then by name.

    Raises
    ------
    ValueError
        If a module does not declare a non-empty tuple of commands, holds commands of
        more than one group, shares its group with another module, a command carries
        another tool's prefix, or two commands have the same name or
        ``operation_id``, a current or a deprecated one.
    ModuleNotFoundError
        If a named module does not exist.
    """
    collected: list[Command] = []
    groups: dict[str, str] = {}
    names: set[str] = set()
    operation_ids: set[str] = set()
    for entry in modules:
        module = importlib.import_module(entry) if isinstance(entry, str) else entry
        label = module.__name__
        commands = _module_commands(module, tool)
        if (
            not isinstance(commands, tuple)
            or not commands
            or not all(isinstance(command, Command) for command in commands)
        ):
            raise ValueError(
                f"{label}: COMMANDS (or commands(tool)) must be a non-empty tuple of "
                "Command"
            )
        module_groups = {command.group for command in commands}
        if len(module_groups) != 1:
            raise ValueError(
                f"{label}: commands of several groups: {sorted(module_groups)}"
            )
        group = next(iter(module_groups))
        if group in groups:
            raise ValueError(
                f"{label}: group {group!r} is already defined by {groups[group]}"
            )
        groups[group] = label
        for command in sorted(commands, key=lambda item: item.name):
            if command.tool != tool:
                raise ValueError(
                    f"{label}: command {command.name!r} has the prefix "
                    f"{command.tool!r}, not {tool!r}"
                )
            own = {command.name, *command.deprecated_names}
            ids = {command.operation_id, *command.deprecated_operation_ids}
            if own & names or ids & operation_ids:
                raise ValueError(f"{label}: duplicate command {command.name!r}")
            names.update(own)
            operation_ids.update(ids)
            collected.append(command)
    return tuple(collected)
