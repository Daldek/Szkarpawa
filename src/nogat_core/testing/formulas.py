"""Nogat's generated tests of a formula, for a tool on nogat-core (Nogat CMP-6).

Nogat's reference module (:mod:`nogat_core.nogat_formulas`) generates the tests of a
formula from its spec: ``range_cases`` and ``type_cases`` with ``run_case``,
``assert_limits``, ``assert_property_contract`` and ``assert_properties``. It reads the
notice ``outside_applicability`` with ``details.variable`` or, for a violated
applicability constraint, ``details.constraint``. The framework warns with
:class:`~nogat_core.OutsideApplicability`, whose ``parameter`` names the input:
:func:`as_standard` gives those assertions the formula with each such warning read as
the standard's notice, and nothing else changed. :data:`ERRORS` maps the standard's
refusals to the framework's exceptions. From Hydrolog's
``tests/unit/_formula_checks.py`` (``2199720``).

Use from a tool's tests::

    from nogat_core.nogat_formulas import range_cases, run_case
    from nogat_core.testing.formulas import ERRORS, as_standard

    @pytest.mark.parametrize("case", range_cases(KIRPICH))
    def test_kirpich_ranges(case):
        run_case(KIRPICH, as_standard(kirpich), case, ERRORS)
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Mapping

from nogat_core._formulas import ERRORS
from nogat_core._warnings import OutsideApplicability

__all__ = ["ERRORS", "as_standard"]


class _Applicability(UserWarning):
    """The notice ``outside_applicability`` as the reference module reads a warning."""

    code = "outside_applicability"

    def __init__(self, details: Mapping[str, object]) -> None:
        super().__init__(f"outside_applicability: {dict(details)}")
        self.details = dict(details)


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
        :class:`~nogat_core.OutsideApplicability` of the call as
        ``outside_applicability`` whose ``variable`` is the warning's ``parameter``,
        or whose ``constraint`` is the warning's for a violated constraint, and every
        other warning as it was.

    Examples
    --------
    >>> import warnings
    >>> from nogat_core import OutsideApplicability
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
