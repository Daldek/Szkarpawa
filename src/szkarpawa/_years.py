"""Years as one value (Nogat AGI-3.13): a year, a range, an open range, or a list.

``2024``, ``1991-2020``, ``1991-``, ``-1990`` and ``2001,2010-2012`` are the texts of an
option of the type ``years``. :func:`parse_years` reads a text into ranges,
:func:`format_years` writes them back in the one form a text is normalized to (sorted,
ranges that touch joined). A command that computes on one period takes its first and
last year with :func:`year_bounds`; :func:`year_range` writes the two bounds a tool
used to take as two options.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from szkarpawa.exceptions import InvalidParameterError

__all__ = [
    "YEARS_PATTERN",
    "YearsError",
    "YearRange",
    "format_years",
    "parse_years",
    "year_bounds",
    "year_range",
]

_ITEM: Final = r"(?:[0-9]{1,4}(?:-[0-9]{0,4})?|-[0-9]{1,4})"
YEARS_PATTERN: Final = rf"^{_ITEM}(?:,{_ITEM})*$"
"""The ``pattern`` of an option of the type ``years``."""

_FIRST: Final = 0
_LAST: Final = 10_000
"""Stand-ins of an open end when ranges are compared: no year of four digits."""


class YearsError(ValueError):
    """A text that is no years.

    Attributes
    ----------
    reason : {"wrong_type", "out_of_range"}
        ``details.reason`` of the ``validation_error``: another form, or years that
        cannot be.
    """

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class YearRange:
    """Years from ``first`` to ``last``, both included.

    Attributes
    ----------
    first, last : int or None
        The ends; ``None`` for an open one.
    """

    first: int | None
    last: int | None

    def __contains__(self, year: int) -> bool:
        """Return whether ``year`` is in the range."""
        return (self.first is None or year >= self.first) and (
            self.last is None or year <= self.last
        )

    def __str__(self) -> str:
        """Return the range as :func:`parse_years` reads it."""
        if self.first is not None and self.first == self.last:
            return str(self.first)
        return f"{self.first or ''}-{self.last or ''}"


def _range(item: str) -> YearRange:
    first, dash, last = item.partition("-")
    found = YearRange(
        int(first) if first else None,
        (int(last) if last else None) if dash else int(first),
    )
    if any(year is not None and year < 1000 for year in (found.first, found.last)):
        raise YearsError(f"{item!r}: give a year with four digits", "out_of_range")
    if found.first is not None and found.last is not None and found.first > found.last:
        raise YearsError(f"{item!r} ends before it starts", "out_of_range")
    return found


def parse_years(text: str) -> tuple[YearRange, ...]:
    """Read years: a year, a range, a range open at one end, or a list of them.

    Parameters
    ----------
    text : str
        ``"2024"``, ``"1991-2020"``, ``"1991-"``, ``"-1990"``, ``"2001,2010-2012"``;
        blanks around an item are ignored.

    Returns
    -------
    tuple of YearRange
        The ranges in order; those that overlap or touch are one.

    Raises
    ------
    YearsError
        If the text is no such list, a range ends before it starts, or the ranges hold
        every year.

    Examples
    --------
    >>> parse_years("2010-2012,2001,2002")
    (YearRange(first=2001, last=2002), YearRange(first=2010, last=2012))
    """
    items = [item.strip() for item in text.split(",")]
    if not re.fullmatch(YEARS_PATTERN, ",".join(items)):
        raise YearsError(
            f"{text!r} is no year, range or list of them (2024, 1991-2020, 1991-)",
            "wrong_type",
        )
    ranges = sorted(map(_range, items), key=lambda r: r.first or _FIRST)
    joined: list[YearRange] = []
    for item in ranges:
        before = joined[-1] if joined else None
        if before is None or (item.first or _FIRST) > (before.last or _LAST) + 1:
            joined.append(item)
            continue
        last = max(before.last or _LAST, item.last or _LAST)
        joined[-1] = YearRange(before.first, None if last == _LAST else last)
    if joined[0] == YearRange(None, None):
        raise YearsError(f"{text!r} holds every year: leave it out", "out_of_range")
    return tuple(joined)


def format_years(ranges: Iterable[YearRange]) -> str:
    """Return ranges as a text that :func:`parse_years` reads back.

    Examples
    --------
    >>> format_years(parse_years("2002, 2001,2010-"))
    '2001-2002,2010-'
    """
    return ",".join(map(str, ranges))


def year_bounds(
    years: str | None, *, option: str = "years"
) -> tuple[int | None, int | None]:
    """Return the first and the last year of one period.

    Parameters
    ----------
    years : str or None
        The value of an option of the type ``years``; ``None`` for none given.
    option : str, optional
        The name of the option, for the error.

    Returns
    -------
    tuple of (int or None, int or None)
        The ends of the one range, ``None`` for an open one.

    Raises
    ------
    InvalidParameterError
        If the text is no years, or a list with a gap, which is not one period
        (``details.reason`` ``not_allowed``).

    Examples
    --------
    >>> year_bounds("1991-2020"), year_bounds("1991-"), year_bounds(None)
    ((1991, 2020), (1991, None), (None, None))
    """
    if years is None:
        return None, None
    try:
        ranges = parse_years(years)
    except YearsError as exc:
        raise InvalidParameterError(
            f"Option {option!r}: {exc}",
            details={"option": option, "reason": exc.reason, "value": years},
            hint="Give years as 2024, 1991-2020 or 1991-.",
        ) from None
    if len(ranges) > 1:
        raise InvalidParameterError(
            f"Option {option!r}: {years!r} has a gap, and the command takes one period",
            details={
                "option": option,
                "reason": "not_allowed",
                "value": years,
                "ranges": [str(item) for item in ranges],
            },
            hint="Give one range, such as 1991-2020.",
        )
    return ranges[0].first, ranges[0].last


def year_range(first: int | None, last: int | None) -> str:
    """Return the years from ``first`` to ``last`` as a text, ``None`` for an open end.

    The merge of two options that gave the ends of a period into one of the type
    ``years`` (:class:`~szkarpawa.MergedOptions`).

    Examples
    --------
    >>> year_range(1991, 2020), year_range(1991, None), year_range(2024, 2024)
    ('1991-2020', '1991-', '2024')
    """
    return str(YearRange(first, last))
