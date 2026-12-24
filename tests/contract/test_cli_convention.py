"""The toy's program keeps the convention of the command line (Nogat AGI §3, AGI-3.21).

The checks are Nogat's reference module, ``szkarpawa.nogat_cli``, which runs the program
as a user does; a tool on Szkarpawa has the same test with its own calls.
"""

import sys
from pathlib import Path

import pytest

from szkarpawa.nogat_cli import CHECKS, OldName, Program, problems

ROOT = Path(__file__).resolve().parents[2]
PROGRAM = Program(
    tool="toy",
    argv=(sys.executable, "-m", "tests.toy"),
    environment={"PYTHONPATH": str(ROOT)},
    call=("calc", "add", "--a", "1.5", "--b", "2"),
    single=("--a", "1.5"),
    missing_file=("files", "read", "--input-file", "none.json"),
    write=("files", "write", "--text", "hello", "--output", "hello.txt"),
    old_names=(
        OldName(("calc", "plus", "--a", "1", "--b", "2"), "calc plus", "calc add"),
        OldName(("calc", "add", "--a", "1", "--addend", "2"), "--addend", "--b"),
        OldName(("calc", "period", "--first-year", "1991"), "--first-year", "--years"),
        OldName(("calc", "period", "--last-year", "2020"), "--last-year", "--years"),
        OldName(("calc", "sum", "--a", "1", "--b", "2"), "calc sum", "abacus calc add"),
        OldName(
            ("legacy", "mean", "--values", "1,2,3"), "legacy mean", "abacus series mean"
        ),
    ),
    waits={
        "help": "the examples of the program and of a group",
        "log_level": "an unknown level is ignored",
        "settings": "the form of config show before standard 1.13",
    },
)


@pytest.mark.parametrize("check", CHECKS)
def test_the_program_keeps_the_convention(check):
    if check in PROGRAM.waits:
        pytest.skip(PROGRAM.waits[check])
    assert problems(PROGRAM, check) == []
