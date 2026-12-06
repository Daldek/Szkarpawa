"""Package data is read from the installed package, not from the source tree.

Ported from Hydrolog's ``tests/contract/test_package_data.py``: there the agent guide
templates ship with the package; nogat-core ships the copies of Nogat's schemas and
error registry, which every tool's contract tests read from it (Nogat ECO-106).
"""

import json
import tomllib
from fnmatch import fnmatch
from importlib import resources
from pathlib import Path

import pytest

from nogat_core.schemas import SCHEMA_NAMES, error_registry, load

DATA = resources.files("nogat_core")
NOGAT = DATA / "schemas" / "nogat"
ROOT = Path(__file__).resolve().parents[2]


def test_marker_py_typed_ships_with_the_package():
    assert (DATA / "py.typed").is_file()


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_every_schema_is_readable_as_package_data(name):
    text = (NOGAT / f"{name}.schema.json").read_text(encoding="utf-8")

    assert load(name) == json.loads(text)
    assert load(name)["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_the_error_registry_is_readable_as_package_data():
    registry = error_registry()

    assert registry == json.loads(
        (NOGAT / "error_registry.json").read_text(encoding="utf-8")
    )
    assert {"standard_version", "outcomes", "errors"} <= set(registry)
    assert registry["errors"]


def test_an_unknown_schema_is_a_key_error():
    with pytest.raises(KeyError):
        load("no-such-1")


def test_every_copy_is_matched_by_the_package_data_patterns():
    """A copy outside the ``package-data`` patterns would be missing from a wheel."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = pyproject["tool"]["setuptools"]["package-data"]["nogat_core"]
    copies = sorted(
        f"schemas/nogat/{entry.name}" for entry in NOGAT.iterdir() if entry.is_file()
    )

    assert sorted(f"schemas/nogat/{name}.schema.json" for name in SCHEMA_NAMES) == [
        copy for copy in copies if copy.endswith(".schema.json")
    ]
    for data in ["py.typed", *copies]:
        assert any(fnmatch(data, pattern) for pattern in patterns), data
