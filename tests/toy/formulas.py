"""The toy tool's one Tier A formula, a ratio, with its spec (Nogat CMP-2.1).

The constants, ranges and sources are made up for the tests of nogat-core and stand
for no published value. ``toy_ratio`` has an applicability range of its denominator,
so a small denominator gives the notice ``outside_applicability``, and its physical
range of the output, so a zero denominator gives ``calculation_error``.
"""

from __future__ import annotations

from nogat_core import checked_inputs, checked_outputs
from nogat_core.nogat_formulas import (
    FormulaSpec,
    Output,
    Properties,
    Range,
    Scaling,
    Source,
    Tolerance,
    Variable,
)

TOY = Source(
    citation="Toy source of the tests of nogat-core, no published value",
    locator="eq. 1",
)
DATA = Source(citation="Toy data of the tests of nogat-core", locator="table 1")

RATIO = FormulaSpec(
    name="toy_ratio",
    title="Ratio of two numbers (toy)",
    function="tests.toy.formulas.ratio",
    family="empirical",
    equation="q = n / d",
    latex=r"q = n / d",
    variables=(
        Variable(
            name="numerator",
            symbol="n",
            unit="-",
            physical=Range(low=0.0, test_high=1e9, test_reason="a large number"),
            applicability="unstated",
            typical=Range(low=0.0, high=1000.0, source=DATA),
        ),
        Variable(
            name="denominator",
            symbol="d",
            unit="-",
            physical=Range(low=0.0, test_high=1e9, test_reason="a large number"),
            applicability=Range(low=0.5, high=100.0, source=TOY),
            typical=Range(low=0.5, high=1000.0, source=DATA),
        ),
    ),
    outputs=(Output(name="ratio", unit="-", symbol="q", physical=Range(low=0.0)),),
    sources=(TOY,),
    validation="none",
    formula_version=3,
    status="unreferenced",
    properties=Properties(
        units="homogeneous",
        scalings=(
            Scaling(
                name="both",
                inputs={"numerator": 1, "denominator": 1},
                outputs={"ratio": 0},
                tolerance=Tolerance(rel=1e-12, reason="one division"),
            ),
        ),
    ),
    no_traps_reason="a toy formula of the tests",
)
"""The spec of :func:`ratio`; its ``formula_version`` 3 shows in the envelope."""

SPECS = (RATIO,)


def ratio(numerator: float, denominator: float) -> float:
    """Return the ratio of two numbers, spec ``toy_ratio``.

    Parameters
    ----------
    numerator, denominator : float
        The numbers [-].

    Returns
    -------
    float
        Their ratio [-].
    """
    x = checked_inputs(RATIO, numerator=numerator, denominator=denominator)
    with_zero = x.real("denominator") == 0.0
    value = float("inf") if with_zero else x.real("numerator") / x.real("denominator")
    return checked_outputs(RATIO, {"ratio": value}).real("ratio")
