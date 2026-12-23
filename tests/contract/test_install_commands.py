"""Szkarpawa's own install commands are exact (Nogat REL-5.1).

Each names the Git address with the tag of the version that runs: the hints of the
errors, the documents and the metadata. The checks are those of the contract suite
(``tests/contract/test_tool_contract.py`` shows what they find).
"""

from pathlib import Path

import pytest

import szkarpawa
from szkarpawa.mcp.server import INSTALL_HINT as MCP_HINT
from szkarpawa.server import INSTALL_HINT as SERVER_HINT
from szkarpawa.testing._installs import inexact_commands, install_problems

ROOT = Path(__file__).resolve().parents[2]


def test_every_install_command_names_the_running_release():
    problems = install_problems(ROOT, "Szkarpawa", szkarpawa.__version__)
    # Tuga is declared without a commit until it is published with one to pin.
    assert [line for line in problems if not line.endswith("/Tuga.git")] == []


@pytest.mark.parametrize(
    ("extra", "hint"), [("mcp", MCP_HINT), ("server", SERVER_HINT)]
)
def test_the_hint_of_a_missing_extra_is_an_exact_command(extra, hint):
    assert hint == (
        f'pip install "szkarpawa[{extra}] @ git+https://github.com/Daldek/Szkarpawa.git'
        f'@v{szkarpawa.__version__}"'
    )
    assert inexact_commands(hint) == []
