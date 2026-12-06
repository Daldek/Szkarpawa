"""The copies of Nogat's schemas are valid, name themselves and are the listed bytes.

``src/nogat_core/schemas/nogat/`` holds byte-for-byte copies of Nogat's files
(DEV-15.6); its ``README.md`` lists the first 16 hex digits of each copy's SHA-256.
Every schema is valid JSON Schema 2020-12, names itself by its ``$id`` and refers only
to the copies; the toy's envelope and error document validate against them.
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

import nogat_core
from nogat_core.exceptions import error_document
from nogat_core.schemas import SCHEMA_NAMES, load, validator
from tests.toy import TOOL

NOGAT = Path(nogat_core.__file__).parent / "schemas" / "nogat"
NOGAT_ID = "https://github.com/Daldek/Nogat/schemas/"
ROW = re.compile(r"^\| `(?P<file>[^`]+)` \|.*\| `(?P<sha>[0-9a-f]{16})` \|$")


def _listed() -> dict[str, str]:
    """The copies of the README by their path from ``nogat/``, with their SHA-256."""
    readme = (NOGAT / "README.md").read_text(encoding="utf-8")
    return {
        match["file"]: match["sha"]
        for match in map(ROW.match, readme.splitlines())
        if match
    }


def _refs(node: Any) -> list[str]:
    if isinstance(node, dict):
        found = [node["$ref"]] if isinstance(node.get("$ref"), str) else []
        return found + [ref for value in node.values() for ref in _refs(value)]
    if isinstance(node, list):
        return [ref for value in node for ref in _refs(value)]
    return []


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_every_copy_is_valid_json_schema_2020_12(name):
    schema = load(name)

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_every_copy_names_itself_by_its_id(name):
    identifier = load(name)["$id"]

    assert identifier.startswith(NOGAT_ID)
    assert identifier.endswith(f"/{name}.schema.json")


def test_the_ids_are_distinct():
    ids = [load(name)["$id"] for name in SCHEMA_NAMES]

    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_every_reference_is_to_the_schema_itself_or_another_copy(name):
    ids = {load(other)["$id"] for other in SCHEMA_NAMES}
    schema = load(name)
    base = schema["$id"].rsplit("/", 1)[0] + "/"

    for ref in _refs(schema):
        target = ref.split("#", 1)[0]
        if target:
            assert (target if "://" in target else base + target) in ids, ref


def test_every_copy_is_listed_with_its_sha256():
    listed = _listed()
    copies = {path.name for path in NOGAT.iterdir() if path.name != "README.md"}

    assert copies <= set(listed), sorted(copies - set(listed))
    for relative, sha in listed.items():
        data = (NOGAT / relative).read_bytes()
        assert hashlib.sha256(data).hexdigest()[:16] == sha, relative


@pytest.mark.parametrize(
    ("command", "options"),
    [
        ("calc add", {"a": 1.5, "b": 2}),
        ("calc divide", {"numerator": 3, "denominator": 0.2}),
        ("calc mean", {"values": [1, 2, 3, 4]}),
        ("commands list", {"limit": 2}),
    ],
)
def test_a_toy_envelope_validates_against_result_1(command, options):
    envelope = json.loads(TOOL.run_command(command, options).to_json())

    validator("result-1").validate(envelope)
    assert envelope["schema"] == "toy-result/1"


@pytest.mark.parametrize(
    ("command", "options", "code"),
    [
        ("calc divide", {"numerator": 3, "denominator": 0}, "calculation_error"),
        ("calc divide", {"numerator": 3, "denominator": -1}, "validation_error"),
        ("calc nope", {}, "not_found"),
    ],
)
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_a_toy_error_document_validates_against_error_1(command, options, code, lang):
    with pytest.raises(nogat_core.NogatCoreError) as caught:
        TOOL.run_command(command, options)

    document = error_document(caught.value, command, lang, tool=TOOL.name)

    validator("error-1").validate(document)
    assert (document["schema"], document["code"]) == ("toy-error/1", code)
