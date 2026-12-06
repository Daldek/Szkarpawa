"""A tool's side of Nogat's computation standard: errors, notices and versions.

Every Tier A formula of a tool is declared once, by a ``FormulaSpec`` of Nogat's
reference module :mod:`nogat_core.nogat_formulas` next to its function (Nogat
CMP-2.1), and leaves its checks to that module (CMP-3.5) through the two calls of this
one::

    x = checked_inputs(KIRPICH, length_km=length_km, slope_m_per_m=slope_m_per_m)
    tc = ...  # the equation, with the constants of the spec
    return checked_outputs(KIRPICH, {"tc_min": tc}).real("tc_min")

:func:`checked_inputs` runs ``validate`` with :data:`ERRORS`, which turns a refusal
into :class:`~nogat_core.InvalidParameterError` (code ``validation_error``,
``details.reason`` of the standard: ``outside_physical_range``,
``precondition_failed``, ``invalid_type``, ``invalid_shape`` or ``invalid_choice``,
``details.option`` the input it names, for a precondition the input that
:func:`constraint_option` declares), and issues each notice as a warning. The
standard's notice ``outside_applicability`` (CMP-3.3) is the warning
:class:`~nogat_core.OutsideApplicability`, whose ``method`` is the name of the spec:
for an input outside its applicability range ``parameter`` is the input; for a
violated applicability constraint it is the quantity the constraint bounds, which the
formula module declares beside its spec with :func:`constraint_range`, with the
constraint's name, text and source. A formula with the status ``unreferenced`` gives
on every result the notice ``unreferenced_formula`` (CMP-5.1) at level ``info``,
:class:`~nogat_core.UnreferencedFormula`. :func:`checked_outputs` runs
``check_outputs`` (:class:`~nogat_core.CalculationError`, code ``calculation_error``,
for a result a formula must not return, CMP-3.4) and records the spec's
``formula_version`` (:mod:`nogat_core._formula_versions`, CMP-2.8).

:func:`specs` gathers the specs of a tool's formula modules (each lists them in
``SPECS``, and its Tier B formulas in ``TIER_B``; the :class:`~nogat_core.Tool` names
the modules in ``formula_modules``), from which the tool writes ``docs/FORMULAS.md``
and the cards ``formulas/<name>.toml`` (CMP-2.6).
"""

from __future__ import annotations

import importlib
import warnings
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Final, cast

from nogat_core._formula_versions import record
from nogat_core._warnings import UnreferencedFormula, warn_outside_applicability
from nogat_core.exceptions import CalculationError, InvalidParameterError
from nogat_core.nogat_formulas import (
    FormulaSpec,
    Notice,
    TierBSpec,
    Values,
    check_outputs,
    validate,
)

__all__ = [
    "ERRORS",
    "ConstraintRange",
    "FormulaErrors",
    "checked_inputs",
    "checked_outputs",
    "constraint_option",
    "constraint_options",
    "constraint_range",
    "constraint_ranges",
    "specs",
    "tier_b",
]

_CONSTRAINT_OPTIONS: dict[tuple[str, str], str] = {}
"""The input a refusing constraint is about, by spec and constraint."""


def constraint_option(spec: FormulaSpec, constraint: str, option: str) -> None:
    """Declare the input that a refusing constraint of a spec is about.

    The refusal of a precondition or of a physical constraint between inputs then
    names the input in ``details.option``, as the refusal of an input does, so that a
    command can name its option. A formula module declares it beside the spec, once.

    Parameters
    ----------
    spec : FormulaSpec
        The formula's spec.
    constraint : str
        The name of its precondition or physical constraint.
    option : str
        The input (and option) the constraint is about.

    Raises
    ------
    ValueError
        If the spec has no such constraint (an applicability constraint gives a
        notice, never a refusal), or its input was declared before.
    """
    found = [c for c in spec.constraints if c.name == constraint]
    if not found or found[0].cls == "applicability":
        raise ValueError(f"{spec.name} has no refusing constraint {constraint!r}")
    key = (spec.name, constraint)
    if key in _CONSTRAINT_OPTIONS:
        raise ValueError(f"{spec.name}.{constraint}: its input is declared already")
    _CONSTRAINT_OPTIONS[key] = option


def constraint_options() -> Mapping[tuple[str, str], str]:
    """Return the declared inputs of preconditions by (spec, constraint).

    Returns
    -------
    Mapping
        A copy of the declarations of the imported formula modules.
    """
    return dict(_CONSTRAINT_OPTIONS)


class FormulaErrors:
    """The exceptions of the standard's refusals and failed results (ERR-1).

    The ``errors`` that :func:`checked_inputs` and :func:`checked_outputs` give the
    reference module: a refusal is an :class:`~nogat_core.InvalidParameterError` whose
    ``option`` is the input, a result the formula must not return a
    :class:`~nogat_core.CalculationError`.
    """

    def validation(self, message: str, details: dict[str, object]) -> Exception:
        """Return an ``InvalidParameterError`` whose ``option`` is the input."""
        variable = details.get("variable")
        if not isinstance(variable, str):
            subject = (details.get("formula"), details.get("constraint"))
            variable = _CONSTRAINT_OPTIONS.get(cast("tuple[str, str]", subject))
        named = {"option": variable} if isinstance(variable, str) else {}
        return InvalidParameterError(message, details={**details, **named})

    def calculation(self, message: str, details: dict[str, object]) -> Exception:
        """Return a ``CalculationError``."""
        return CalculationError(message, details=details)


ERRORS: Final = FormulaErrors()
"""The :class:`~nogat_core.nogat_formulas.Errors` of every tool (ERR-1)."""


@dataclass(frozen=True, kw_only=True)
class ConstraintRange:
    """The range an applicability constraint of a formula puts on a quantity.

    A violated applicability constraint (CMP-3.3) is issued as the notice
    ``outside_applicability`` of that quantity, as an input outside its range is.

    Attributes
    ----------
    formula, constraint : str
        The spec's name and the name of its applicability constraint.
    parameter : str
        The quantity the constraint bounds, as the notice names it (``gaugings``).
    value : callable
        Its value from the checked inputs.
    minimum, maximum : float or None
        Its range, bounds included; ``None`` for an end without a bound.
    """

    formula: str
    constraint: str
    parameter: str
    value: Callable[[Values], float]
    minimum: float | None = None
    maximum: float | None = None


_CONSTRAINT_RANGES: dict[tuple[str, str], ConstraintRange] = {}


def constraint_range(
    spec: FormulaSpec,
    constraint: str,
    *,
    parameter: str,
    value: Callable[[Values], float],
    minimum: float | None = None,
    maximum: float | None = None,
) -> ConstraintRange:
    """Declare the range an applicability constraint of a spec puts on a quantity.

    A formula module declares it beside the spec, once; :func:`checked_inputs` names
    the quantity, its value and its range in the notice of the violated constraint.

    Parameters
    ----------
    spec : FormulaSpec
        The formula's spec.
    constraint : str
        The name of its applicability constraint.
    parameter : str
        The quantity the constraint bounds.
    value : callable
        Its value from the checked inputs.
    minimum, maximum : float or None, optional
        Its range, bounds included; at least one is given.

    Returns
    -------
    ConstraintRange
        The declaration, registered for :func:`checked_inputs`.

    Raises
    ------
    ValueError
        If the spec has no applicability constraint of that name, no bound is given,
        or the range was declared before.
    """
    found = [c for c in spec.constraints if c.name == constraint]
    if not found or found[0].cls != "applicability":
        raise ValueError(f"{spec.name} has no applicability constraint {constraint!r}")
    if minimum is None and maximum is None:
        raise ValueError(f"{spec.name}.{constraint}: give minimum, maximum or both")
    key = (spec.name, constraint)
    if key in _CONSTRAINT_RANGES:
        raise ValueError(f"{spec.name}.{constraint}: its range is declared already")
    declared = ConstraintRange(
        formula=spec.name,
        constraint=constraint,
        parameter=parameter,
        value=value,
        minimum=minimum,
        maximum=maximum,
    )
    _CONSTRAINT_RANGES[key] = declared
    return declared


def constraint_ranges() -> Mapping[tuple[str, str], ConstraintRange]:
    """Return the declared ranges of applicability constraints by (spec, constraint).

    Returns
    -------
    Mapping
        A copy of the declarations of the imported formula modules.
    """
    return dict(_CONSTRAINT_RANGES)


def _bound(bounds: Mapping[str, object], end: str) -> float | None:
    """Return an inclusive end of a range's details; ``None`` where it has none."""
    number = bounds.get(end)
    if number is None:
        return None
    if not bounds.get(f"{end}_inclusive"):
        raise TypeError(f"the {end} end {number} of an applicability range is open")
    return cast("float", number)


def _issue(spec: FormulaSpec, notice: Notice, values: Values) -> None:
    """Warn of a notice of ``validate`` as a warning, for the formula's caller.

    Raises
    ------
    TypeError
        For a notice without a warning: an applicability range with an open finite
        end, or a violated applicability constraint whose range is not declared
        (:func:`constraint_range`).
    """
    details = notice.details
    if notice.code == "unreferenced_formula":
        warnings.warn(
            UnreferencedFormula(
                formula=spec.name,
                title=spec.title,
                formula_version=spec.formula_version,
            ),
            stacklevel=4,
        )
        return
    variable = details.get("variable")
    if notice.code == "outside_applicability" and isinstance(variable, str):
        bounds = details.get("range")
        if not isinstance(bounds, Mapping):
            raise TypeError(f"{spec.name}: {variable} has no applicability range")
        warn_outside_applicability(
            spec.name,
            variable,
            cast("float", details["value"]),
            _bound(bounds, "low"),
            _bound(bounds, "high"),
            stacklevel=4,
        )
        return
    constraint = details.get("constraint")
    declared = (
        _CONSTRAINT_RANGES.get((spec.name, constraint))
        if notice.code == "outside_applicability" and isinstance(constraint, str)
        else None
    )
    if declared is None:
        raise TypeError(f"{spec.name}: no warning for {details}")
    warn_outside_applicability(
        spec.name,
        declared.parameter,
        declared.value(values),
        declared.minimum,
        declared.maximum,
        constraint=declared.constraint,
        condition=cast("str", details["text"]),
        source=cast("str", details["source"]),
        stacklevel=4,
    )


def checked_inputs(spec: FormulaSpec, /, **inputs: object) -> Values:
    """Check the inputs of a formula and warn of each notice (CMP-3.1 to CMP-3.3).

    Parameters
    ----------
    spec : FormulaSpec
        The formula's spec.
    **inputs : object
        Every input of the spec, as the function received it.

    Returns
    -------
    Values
        The checked inputs: ``float``, ``int``, ``str`` or new ``float64`` arrays.

    Raises
    ------
    InvalidParameterError
        If an input is refused (``details.reason`` of the standard).

    Warns
    -----
    OutsideApplicability
        For each input outside its applicability range and each violated
        applicability constraint, in the order of the spec (``method`` the spec's
        name, ``parameter`` the input or the quantity the constraint bounds).
    UnreferencedFormula
        On every result of a formula with the status ``unreferenced`` (CMP-5.1).
    """
    values, notices = validate(spec, inputs, errors=ERRORS)
    for notice in notices:
        _issue(spec, notice, values)
    return values


def checked_outputs(
    spec: FormulaSpec,
    outputs: Mapping[str, object],
    inputs: Mapping[str, object] | None = None,
) -> Values:
    """Check the outputs of a formula and record its version (CMP-3.4, CMP-2.8).

    Parameters
    ----------
    spec : FormulaSpec
        The formula's spec.
    outputs : Mapping
        Every output of the spec by name.
    inputs : Mapping, optional
        The checked inputs, needed for an output that copies the gaps of an input.

    Returns
    -------
    Values
        The checked outputs; a value within its boundary tolerance of a bound is
        set to the bound.

    Raises
    ------
    CalculationError
        If an output is not finite or lies beyond its physical range.
    """
    checked = check_outputs(spec, outputs, inputs=inputs, errors=ERRORS)
    record(spec.name, spec.formula_version)
    return checked


def specs(modules: Iterable[str]) -> tuple[FormulaSpec, ...]:
    """Return the spec of every Tier A formula of ``modules``, module by module.

    Parameters
    ----------
    modules : iterable of str
        The formula modules of a tool (``Tool.formula_modules``), each with ``SPECS``.

    Returns
    -------
    tuple of FormulaSpec
        In the order of ``modules`` and of each module's ``SPECS``.
    """
    found: list[FormulaSpec] = []
    for name in modules:
        found += cast("tuple[FormulaSpec, ...]", importlib.import_module(name).SPECS)
    return tuple(found)


def tier_b(modules: Iterable[str]) -> tuple[TierBSpec, ...]:
    """Return the Tier B formulas of ``modules``, module by module (CMP-2.2).

    Parameters
    ----------
    modules : iterable of str
        The formula modules of a tool; a module without ``TIER_B`` has none.

    Returns
    -------
    tuple of TierBSpec
        In the order of ``modules``.
    """
    found: list[TierBSpec] = []
    for name in modules:
        module = importlib.import_module(name)
        found += cast("tuple[TierBSpec, ...]", getattr(module, "TIER_B", ()))
    return tuple(found)
