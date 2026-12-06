"""Test helpers that every tool on nogat-core shares.

:mod:`nogat_core.testing.corpus` keeps a tool's reference corpus, which guards the
``computation_version`` of each command (Nogat CMP-2.9): a changed result under an
unchanged version fails the tool's gate and names the command.
:mod:`nogat_core.testing.formulas` runs Nogat's generated tests of a formula on a
tool's function (Nogat CMP-6).
"""
