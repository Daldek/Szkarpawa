"""The computation versions that a repository's documents state (Nogat CMP-2.9).

A command's ``computation_version`` rises with its result, and a number in a text stays:
whoever compares it with a stored result then keeps what has to be computed again. So
the documents name no number and point to ``<tool> commands schema``, which is never out
of date. :func:`stated_versions` finds the numbers; the CHANGELOG and the decision
records, which say what was true when they were written, are not read.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Final

from szkarpawa.testing._installs import documents

__all__ = ["stated_versions"]

_TEXTS: Final = (".md", ".txt")
_FENCED: Final = re.compile(r"^ *(`{3,}|~{3,}).*?^ *\1`*~* *$", re.M | re.S)
"""A block of code: an example envelope holds the version it had when it was printed."""
_NAMED: Final = re.compile(r"computation[_ ]versions?\b", re.I)
_STATED: Final = re.compile(
    r"`?computation[_ ]versions?`?s?(?:\s+(?:is|are|of|to))?\s+\d+\b(?!\.\d)"
    r"|(?<![\w.-])\d{1,3}\s+for\b",
    re.I,
)
"""„`computation_version` 3”, and in the same paragraph „4 for `series trend`”."""


def stated_versions(root: Path) -> Iterator[str]:
    """Yield each number that a document of a repository gives as a computation version.

    Parameters
    ----------
    root : Path
        The repository.

    Yields
    ------
    str
        The file and the words with the number.
    """
    for name, text in documents(root):
        if not name.endswith(_TEXTS):
            continue
        for paragraph in re.split(r"\n\s*\n", _FENCED.sub("", text)):
            if _NAMED.search(paragraph):
                for match in _STATED.finditer(paragraph):
                    yield f"{name}: {' '.join(match[0].split())}"
