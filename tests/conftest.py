"""Pytest configuration and shared fixtures of Szkarpawa's tests.

The tests exercise the framework through a toy tool (:mod:`tests.toy`), which declares
itself as a real tool does and uses every feature of the framework.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from szkarpawa import Tool
from tests.toy import TOOL


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Isolate every test from the settings of the developer's machine."""
    for name in list(os.environ):
        if name.startswith(("TOY_", "NOGAT_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("NOGAT_CONFIG", str(tmp_path / "absent.toml"))
    for name in ("XDG_CONFIG_HOME", "LOCALAPPDATA"):  # the key files
        monkeypatch.setenv(name, str(tmp_path / "config"))


@pytest.fixture
def keys(tmp_path: Path) -> Path:
    """Return the directory of the fixed key files, ``<config>/nogat/keys``."""
    from tuga import config_dir

    directory = config_dir() / "keys"
    directory.mkdir(parents=True)
    return directory


@pytest.fixture
def toy() -> Tool:
    """Return the toy tool."""
    return TOOL


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Make ``tmp_path`` the home directory that ``~`` stands for, and return it.

    ``os.path.expanduser`` reads ``HOME`` on POSIX and ``USERPROFILE`` on Windows.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path
