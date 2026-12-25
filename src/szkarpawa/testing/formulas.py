"""Nogat's generated tests of a formula, for a tool on Szkarpawa (Nogat CMP-6).

Nogat's reference module (:mod:`szkarpawa.nogat_formulas`) generates the tests of a
formula from its spec: ``range_cases`` and ``type_cases`` with ``run_case``,
``assert_limits``, ``assert_property_contract`` and ``assert_properties``. It reads the
notice ``outside_applicability`` with ``details.variable`` or, for a violated
applicability constraint, ``details.constraint``. The framework warns with
:class:`~szkarpawa.OutsideApplicability`, whose ``parameter`` names the input:
:func:`as_standard` gives those assertions the formula with each such warning read as
the standard's notice, and nothing else changed. :data:`ERRORS` maps the standard's
refusals to the framework's exceptions. From Hydrolog's
``tests/unit/_formula_checks.py`` (``2199720``).

The standard's ``strategies`` draw any float of a physical range: a time step of
1e-250 minutes, or two durations that differ in their last binary digit. No table and
no person gives such inputs, and floating-point arithmetic keeps no declared property
on them. :func:`strategies` draws the same inputs as numbers one can measure
(:func:`realistic`). The bounds themselves stay tested, by ``range_cases``.

Use from a tool's tests::

    from szkarpawa.nogat_formulas import assert_properties, range_cases, run_case
    from szkarpawa.testing.formulas import ERRORS, as_standard, strategies

    @pytest.mark.parametrize("case", range_cases(KIRPICH))
    def test_kirpich_ranges(case):
        run_case(KIRPICH, as_standard(kirpich), case, ERRORS)

    @given(inputs=strategies(KIRPICH))
    def test_kirpich_properties(inputs):
        assert_properties(KIRPICH, as_standard(kirpich), inputs, ERRORS)
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Callable, Mapping
from functools import partial
from typing import TYPE_CHECKING, Final, cast

import numpy as np

from szkarpawa import nogat_formulas
from szkarpawa._formulas import ERRORS
from szkarpawa._warnings import OutsideApplicability
from szkarpawa.nogat_formulas import FormulaSpec, Range, Variable

if TYPE_CHECKING:
    from hypothesis.strategies import SearchStrategy

__all__ = ["ERRORS", "as_standard", "realistic", "strategies"]

_DIGITS: Final = 6
"""Significant digits of a drawn number. NumPy prints eight, so a counterexample is
printed as it is."""
_FLOOR: Final = 1e-6
"""The smallest magnitude of a drawn number, as a share of the largest of the
variable's typical range."""


class _Applicability(UserWarning):
    """The notice ``outside_applicability`` as the reference module reads a warning."""

    code = "outside_applicability"

    def __init__(self, details: Mapping[str, object]) -> None:
        super().__init__(f"outside_applicability: {dict(details)}")
        self.details = dict(details)


def realistic(spec: FormulaSpec, inputs: Mapping[str, object]) -> dict[str, object]:
    """Return drawn inputs as numbers one can measure.

    Parameters
    ----------
    spec : FormulaSpec
        The spec of the formula.
    inputs : mapping
        Values of its inputs.

    Returns
    -------
    dict
        The inputs with each real number, and each element of an array of them, at 6
        significant digits. A magnitude below a millionth of the largest of the
        variable's typical range becomes zero, or that millionth where the physical
        range has no zero. A number that would leave the physical range, NaN and an
        input of another kind stay as they are.
    """
    return {
        name: _realistic(spec.variable(name), value) for name, value in inputs.items()
    }


def _realistic(variable: Variable, value: object) -> object:
    if variable.kind not in ("real", "real_array"):
        return value
    physical = cast("Range", variable.physical)
    typical = cast("Range", variable.typical)
    floor = _FLOOR * max(abs(typical.low), abs(typical.high))

    def one(number: float) -> float:
        if not math.isfinite(number):
            return number
        near = float(f"{number:.{_DIGITS}g}")
        if abs(near) < floor:
            near = 0.0 if physical.contains(0.0) else floor
        return near if physical.contains(near) else number

    if variable.kind == "real":
        return one(cast("float", value))
    array = np.asarray(value, dtype=np.float64)
    drawn = [one(number) for number in array.ravel().tolist()]
    return np.array(drawn, dtype=np.float64).reshape(array.shape)


def strategies(spec: FormulaSpec) -> SearchStrategy[dict[str, object]]:
    """Return a Hypothesis strategy of a spec's inputs that one can measure.

    Parameters
    ----------
    spec : FormulaSpec
        The spec of a formula.

    Returns
    -------
    SearchStrategy
        The draws of the standard's ``strategies`` (CMP-6.5), each through
        :func:`realistic`.
    """
    return nogat_formulas.strategies(spec).map(partial(realistic, spec))


def as_standard(function: Callable[..., object]) -> Callable[..., object]:
    """Return ``function`` with its ``outside_applicability`` read as the standard's.

    Parameters
    ----------
    function : callable
        A formula with a spec.

    Returns
    -------
    callable
        Takes the same keyword arguments and returns the same result; it issues each
        :class:`~szkarpawa.OutsideApplicability` of the call as
        ``outside_applicability`` whose ``variable`` is the warning's ``parameter``,
        or whose ``constraint`` is the warning's for a violated constraint, and every
        other warning as it was.

    Examples
    --------
    >>> import warnings
    >>> from szkarpawa import OutsideApplicability
    >>> def formula(*, x):
    ...     warnings.warn(OutsideApplicability(
    ...         method="f", parameter="x", field="x", value=x, minimum=0.0,
    ...         maximum=1.0, constraint=None, condition=None, source=None))
    ...     return x
    >>> with warnings.catch_warnings(record=True) as caught:
    ...     warnings.simplefilter("always")
    ...     as_standard(formula)(x=2.0)
    2.0
    >>> caught[0].message.code, caught[0].message.details["variable"]
    ('outside_applicability', 'x')
    """

    def call(**inputs: object) -> object:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = function(**inputs)
        for item in caught:
            message = item.message
            if isinstance(message, OutsideApplicability) and message.details:
                details = dict(message.details)
                if details.get("constraint") is None:
                    details = {"variable": details["parameter"], **details}
                warnings.warn(_Applicability(details), stacklevel=2)
            else:
                warnings.warn_explicit(
                    message, item.category, item.filename, item.lineno
                )
        return result

    call.__qualname__ = getattr(function, "__qualname__", "call")
    return call
