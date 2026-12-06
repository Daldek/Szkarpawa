"""The lines that the data providers' terms require on every product (Nogat DEV §20).

A tool computes with data whose providers' terms bind every product made with them, so
a result carries, verbatim, the attribution lines and the terms lines of those
providers (DEV-20.6, DEV-20.7): the fields ``attribution`` and ``terms_notice`` of the
envelope. The framework carries them without knowing any provider:

* :class:`AttributionLike` is what it needs of a set of lines: ``lines``,
  ``terms_notice``, a merge with ``|`` and its truth;
* :class:`Attribution` keeps lines verbatim, each once, in the order they were first
  given; a tool that recognises its providers' lines (DEV-20.4 orders them by the
  table of provider lines, and a processed text joins a source text) declares its own
  type, whose ``from_lines`` the :class:`~nogat_core.Tool` names (``attribution``);
* :func:`~nogat_core.run_command` opens :func:`collecting` around each operation with
  the tool's type, the readers of input files and the operations :func:`cite` the
  lines they meet, an operation that writes a file puts :func:`current` into it, and
  the envelope gets the lines of the run merged with those of the operation's
  :class:`~nogat_core.OperationOutput`.

The module is a leaf (standard library only).
"""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

__all__ = [
    "Attribution",
    "AttributionFactory",
    "AttributionLike",
    "Collector",
    "cite",
    "collecting",
    "current",
    "merge",
]


@runtime_checkable
class AttributionLike(Protocol):
    """The provider lines of a product, as the framework reads them.

    A tool's own type (one that knows its providers and orders their lines by DEV-20.4)
    satisfies it as :class:`Attribution` does.
    """

    @property
    def lines(self) -> tuple[str, ...]:
        """Tuple of str: the attribution lines (DEV-20.6), in their order."""
        ...

    @property
    def terms_notice(self) -> tuple[str, ...]:
        """Tuple of str: the terms lines (DEV-20.7), in their order."""
        ...

    def __or__(self, other: AttributionLike, /) -> AttributionLike:
        """Return the lines of both, each once."""
        ...

    def __bool__(self) -> bool:
        """Return ``True`` when there is any line."""
        ...


AttributionFactory = Callable[[Iterable[object], Iterable[object]], AttributionLike]
"""Build the lines of a product from attribution lines and terms lines (``from_lines``).

Strings may hold several lines, one per text line; other items are skipped.
"""


def _split(lines: Iterable[object]) -> Iterator[str]:
    """Yield every non-empty line of ``lines``; a cell may hold several, one per row."""
    for item in lines:
        if not isinstance(item, str):
            continue
        for line in item.splitlines():
            if line.strip():
                yield line.strip()


def _union(*groups: Iterable[str]) -> tuple[str, ...]:
    """Return the lines of every group in their first order, each once."""
    return tuple(dict.fromkeys(line for group in groups for line in group))


@dataclass(frozen=True)
class Attribution:
    r"""Provider lines carried verbatim: each once, in the order first given.

    The type of a tool that does not recognise its providers' lines; its
    :meth:`from_lines` is the default ``attribution`` of a :class:`~nogat_core.Tool`.

    Attributes
    ----------
    lines : tuple of str
        The attribution lines (DEV-20.6).
    terms_notice : tuple of str
        The terms lines (DEV-20.7).

    Examples
    --------
    >>> first = Attribution.from_lines(["A", "B"], ["Regulamin x: https://x"])
    >>> (first | Attribution.from_lines(["B\nC"])).lines
    ('A', 'B', 'C')
    """

    lines: tuple[str, ...] = ()
    terms_notice: tuple[str, ...] = ()

    @classmethod
    def from_lines(
        cls, lines: Iterable[object] = (), terms: Iterable[object] = ()
    ) -> Attribution:
        """Keep the lines of an input verbatim, each once.

        Parameters
        ----------
        lines : iterable of str
            Attribution lines; a string may hold several, one per text line. Items that
            are not strings are skipped.
        terms : iterable of str
            Lines of a terms notice, the same way.

        Returns
        -------
        Attribution
            The lines, stripped of the blanks around them.
        """
        return cls(lines=_union(_split(lines)), terms_notice=_union(_split(terms)))

    def __or__(self, other: AttributionLike, /) -> Attribution:
        """Return the lines of both products, each once, the first ones first."""
        return Attribution(
            lines=_union(self.lines, other.lines),
            terms_notice=_union(self.terms_notice, other.terms_notice),
        )

    def __bool__(self) -> bool:
        """Return ``True`` when the product has any line."""
        return bool(self.lines or self.terms_notice)

    def to_dict(self) -> dict[str, list[str]]:
        """Return ``attribution`` and ``terms_notice`` as lists, each when not empty.

        Returns
        -------
        dict
            The fields of a JSON document (DEV-20.6, DEV-20.7).
        """
        fields: dict[str, list[str]] = {}
        if self.lines:
            fields["attribution"] = list(self.lines)
        if self.terms_notice:
            fields["terms_notice"] = list(self.terms_notice)
        return fields


def merge(
    first: AttributionLike | None, second: AttributionLike | None
) -> AttributionLike | None:
    """Return the lines of both, each once; ``None`` when neither has any.

    An empty or missing side is left out, so lines of two types merge only when both
    have some: the merge of a tool's type with an empty :class:`Attribution` keeps the
    tool's type.

    Parameters
    ----------
    first, second : AttributionLike or None
        The lines to merge, the first ones first.

    Returns
    -------
    AttributionLike or None
        ``first | second``, the side that has lines, or ``None``.
    """
    if not first:
        return second if second else None
    if not second:
        return first
    return first | second


@dataclass
class Collector:
    """The lines a run has collected so far (:func:`collecting`).

    Attributes
    ----------
    kind : AttributionFactory
        Builds the lines of a reader's strings (the tool's ``from_lines``).
    value : AttributionLike or None
        The lines collected, ``None`` before the first.
    """

    kind: AttributionFactory
    value: AttributionLike | None = None

    def add(self, attribution: AttributionLike | None) -> None:
        """Merge ``attribution`` into the lines of the run."""
        self.value = merge(self.value, attribution)


_ACTIVE: contextvars.ContextVar[Collector | None] = contextvars.ContextVar(
    "nogat_core_attribution", default=None
)


@contextlib.contextmanager
def collecting(
    kind: AttributionFactory = Attribution.from_lines,
) -> Iterator[Collector]:
    """Collect the lines that are cited inside the block.

    :func:`~nogat_core.run_command` opens it around each operation with the tool's
    ``attribution``. Blocks nest: the inner block collects for itself, and its lines
    are added to the outer one when it ends (a batch collects per call and for the
    batch). The collector is kept in a context variable, so threads and tasks do not
    see each other's.

    Parameters
    ----------
    kind : AttributionFactory, optional
        Builds the lines of the strings given to :func:`cite`; by default
        :meth:`Attribution.from_lines`.

    Yields
    ------
    Collector
        Read its ``value`` after the block.
    """
    outer = _ACTIVE.get()
    collector = Collector(kind)
    token = _ACTIVE.set(collector)
    try:
        yield collector
    finally:
        _ACTIVE.reset(token)
        if outer is not None:
            outer.add(collector.value)


def cite(
    attribution: AttributionLike | Iterable[str] | None = None,
    terms: Iterable[str] = (),
) -> None:
    """Add lines to those of the running command; nothing outside :func:`collecting`.

    Parameters
    ----------
    attribution : AttributionLike or iterable of str or None
        Lines of the tool's type, or attribution lines as strings, which the
        collector's ``kind`` recognises.
    terms : iterable of str, optional
        Terms lines given as strings, beside string ``attribution``.
    """
    collector = _ACTIVE.get()
    if collector is None or attribution is None and not terms:
        return
    if attribution is None or not isinstance(attribution, AttributionLike):
        collector.add(collector.kind(attribution or (), terms))
        return
    collector.add(merge(attribution, collector.kind((), terms) if terms else None))


def current() -> AttributionLike:
    """Return the lines collected so far by the running command.

    Returns
    -------
    AttributionLike
        The lines of the innermost :func:`collecting` block (an empty set of its kind
        when none was cited), or an empty :class:`Attribution` outside every block.
    """
    collector = _ACTIVE.get()
    if collector is None:
        return Attribution()
    if collector.value is None:
        return collector.kind((), ())
    return collector.value
