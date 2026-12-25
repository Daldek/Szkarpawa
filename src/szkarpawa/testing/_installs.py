"""The install commands of a repository, for its contract tests (Nogat REL-5.1).

No project of the ecosystem is on PyPI under its own name, so a command or a requirement
with a bare name does not install it, and one without a tag or a commit installs another
program from day to day. :func:`install_problems` reads every install command of the
sources, the documents, the agent guides, ``interface/`` and the metadata; the CHANGELOG
and the decision records keep what they said when they were written.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Final

__all__ = ["documents", "inexact_commands", "install_problems"]

_PROJECTS: Final = (
    "archiwista|goniec|hydraulik|hydrograf|hydrolog|kartograf|koga|latarnik|meteorolog"
    "|nogat|obserwator|oceanolog|retman|statystyk|szkarpawa|tuga"
)
_HISTORY: Final = (
    "CHANGELOG.md",
    "docs/CHANGELOG.md",
    "docs/DECISIONS.md",
    "docs/decisions/",
)
_SUFFIXES: Final = frozenset(
    {".html", ".js", ".json", ".md", ".mjs", ".py", ".sh", ".toml", ".txt"}
)
_GUIDES: Final = ("README.md", "docs/USAGE.md")
"""The documents that say how to install the project."""

_BARE: Final = re.compile(
    r"(?:pip3? install|uv add|uv tool install|uvx|pipx (?:install|run)|--from|--with)"
    r"(?:\s+--?[a-z][\w-]*(?:[ =]\d[\d.]*)?)*"
    rf"[\s\"'`,\\]+(?:{_PROJECTS})(?:\[[^\]]*\])?(?![\w.\[-])(?!\s*@)"
)
"""A command, its options (``--python 3.12``), then a project without an address."""
_LOOSE: Final = re.compile(
    r"git\+https://github\.com/Daldek/\w+(?:\.git)?(?![\w.])"
    r"(?!@(?:v\d+\.\d+\.\d+|[0-9a-f]{40}|v?[<{]))"
)
"""The repository of a project without a tag, a commit or a placeholder for one."""
_COMMIT: Final = re.compile(r"[0-9a-f]{40}")
_JOINED: Final = re.compile(r"[\"']\s*\n\s*f?[\"']")
"""Two literals of Python that make one text."""
_RELEASE: Final = re.compile(r"\d+\.\d+\.\d+")
_RELEASED: Final = re.compile(r"^## \[(\d+\.\d+\.\d+)\] - \d{4}-", re.MULTILINE)
"""The heading of a release in a CHANGELOG, which has its date."""


def inexact_commands(text: str) -> list[str]:
    """Return the install commands of ``text`` that do not name one exact version."""
    text = _JOINED.sub("", text)
    return [
        text[match.start() : match.end() + 40].split("\n")[0]
        for pattern in (_BARE, _LOOSE)
        for match in pattern.finditer(text)
    ]


def documents(root: Path) -> Iterator[tuple[str, str]]:
    """Yield the path and the text of every file but the history of the repository."""
    found = [path for path in root.iterdir() if path.suffix in {".md", ".txt"}]
    for folder in ("src", "docs", "interface"):
        found += (root / folder).rglob("*")
    for path in sorted(found):
        name = path.relative_to(root).as_posix()
        if path.suffix in _SUFFIXES and not name.startswith(_HISTORY):
            yield name, path.read_text(encoding="utf-8")


def _requirements(root: Path) -> list[str]:
    """Return the published requirements: the dependencies and the extras."""
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    project = tomllib.loads(text)["project"]
    extras = project.get("optional-dependencies", {}).values()
    return [*project.get("dependencies", []), *(r for extra in extras for r in extra)]


def _last_release(root: Path) -> str | None:
    """Return the last release of the CHANGELOG, None before the first."""
    for name in ("CHANGELOG.md", "docs/CHANGELOG.md"):
        if (root / name).is_file():
            found = _RELEASED.search((root / name).read_text(encoding="utf-8"))
            return None if found is None else found[1]
    return None


def install_problems(root: Path, project: str, version: str) -> Iterator[str]:
    """Yield what is inexact or old in the install commands of a repository.

    Parameters
    ----------
    root : Path
        The repository.
    project : str
        The name of its Git repository (``"Statystyk"``).
    version : str
        The version that runs. The commands of a release name its tag; those of a
        development version, which has none, the tag of the last release of the
        CHANGELOG or a commit.

    Yields
    ------
    str
        One problem: the file and the command, the reference or the requirement.
    """
    address = re.compile(rf"/Daldek/{project}(?:\.git)?@(v?[^\s\"'`\\]+)")
    release = version if _RELEASE.fullmatch(version) else _last_release(root)
    tag = None if release is None else f"v{release}"
    exact = release == version
    wanted = tag if exact else "a commit" if tag is None else f"{tag} or a commit"
    named = set()
    for name, text in documents(root):
        for command in inexact_commands(text):
            yield f"{name}: {command}"
        for reference in address.findall(text):
            named.add(name)
            commit = not exact and _COMMIT.fullmatch(reference)
            if not (reference == tag or commit or re.match(r"v?[<{]", reference)):
                yield f"{name}: installs {project} at {reference}, not at {wanted}"
    for name in _GUIDES:
        if name not in named:
            yield f"{name}: no command that installs {project}"
    others = re.compile(rf"(?!{project.lower()}\b)(?:{_PROJECTS})\b")
    for requirement in _requirements(root):
        if others.match(requirement) and (
            " @ git+" not in requirement or inexact_commands(requirement)
        ):
            yield f"pyproject.toml: {requirement}"
