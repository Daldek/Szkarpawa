"""``outputSchema`` of every tool: the ``<tool>-result/1`` envelope (AGI-5.5).

The schema is Nogat's ``result-1`` as :mod:`nogat_core.schemas` ships it, made
self-contained: the definitions it takes from the other schemas of the standard
(``command_name`` and ``computation_version`` of ``commands-1``, ``code`` and
``reason`` of ``error-1``) are copied into its ``$defs`` and referenced there, and
``$id`` is dropped, because an MCP client resolves nothing outside the schema of a
tool. Only the title names the tool's envelope; the rest is the standard's, the same
for every tool, so a new revision of the standard reaches the servers with the
package. The domain document in ``result`` stays an open object with a ``schema``
key, whose shape the command catalog describes.
"""

from __future__ import annotations

import copy
import functools
from typing import Any, Final

from nogat_core import schemas
from nogat_core.catalog import result_schema

__all__ = ["output_schema"]

_ENVELOPE: Final = "result-1"
_FILE_SUFFIX: Final = ".schema.json"
_DEFINITIONS: Final = "/$defs/"


def _definition(pointer: str, reference: str) -> str:
    """Return the name of the definition a JSON pointer ``/$defs/<name>`` selects."""
    name = pointer.removeprefix(_DEFINITIONS)
    if not pointer.startswith(_DEFINITIONS) or not name or "/" in name:
        raise ValueError(f"Reference {reference!r} does not name a definition")
    return name


def _self_contained(name: str) -> dict[str, Any]:
    """Return the schema ``name`` with every definition it references from elsewhere.

    A reference to another schema of the standard (``"<file>#/$defs/<name>"``), and a
    local reference inside a definition copied from that schema, become references to
    a copy of the definition in the ``$defs`` of the result.

    Raises
    ------
    ValueError
        If a reference does not name a definition, or two definitions of different
        origins have the same name.
    """
    root = schemas.load(name)
    definitions: dict[str, Any] = root.setdefault("$defs", {})
    origins = dict.fromkeys(definitions, name)

    def imported(source: str, definition: str) -> str:
        known = origins.get(definition)
        if known is None:
            origins[definition] = source
            definitions[definition] = copy.deepcopy(
                schemas.load(source)["$defs"][definition]
            )
            walk(definitions[definition], source)
        elif known != source:
            raise ValueError(
                f"Definition {definition!r} of {source} clashes with that of {known}"
            )
        return f"#{_DEFINITIONS}{definition}"

    def walk(node: object, source: str) -> None:
        if isinstance(node, dict):
            reference = node.get("$ref")
            if isinstance(reference, str):
                file_name, _, pointer = reference.partition("#")
                origin = file_name.removesuffix(_FILE_SUFFIX) if file_name else source
                if origin != name:
                    node["$ref"] = imported(origin, _definition(pointer, reference))
                elif file_name:  # the root by its file name
                    node["$ref"] = f"#{pointer}"
            for value in list(node.values()):
                walk(value, source)
        elif isinstance(node, list):
            for value in node:
                walk(value, source)

    walk(root, name)
    root.pop("$id", None)
    return root


@functools.cache
def _envelope() -> dict[str, Any]:
    return _self_contained(_ENVELOPE)


def output_schema(tool: str) -> dict[str, Any]:
    """Return the ``outputSchema`` of the MCP tools of ``tool``.

    Parameters
    ----------
    tool : str
        The tool's name (``"toy"``).

    Returns
    -------
    dict
        Nogat's ``result-1`` envelope schema (JSON Schema 2020-12), self-contained,
        titled ``<tool>-result/1``; a new dictionary at each call, shared by every
        MCP tool of a server.
    """
    schema = copy.deepcopy(_envelope())
    schema["title"] = result_schema(tool)
    return schema
