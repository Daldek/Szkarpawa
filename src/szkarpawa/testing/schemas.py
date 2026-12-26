"""A document's schema while its fields are renamed (Nogat AGI-4.1, DAT-1.1).

The readers of a document learn its new field names before its writer changes. Until
then the schema a tool ships names both, the old one ``deprecated``, and accepts a
document that has either: :func:`with_both_names` makes it from the schema of what the
tool writes, in the script that generates its schemas.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from szkarpawa._data_model import old_names

__all__ = ["with_both_names"]


def with_both_names(schema: Mapping[str, Any], project: str) -> dict[str, Any]:
    """Return a schema of the old field names that takes the present ones too.

    Parameters
    ----------
    schema : Mapping
        The JSON Schema of a document with its fields in ``properties``.
    project : str
        The project that writes the document, by its name in Nogat's registry
        (``"Statystyk"``).

    Returns
    -------
    dict
        The schema in which each old name of ``properties`` is ``deprecated`` and has
        the present name, of the same form, before it; where the old name was
        required, one of the two is (``allOf``). Objects inside it are left as they
        are.

    Examples
    --------
    >>> both = with_both_names(
    ...     {"properties": {"station": {"type": "string"}}, "required": ["station"]},
    ...     "Oceanolog",
    ... )
    >>> list(both["properties"]), both["required"]
    (['station_code', 'station'], [])
    >>> both["allOf"]
    [{'anyOf': [{'required': ['station_code']}, {'required': ['station']}]}]
    """
    present = {old: new for new, names in old_names(project).items() for old in names}
    properties: dict[str, Any] = {}
    for name, form in schema.get("properties", {}).items():
        new = present.get(name)
        if new is None:
            properties[name] = form
            continue
        properties.setdefault(new, form)
        properties[name] = {
            **form,
            "deprecated": True,
            "description": f"The old name of `{new}`",
        }
    required = schema.get("required", [])
    either = [
        {"anyOf": [{"required": [present[name]]}, {"required": [name]}]}
        for name in required
        if name in present
    ]
    result = {**schema, "properties": properties}
    if "required" in schema:
        result["required"] = [name for name in required if name not in present]
    if either:
        result["allOf"] = [*schema.get("allOf", []), *either]
    return result
