"""The toy's program: ``python -m tests.toy <group> <verb> ...`` from the repository.

A tool's console script does the same with its own declaration (``hydrolog =
"hydrolog.cli:main"``); the tests that run the program as a process use this one.
"""

import sys

from nogat_core.cli import main
from tests.toy import TOOL

sys.exit(main(TOOL))
