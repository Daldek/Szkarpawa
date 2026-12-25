"""Szkarpawa's own install commands are exact (Nogat REL-5.1).

Each names the Git address with the tag of the version that runs, for a development
version that of the last release or a commit: the hints of the errors, the documents
and the metadata. The checks are those of the contract suite
(``tests/contract/test_tool_contract.py`` shows what they find).
"""

from pathlib import Path

import pytest

import szkarpawa
from szkarpawa import _install
from szkarpawa._install import install_command
from szkarpawa.mcp.server import INSTALL_HINT as MCP_HINT
from szkarpawa.server import INSTALL_HINT as SERVER_HINT
from szkarpawa.testing._installs import inexact_commands, install_problems

ROOT = Path(__file__).resolve().parents[2]
ADDRESS = "git+https://github.com/Daldek/Szkarpawa.git"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def test_every_install_command_names_the_running_release():
    problems = install_problems(ROOT, "Szkarpawa", szkarpawa.__version__)
    # Tuga is declared without a commit until it is published with one to pin.
    assert [line for line in problems if not line.endswith("/Tuga.git")] == []


class _Installed:
    """The package as an installer recorded it: its ``direct_url.json``."""

    def __init__(self, origin):
        self.origin = origin

    def read_text(self, name):
        return self.origin if name == "direct_url.json" else ""


@pytest.mark.parametrize(
    ("version", "origin", "command"),
    [
        ("1.2.0", "", f'pip install "szkarpawa[mcp] @ {ADDRESS}@v1.2.0"'),
        (
            "1.3.0.dev0",
            f'{{"vcs_info": {{"commit_id": "{COMMIT}"}}}}',
            f'pip install "szkarpawa[mcp] @ {ADDRESS}@{COMMIT}"',
        ),
        ("1.3.0.dev0", '{"dir_info": {"editable": true}}', "uv sync --all-extras"),
        ("1.3.0.dev0", "", "uv sync --all-extras"),
    ],
)
def test_the_command_names_the_tag_the_commit_or_the_checkout(
    monkeypatch, version, origin, command
):
    """A development version has no tag to install."""
    monkeypatch.setattr(_install, "__version__", version)
    monkeypatch.setattr(
        "importlib.metadata.distribution", lambda name: _Installed(origin)
    )

    assert install_command("mcp") == command


@pytest.mark.parametrize(
    ("extra", "hint"), [("mcp", MCP_HINT), ("server", SERVER_HINT)]
)
def test_the_hint_of_a_missing_extra_is_an_exact_command(extra, hint):
    assert hint == install_command(extra)
    assert inexact_commands(hint) == []
