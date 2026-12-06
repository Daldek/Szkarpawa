"""The examples in the docstrings run: every module of nogat-core.

``pytest tests`` does not collect the docstrings of ``src/``; this test runs the
examples of every module of the package (the server and MCP extras are installed in
development). A module with examples that are not skipped must run some, and none may
fail.

Ported from Hydrolog's ``tests/contract/test_doctests.py``, whose list of modules was
curated; here every module is run.
"""

import doctest
import importlib
import pkgutil

import pytest

import nogat_core

MODULES = ("nogat_core",) + tuple(
    module.name for module in pkgutil.walk_packages(nogat_core.__path__, "nogat_core.")
)


def test_the_modules_are_found():
    assert {"nogat_core.tool", "nogat_core.guide", "nogat_core.catalog.lines"} <= set(
        MODULES
    )


@pytest.mark.parametrize("name", MODULES)
def test_the_examples_of_the_module_run(name):
    module = importlib.import_module(name)
    runnable = sum(
        not example.options.get(doctest.SKIP, False)
        for test in doctest.DocTestFinder().find(module, name)
        for example in test.examples
    )

    found = doctest.testmod(module, optionflags=doctest.ELLIPSIS, verbose=False)

    assert found.failed == 0
    # Python 3.13 counts the examples marked +SKIP as attempted (and reports them as
    # ``skipped``); 3.12 does not. Only the examples that ran count.
    assert (found.attempted - getattr(found, "skipped", 0) > 0) == (runnable > 0)
