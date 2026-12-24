"""The names of the data model (Nogat DAT §10), for the readers of a tool.

A field that was renamed is known by its presence, never by the number of its document
(AGI-4.1): a reader takes the present name, and an old one where the present is absent
(DAT-1.1), for good, since a stored file is not rewritten (DAT-1.2). The names, the
fields that only changed their unit suffix (per project) and the systems of heights
come from the copy of Nogat's ``vocabulary.json``
(:func:`szkarpawa.schemas.vocabulary`), so no tool keeps a list of its own.

>>> read_field({"station": "149180010"}, "station_code")
'149180010'
>>> vertical_crs("PL-EVRF2007-NH")
'EPSG:9651'
"""

from __future__ import annotations

import functools
from collections.abc import Collection, Mapping
from typing import Any

from szkarpawa.schemas import vocabulary

__all__ = ["old_names", "read_field", "unknown_fields", "vertical_crs"]


@functools.cache
def old_names(project: str | None = None) -> Mapping[str, tuple[str, ...]]:
    """Return the names each present field name replaces.

    Parameters
    ----------
    project : str, optional
        A project of the ecosystem (``"Hydrolog"``), whose own fields that changed
        their unit suffix are added to the shared names of DAT-10.1.

    Returns
    -------
    Mapping
        The old names by the present one, the first of them read first.
    """
    document = vocabulary()
    names = {item["name"]: tuple(item["old"]) for item in document["data_fields"]}
    for entry in document["renamed_fields"]:
        if entry["project"] == project:
            for old, new in entry["fields"].items():
                names[new] = (*names.get(new, ()), old)
    return {new: old for new, old in names.items() if old}


def read_field(
    document: Mapping[str, Any],
    name: str,
    default: Any = None,
    *,
    project: str | None = None,
) -> Any:
    """Return a field of a document by its present name, or by an old one.

    Parameters
    ----------
    document : Mapping
        The document, or one object of it.
    name : str
        The present name (``station_code``).
    default : object, optional
        What a document without the field gives, by default ``None``.
    project : str, optional
        The project that writes the document, for its own renamed fields.

    Returns
    -------
    object
        The value under the present name where it stands, also beside an old one.
    """
    for candidate in (name, *old_names(project).get(name, ())):
        if candidate in document:
            return document[candidate]
    return default


def unknown_fields(
    document: Mapping[str, Any],
    known: Collection[str],
    *,
    project: str | None = None,
) -> list[str]:
    """Return the fields of a document its reader does not know (DAT-6.1).

    A reader passes over them; of a file a person wrote it says so with
    ``notify(UnknownField(fields=...))``.

    Parameters
    ----------
    document : Mapping
        The document, or one object of it.
    known : collection of str
        The present names the reader knows; their old names are known with them.
    project : str, optional
        The project that writes the document, for its own renamed fields.

    Returns
    -------
    list of str
        The other names, in the order of the document.
    """
    old = old_names(project)
    names = {*known, *(item for name in known for item in old.get(name, ()))}
    return [str(name) for name in document if name not in names]


@functools.cache
def _systems() -> dict[str, str]:
    return {
        spelling: item["key"]
        for item in vocabulary()["height_systems"]
        for spelling in (item["key"], *item["old"])
    }


def vertical_crs(name: str) -> str:
    """Return the key of a system of heights (DAT-5.2) from the key or an old name.

    Heights are compared or joined only when their keys, and their epochs, are equal.

    Parameters
    ----------
    name : str
        A key (``EPSG:9651``) or a name it replaces (``EVRF2007``).

    Returns
    -------
    str
        The key; a name the vocabulary does not hold as it was given.
    """
    return _systems().get(name, name)
