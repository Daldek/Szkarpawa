"""Typical ranges of formulas and models, each with its source (a tool's table).

A typical range is the range of the data a formula was derived from, or the range its
literature recommends: the applicability range of Nogat's computation standard
(CMP-1.4, CMP-1.5). Outside it the formula still computes and the tool warns
(:class:`~nogat_core.OutsideApplicability`, notice ``outside_applicability``) with the
bounds of its table. The catalog serves the table in the ``typical_ranges`` of the
commands that check it (:class:`~nogat_core.RangeCheck`), in the document of one
command (``commands schema --command``), so a client, a GUI or an agent shows the same
numbers and sources instead of keeping its own.

A range without a published source may be kept as to be verified (``verified``
false); a value outside it gives the notice ``outside_unverified_range``
(:class:`~nogat_core.OutsideUnverifiedRange`).

A tool declares its table as a tuple of :class:`TypicalRange` in its
:class:`~nogat_core.Tool` (``ranges``); :class:`RangeTable` looks them up.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Final

from nogat_core._warnings import warn_outside_applicability

__all__ = ["RangeTable", "TypicalRange"]


@dataclass(frozen=True)
class TypicalRange:
    """The typical range of one parameter of a formula or a model.

    Attributes
    ----------
    method : str
        The formula or the model, as ``details.method`` of its notices names it.
    parameter : str
        The argument of the formula, as ``details.parameter`` names it.
    minimum, maximum : float or None
        The bounds, included, in the unit of the parameter; ``None`` is no bound.
        With ``relative_to`` they are shares of that quantity.
    unit : str
        Unit of the parameter (``km2``, ``km``, ``m/m``, ``min``, ``years``, ``-``).
    source : str
        Where the range comes from (English).
    source_pl : str
        The same in Polish.
    relative_to : str or None
        The result field the bounds are shares of, else ``None``.
    notice : str
        Code of the notice a value outside the range gives: ``outside_applicability``,
        ``outside_unverified_range`` for a range to be verified, or another code of the
        tool's registry.
    verified : bool
        Whether the range has a published source; one without is kept only to be
        verified, and its notice is ``outside_unverified_range``.
    """

    method: str
    parameter: str
    minimum: float | None
    maximum: float | None
    unit: str
    source: str
    source_pl: str
    relative_to: str | None = None
    notice: str = "outside_applicability"
    verified: bool = True

    def __post_init__(self) -> None:
        """Refuse a range whose notice does not say whether it is verified.

        Raises
        ------
        ValueError
            If a range to be verified has another notice than
            ``outside_unverified_range``, or a verified one has that notice.
        """
        if self.verified == (self.notice == "outside_unverified_range"):
            raise ValueError(
                f"{self.method}.{self.parameter}: a range is outside_unverified_range "
                "if and only if it is not verified"
            )

    def check(self, value: float, *, scale: float = 1.0, stacklevel: int = 2) -> None:
        """Warn (:class:`~nogat_core.OutsideApplicability`) outside the range.

        A range to be verified warns with the subclass
        :class:`~nogat_core.OutsideUnverifiedRange`.

        Parameters
        ----------
        value : float
            The value of the parameter.
        scale : float, optional
            The quantity ``relative_to`` names: the bounds are multiplied by it.
        stacklevel : int, optional
            As in ``warnings.warn``, counted from the caller of this method.

        Raises
        ------
        TypeError
            If the range lacks a bound, or its notice is neither
            ``outside_applicability`` nor ``outside_unverified_range``.
        """
        if (
            self.notice not in _RANGE_NOTICES
            or self.minimum is None
            or self.maximum is None
        ):
            raise TypeError(f"{self.method}.{self.parameter} is not a two-sided range")
        warn_outside_applicability(
            self.method,
            self.parameter,
            value,
            self.minimum * scale,
            self.maximum * scale,
            verified=self.verified,
            stacklevel=stacklevel + 1,
        )


_RANGE_NOTICES: Final = ("outside_applicability", "outside_unverified_range")
"""The notices of a value outside a two-sided range."""


class RangeTable(Mapping[tuple[str, str], TypicalRange]):
    """A tool's table of typical ranges, read by ``(method, parameter)``.

    Parameters
    ----------
    ranges : iterable of TypicalRange
        The table, in its order; each ``(method, parameter)`` once.

    Raises
    ------
    ValueError
        If a ``(method, parameter)`` appears twice.

    Examples
    --------
    >>> table = RangeTable([TypicalRange("m", "x", 0.0, 1.0, "-", "S", "Ź")])
    >>> table["m", "x"].maximum, len(table.of("m"))
    (1.0, 1)
    """

    def __init__(self, ranges: Iterable[TypicalRange] = ()) -> None:
        self._ranges = tuple(ranges)
        self._by_key: dict[tuple[str, str], TypicalRange] = {}
        for entry in self._ranges:
            key = (entry.method, entry.parameter)
            if key in self._by_key:
                raise ValueError(
                    f"typical range {entry.method}.{entry.parameter} twice"
                )
            self._by_key[key] = entry

    def __getitem__(self, key: tuple[str, str]) -> TypicalRange:
        """Return the range of ``(method, parameter)``; ``KeyError`` without one."""
        return self._by_key[key]

    def __iter__(self) -> Iterator[tuple[str, str]]:
        """Iterate over the keys in the order of the table."""
        return iter(self._by_key)

    def __len__(self) -> int:
        """Return the number of ranges."""
        return len(self._ranges)

    def of(self, method: str) -> tuple[TypicalRange, ...]:
        """Return the ranges of a method, in the order of the table.

        Parameters
        ----------
        method : str
            As in :class:`TypicalRange`.

        Returns
        -------
        tuple of TypicalRange
            The ranges; empty for a method without any.
        """
        return tuple(entry for entry in self._ranges if entry.method == method)

    def warn_if_outside(
        self,
        method: str,
        parameter: str,
        value: float,
        *,
        scale: float = 1.0,
        stacklevel: int = 2,
    ) -> None:
        """Warn if ``value`` is outside the typical range of a parameter of a method.

        Parameters
        ----------
        method, parameter : str
            The range.
        value : float
            The value.
        scale : float, optional
            The quantity the bounds are shares of (``relative_to``), else 1.
        stacklevel : int, optional
            As in ``warnings.warn``, counted from the caller of this method.

        Raises
        ------
        KeyError
            If the table has no range of ``(method, parameter)``.
        """
        self[method, parameter].check(value, scale=scale, stacklevel=stacklevel + 1)
