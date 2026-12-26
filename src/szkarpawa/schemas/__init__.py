"""Nogat's shared schemas and error registry, as the tools on Szkarpawa take them.

The files of ``nogat/`` are byte-for-byte copies of Nogat's (DEV-15.6; ``README.md``
names their sources and commit): the agent schemas of AGI-4.1 (``result-1``,
``error-1``, ``commands-1``, ``command-list-1``), the exchange schemas of a server
(``server-1``, ``job-1``) and of a hand-off (``handoff-1``), the log record
(``record-1``), the formula card (``card-1``), ``error_registry.json`` (ERR-3) and
``vocabulary.json``, the shared names (DAT-10.1).
A tool on Szkarpawa keeps no second copy (Nogat ECO-106): its contract tests read
them here, from the installed package.

:func:`validator` needs ``jsonschema`` (a development dependency of the tools).
"""

from __future__ import annotations

import json
from importlib.resources import files
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from importlib.resources.abc import Traversable

    from jsonschema import Draft202012Validator

__all__ = ["SCHEMA_NAMES", "error_registry", "load", "validator", "vocabulary"]

SCHEMA_NAMES: Final = (
    "result-1",
    "error-1",
    "commands-1",
    "command-list-1",
    "server-1",
    "job-1",
    "handoff-1",
    "record-1",
    "card-1",
)
"""The copied schemas, by the stem of their file ``<name>.schema.json``."""


def _file(name: str) -> Traversable:
    return files(__name__).joinpath("nogat", name)


def load(name: str) -> dict[str, Any]:
    """Return one copied schema.

    Parameters
    ----------
    name : str
        One of :data:`SCHEMA_NAMES` (``"result-1"``).

    Returns
    -------
    dict
        The JSON Schema document.

    Raises
    ------
    KeyError
        If ``name`` is not a copied schema.

    Examples
    --------
    >>> load("result-1")["title"]
    '<tool>-result/1'
    """
    if name not in SCHEMA_NAMES:
        raise KeyError(name)
    text = _file(f"{name}.schema.json").read_text(encoding="utf-8")
    document: dict[str, Any] = json.loads(text)
    return document


def error_registry() -> dict[str, Any]:
    """Return the copy of Nogat's ``error_registry.json`` (ERR-3).

    Returns
    -------
    dict
        The registry: ``standard_version``, ``outcomes`` and ``errors``.
    """
    document: dict[str, Any] = json.loads(
        _file("error_registry.json").read_text(encoding="utf-8")
    )
    return document


def vocabulary() -> dict[str, Any]:
    """Return the copy of Nogat's ``vocabulary.json``, the shared names.

    Returns
    -------
    dict
        The vocabulary, with the names of the data model and those they replace
        (``data_fields``, ``renamed_fields``) and the systems of heights
        (``height_systems``).
    """
    document: dict[str, Any] = json.loads(
        _file("vocabulary.json").read_text(encoding="utf-8")
    )
    return document


def validator(name: str) -> Draft202012Validator:
    """Return a validator of one schema that resolves ``$ref`` between the copies.

    Parameters
    ----------
    name : str
        One of :data:`SCHEMA_NAMES`.

    Returns
    -------
    jsonschema.Draft202012Validator
        The validator (``iter_errors``, ``validate``).
    """
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    registry: Registry[Any] = Registry()
    for item in SCHEMA_NAMES:
        schema = load(item)
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
    return Draft202012Validator(load(name), registry=registry)
