"""A variant of the toy tool whose ``calc add`` raised its computation version."""

from __future__ import annotations

import dataclasses

from nogat_core import Tool
from tests.toy import TOOL as TOY
from tests.toy.calc import COMMANDS as CALC

COMMANDS = tuple(
    dataclasses.replace(command, computation_version=2)
    if command.name == "calc add"
    else command
    for command in CALC
)
"""The group ``calc`` of the toy, ``calc add`` at computation version 2."""

RAISED = Tool(
    name="toy",
    title="Toy",
    version=TOY.version,
    package="tests.toy",
    ref="tests.unit._corpus_toys:RAISED",
    summary=TOY.summary,
    summary_pl=TOY.summary_pl,
    groups=("tests.unit._corpus_toys",),
    notices=TOY.notices,
    ranges=TOY.ranges,
)
"""The toy with only its group ``calc``, ``calc add`` raised to 2."""
