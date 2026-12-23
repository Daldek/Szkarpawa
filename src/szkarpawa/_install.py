"""The command that installs an extra of Szkarpawa, exact to the tag (Nogat REL-5.1).

Szkarpawa is installed from the release tags of its Git repository: a bare name would
ask PyPI, where the project is not.
"""

from __future__ import annotations

from typing import Final

from szkarpawa import __version__

__all__ = ["install_command"]

_REPOSITORY: Final = "https://github.com/Daldek/Szkarpawa.git"


def install_command(extra: str) -> str:
    """Return the ``pip install`` line of an ``extra`` at the version that runs."""
    return f'pip install "szkarpawa[{extra}] @ git+{_REPOSITORY}@v{__version__}"'
