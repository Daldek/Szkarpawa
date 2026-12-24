"""Test helpers that every tool on Szkarpawa shares.

:mod:`szkarpawa.testing.corpus` keeps a tool's reference corpus, which guards the
``computation_version`` of each command (Nogat CMP-2.9): a changed result under an
unchanged version fails the tool's gate and names the command.
:mod:`szkarpawa.testing.formulas` runs Nogat's generated tests of a formula on a
tool's function (Nogat CMP-6). :mod:`szkarpawa.testing.interface` writes a tool's
``interface/`` snapshot (Nogat AGI-4.5) and checks in its gate that it is fresh.
:mod:`szkarpawa.testing.contract` is the contract suite a tool runs on itself: its
errors on the command line, its MCP and REST servers against its catalog, its library.
:mod:`szkarpawa.testing.schemas` lets a tool's schemas take the old and the present
name of a field that is being renamed (Nogat AGI-4.1).
"""
