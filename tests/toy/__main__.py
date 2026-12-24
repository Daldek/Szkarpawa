"""The toy's program: ``python -m tests.toy <group> <verb> ...`` from the repository.

A tool's console script does the same with its own declaration (``hydrolog =
"hydrolog.cli:main"``); the tests that run the program as a process use this one.
"""

import sys

from szkarpawa.cli import main
from tests.toy import TOOL


def run() -> int:
    """Run the toy's command line, as a tool's console script does."""
    return main(TOOL)


if __name__ == "__main__":
    sys.exit(run())
