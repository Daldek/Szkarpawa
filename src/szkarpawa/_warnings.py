"""Warnings with a stable code and structured details, the base of a tool's warnings.

A tool reports a non-fatal observation (a value outside the applicability range of a
formula, a short sample...) with ``warnings.warn`` of a :class:`SzkarpawaWarning`. Each
observation has a subclass whose name is its code in CamelCase
(:class:`OutsideApplicability` has the code ``outside_applicability``), and an instance
is made from its details, the values that its English message holds::

    warnings.warn(OutsideApplicability(method="kirpich", ...), stacklevel=2)

``SzkarpawaWarning`` is a ``UserWarning``, so warning filters and
``pytest.warns(UserWarning)`` keep working. Inside an operation
:func:`szkarpawa.capture_warnings` turns a captured warning into a notice with its
code, message and details; a :class:`~szkarpawa.catalog.notices.NoticeRegistry`
lists every code with its level, template and detail keys.

This module holds the base class and the warnings of the framework itself: the ranges
of Nogat's computation standard (:class:`OutsideApplicability`,
:class:`OutsideUnverifiedRange`, CMP-3.3), a formula without reference
(:class:`UnreferencedFormula`, CMP-5.1) and a former name (:class:`Deprecated`). A
tool declares its own warnings as subclasses of :class:`SzkarpawaWarning`.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, ClassVar, Final, Literal

__all__ = [
    "FRAMEWORK_WARNINGS",
    "MAX_LISTED",
    "AssumedUtc",
    "Deprecated",
    "SzkarpawaWarning",
    "OutsideApplicability",
    "OutsideUnverifiedRange",
    "SettingsFileIgnored",
    "UnknownField",
    "UnreferencedFormula",
    "is_noting",
    "noting",
    "notify",
    "render",
    "typical_range_fields",
    "warn_outside_applicability",
    "warning_code",
]

MAX_LISTED: Final = 10
"""Items of a list detail that a message names; the rest are counted."""

_WORD_START = re.compile(r"(?<!^)(?=[A-Z])")


def warning_code(category: type[Warning]) -> str:
    """Return the name of a warning class in snake_case.

    Parameters
    ----------
    category : type
        A warning class.

    Returns
    -------
    str
        ``"user_warning"`` for ``UserWarning``, ``"outside_applicability"`` for
        :class:`OutsideApplicability`.
    """
    return _WORD_START.sub("_", category.__name__).lower()


def _shown(value: Any, lang: str) -> Any:
    """Write a list or tuple as its items joined by ", " (the first ``MAX_LISTED``)."""
    if not isinstance(value, list | tuple):
        return value
    text = ", ".join(str(item) for item in value[:MAX_LISTED])
    hidden = len(value) - MAX_LISTED
    if hidden <= 0:
        return text
    return (
        f"{text} i jeszcze {hidden}" if lang == "pl" else f"{text}, and {hidden} more"
    )


def render(template: str, details: Mapping[str, Any], lang: str = "en") -> str:
    """Write a message from its template and details.

    Parameters
    ----------
    template : str
        Message with ``str.format`` fields named after the details; a field may have a
        conversion or a format spec (``{name!r}``, ``{tc_min:g}``).
    details : Mapping
        The values of the fields. A list or tuple is written as its items joined by
        ``", "``, at most :data:`MAX_LISTED` of them followed by ``", and N more"``;
        any other value is formatted as it is.
    lang : {"en", "pl"}, optional
        Language of the template, for the words after a shortened list.

    Returns
    -------
    str
        The message.

    Raises
    ------
    KeyError
        If the template names a field that is not in ``details``.

    Examples
    --------
    >>> render("Gauges were not used: {stations}.", {"stations": ["A", "B"]})
    'Gauges were not used: A, B.'
    >>> render("tc = {tc_min:g} min", {"tc_min": 90.0})
    'tc = 90 min'
    >>> render("Years {years}", {"years": list(range(2001, 2013))})
    'Years 2001, 2002, 2003, 2004, 2005, 2006, 2007, 2008, 2009, 2010, and 2 more'
    """
    shown = {key: _shown(value, lang) for key, value in details.items()}
    return template.format(**shown)


class SzkarpawaWarning(UserWarning):
    """A non-fatal observation, with a stable code and its details.

    The base of one subclass per code. A subclass sets the class attributes
    ``template`` and ``keys`` (and ``level`` when it is not ``"warning"``); an instance
    is made from exactly the details named by ``keys``, as keyword arguments, and its
    message is :meth:`message_of` them: the template filled with them (:func:`render`),
    or a wording of the subclass's own for a form the template cannot word (a range
    with one end of :class:`OutsideApplicability`). The registry of notices words a
    notice of the code by the same method. An instance pickles and copies.

    An instance is also made from its message alone, as ``warnings.warn(text, kind)``
    and ``warnings.warn_explicit(text, kind, ...)`` make it: code that records
    warnings and issues them again by their text and class does so (numba's
    ``WarningsFixer``, whose ``catch_warnings`` is process-wide and so may record a
    warning of another thread). Such a warning has its message and no details.

    Parameters
    ----------
    *message : object
        Its message alone, when the warning is made again from it; then no details.
    **details : Any
        The values of the keys of the class.

    Attributes
    ----------
    level : {"info", "warning"}
        Level of the notice that the warning becomes (class attribute).
    template : str
        English message with a field per detail (class attribute).
    template_pl : str
        The same in Polish, for a person at the command line (class attribute);
        empty where the English message is shown.
    keys : tuple of str
        Names of the details (class attribute).
    details : dict
        The details of this warning, in the order of ``keys``; empty for a warning
        made from its message.

    Raises
    ------
    TypeError
        If the details are not exactly ``keys``, details come with a message or more
        than one message is given, or the class is ``SzkarpawaWarning`` itself (it has
        no code).

    Examples
    --------
    >>> warning = UnreferencedFormula(formula="f", title="A formula", formula_version=1)
    >>> warning.code(), warning.details
    ('unreferenced_formula', {'formula': 'f', 'title': 'A formula', 'formula_version': 1})
    >>> again = UnreferencedFormula(str(warning))
    >>> str(again) == str(warning), again.details
    (True, {})
    """  # noqa: E501

    level: ClassVar[Literal["info", "warning"]] = "warning"
    template: ClassVar[str] = ""
    template_pl: ClassVar[str] = ""
    keys: ClassVar[tuple[str, ...]] = ()

    def __init__(self, *message: object, **details: Any) -> None:
        kind = type(self)
        if kind is SzkarpawaWarning:
            raise TypeError(
                "SzkarpawaWarning has no code: warn with one of its subclasses"
            )
        self.details: dict[str, Any] = {}
        self._from_message = bool(message)
        if message:
            if len(message) > 1 or details:
                raise TypeError(
                    f"{kind.__name__} takes its details as keywords, or its message "
                    "alone"
                )
            super().__init__(message[0])
            return
        if set(details) != set(kind.keys):
            expected = ", ".join(kind.keys) or "(none)"
            raise TypeError(
                f"{kind.__name__} takes the details {expected}; "
                f"got {', '.join(details) or '(none)'}"
            )
        self.details = {key: details[key] for key in kind.keys}
        super().__init__(kind.message_of(self.details))

    @classmethod
    def message_of(cls, details: Mapping[str, Any]) -> str:
        """Return the message of a warning of the class with these details.

        Parameters
        ----------
        details : Mapping
            The values of the keys of the class.

        Returns
        -------
        str
            The template filled with them (:func:`render`), unless a subclass words a
            form of its own.
        """
        return render(cls.template, details)

    @classmethod
    def message_pl_of(cls, details: Mapping[str, Any]) -> str:
        """Return the message in Polish (AGI-9.2), the English one without a Polish.

        A subclass that words a form of its own in :meth:`message_of` words it here
        too.
        """
        if cls.template_pl:
            return render(cls.template_pl, details, "pl")
        return cls.message_of(details)

    @classmethod
    def code(cls) -> str:
        """Return the notice code: the class name in snake_case (:func:`warning_code`).

        Returns
        -------
        str
            The code (``"outside_applicability"`` for :class:`OutsideApplicability`).
        """
        return warning_code(cls)

    def __reduce__(self) -> tuple[Any, ...]:
        """Rebuild the warning from its details or its message (pickle, copy)."""
        if self._from_message:
            return (type(self), self.args)
        return (_restore, (type(self), self.details))


def _restore(kind: type[SzkarpawaWarning], details: dict[str, Any]) -> SzkarpawaWarning:
    """Make a warning of ``kind`` from its details (see ``__reduce__``)."""
    return kind(**details)


class OutsideApplicability(SzkarpawaWarning):
    """A parameter of a formula or a model is outside its applicability range.

    Details: ``method`` (the formula or the model, as the tool's typical ranges name
    it), ``parameter`` (its argument, the option of the command of the formula),
    ``field`` (the input the value came from: the option of the command that was run
    or the field of a record option, see :func:`typical_range_fields`), ``value`` and
    the range ``minimum``, ``maximum`` (in the unit of the parameter; ``None`` for an
    end without a bound). The notice ``outside_applicability`` of Nogat's computation
    standard (CMP-3.3). A condition of the applicability of a formula between its
    inputs gives this warning too: ``parameter`` is then the quantity the condition
    bounds, ``constraint`` the condition's name, ``condition`` its text and ``source``
    its source; for a parameter outside its own range the three are ``None``. A range
    with one end gives the message of that end.
    """

    template = (
        "{method}: {parameter}={value} is outside its applicability range "
        "[{minimum}, {maximum}]. Results may be unreliable."
    )
    template_pl = (
        "{method}: {parameter}={value} leży poza zakresem stosowalności "
        "[{minimum}, {maximum}]. Wyniki mogą być niewiarygodne."
    )
    keys = (
        "method",
        "parameter",
        "field",
        "value",
        "minimum",
        "maximum",
        "constraint",
        "condition",
        "source",
    )
    _below: ClassVar[str] = (
        "{method}: {parameter}={value} is below its applicability range, from {minimum}"
    )
    _above: ClassVar[str] = (
        "{method}: {parameter}={value} is above its applicability range, up to "
        "{maximum}"
    )
    _below_pl: ClassVar[str] = (
        "{method}: {parameter}={value} leży poniżej zakresu stosowalności, od {minimum}"
    )
    _above_pl: ClassVar[str] = (
        "{method}: {parameter}={value} leży powyżej zakresu stosowalności, do {maximum}"
    )

    @classmethod
    def message_of(cls, details: Mapping[str, Any]) -> str:
        """Return the message: of a range with both ends, or of its one end.

        A range with one end (the other ``None``) says the end it has, and a violated
        condition of a formula adds its text and source.
        """
        if details["minimum"] is not None and details["maximum"] is not None:
            return render(cls.template, details)
        text = render(cls._above if details["minimum"] is None else cls._below, details)
        if details["condition"] is not None:
            text += render(": {condition} ({source})", details)
        return f"{text}. Results may be unreliable."

    @classmethod
    def message_pl_of(cls, details: Mapping[str, Any]) -> str:
        """Return the message in Polish: of a range with both ends, or of its one."""
        if details["minimum"] is not None and details["maximum"] is not None:
            return render(cls.template_pl, details, "pl")
        one = cls._above_pl if details["minimum"] is None else cls._below_pl
        text = render(one, details, "pl")
        if details["condition"] is not None:
            text += render(": {condition} ({source})", details)
        return f"{text}. Wyniki mogą być niewiarygodne."


class OutsideUnverifiedRange(OutsideApplicability):
    """A parameter is outside a typical range that has no published source yet.

    Such a range is kept and marked as to be verified (``verified`` false in the
    tool's :class:`~szkarpawa.TypicalRange`). The details are those of
    :class:`OutsideApplicability`, ``field`` included, and a filter on that class
    catches this one too; the code and the message say that the range awaits
    verification.
    """

    template = (
        "{method}: {parameter}={value} is outside typical range [{minimum}, "
        "{maximum}], which has no published source and awaits verification. Results "
        "may be unreliable."
    )
    template_pl = (
        "{method}: {parameter}={value} leży poza typowym zakresem [{minimum}, "
        "{maximum}], który nie ma opublikowanego źródła i czeka na weryfikację. "
        "Wyniki mogą być niewiarygodne."
    )
    _below_pl: ClassVar[str] = (
        "{method}: {parameter}={value} leży poniżej typowego minimum {minimum}"
    )
    _above_pl: ClassVar[str] = (
        "{method}: {parameter}={value} leży powyżej typowego maksimum {maximum}"
    )
    _below: ClassVar[str] = (
        "{method}: {parameter}={value} is below its typical minimum {minimum}"
    )
    _above: ClassVar[str] = (
        "{method}: {parameter}={value} is above its typical maximum {maximum}"
    )


_FIELDS: ContextVar[Mapping[str, str]] = ContextVar("szkarpawa_typical_range_fields")


@contextmanager
def typical_range_fields(fields: Mapping[str, str]) -> Iterator[None]:
    """Name the inputs the parameters of :class:`OutsideApplicability` come from.

    Inside the block a warning about the parameter ``name`` has ``field``
    ``fields[name]``; outside every block, or for a parameter that no block names, it
    is the parameter itself. Blocks nest, the inner one first. The names are kept in a
    context variable, so threads and tasks do not see each other's.

    Parameters
    ----------
    fields : Mapping of str to str
        Parameter name to input name.

    Examples
    --------
    >>> import warnings
    >>> with warnings.catch_warnings(record=True) as caught:
    ...     warnings.simplefilter("always")
    ...     with typical_range_fields({"length_km": "flow_path_length_km"}):
    ...         warn_outside_applicability("m", "length_km", 9.0, 0.0, 1.0)
    >>> caught[0].message.details["field"]
    'flow_path_length_km'
    """
    token = _FIELDS.set({**_FIELDS.get({}), **fields})
    try:
        yield
    finally:
        _FIELDS.reset(token)


def warn_outside_applicability(
    method: str,
    parameter: str,
    value: float,
    minimum: float | None,
    maximum: float | None,
    *,
    verified: bool = True,
    constraint: str | None = None,
    condition: str | None = None,
    source: str | None = None,
    stacklevel: int = 2,
) -> None:
    """Warn if ``value`` is outside [minimum, maximum].

    Parameters
    ----------
    method : str
        The formula or the model.
    parameter : str
        Its argument, or the quantity a condition of the formula bounds; ``field`` is
        the input that :func:`typical_range_fields` names for it, else the parameter.
    value : float
        The value.
    minimum, maximum : float or None
        The range, bounds included; ``None`` for an end without a bound.
    verified : bool, optional
        Whether the range has a published source: :class:`OutsideApplicability` if so
        (the default), else :class:`OutsideUnverifiedRange`.
    constraint, condition, source : str or None, optional
        The name, text and source of the condition of the formula's applicability
        that bounds ``parameter``; ``None`` for a parameter outside its own range.
    stacklevel : int, optional
        As in ``warnings.warn``, counted from the caller of this function.
    """
    if (minimum is None or minimum <= value) and (maximum is None or value <= maximum):
        return
    kind = OutsideApplicability if verified else OutsideUnverifiedRange
    warnings.warn(
        kind(
            method=method,
            parameter=parameter,
            field=_FIELDS.get({}).get(parameter, parameter),
            value=value,
            minimum=minimum,
            maximum=maximum,
            constraint=constraint,
            condition=condition,
            source=source,
        ),
        stacklevel=stacklevel + 1,
    )


class UnreferencedFormula(SzkarpawaWarning):
    """A formula has no reference case and no oracle: its result is unverified.

    Nogat's computation standard (CMP-5.1) puts this notice, at level ``info``, on
    every result of a Tier A formula whose spec has the status ``unreferenced``: no
    source publishes a case it could be checked against, and no independent oracle
    exists. Details: the ``formula`` (the name of its spec), its ``title`` and its
    ``formula_version``.
    """

    level = "info"
    template = (
        "{formula}: {title} has no reference case and no oracle, so its result is "
        "not verified against a source (Nogat CMP-5.1)."
    )
    template_pl = (
        "{formula}: wzór nie ma przypadku odniesienia ani wyroczni, więc jego wynik "
        "nie jest sprawdzony ze źródłem (Nogat CMP-5.1)."
    )
    keys = ("formula", "title", "formula_version")


class Deprecated(SzkarpawaWarning, DeprecationWarning):
    """A deprecated name was given and taken as the name that replaces it.

    A command, an MCP tool or an option renamed under Nogat ECO-101's form keeps its
    former name for a bounded time: a call by it runs as the current name, with this
    warning. It is a ``DeprecationWarning`` as well, so Python's filters treat it as
    one: hidden by default outside ``__main__``, an error under ``-W
    error::DeprecationWarning``. Details: ``name`` (the old name, as given),
    ``replacement`` (the name to use) and ``removed_in`` (the version of the tool that
    removes the old name, or null when none is decided).
    """

    template = (
        "{name!r} is deprecated: use {replacement!r}; version {removed_in} removes it."
    )
    keys = ("name", "replacement", "removed_in")

    @classmethod
    def message_of(cls, details: Mapping[str, Any]) -> str:
        """Return the message; without ``removed_in`` it names no version."""
        if details.get("removed_in") is None:
            return render("{name!r} is deprecated: use {replacement!r}.", details)
        return render(cls.template, details)

    @classmethod
    def message_pl_of(cls, details: Mapping[str, Any]) -> str:
        """Return the message in Polish; without ``removed_in`` it names no version."""
        text = render("{name!r} to dawna nazwa: użyj {replacement!r}", details)
        if details.get("removed_in") is None:
            return f"{text}."
        return text + render("; usunie ją wersja {removed_in}.", details)


class AssumedUtc(SzkarpawaWarning):
    """Times without a zone in a file a person wrote were read as UTC (DAT-3.2).

    In a document between tools such a time is an error (``time_without_zone``).
    Details: the ``column`` or field of the times and their ``count``.
    """

    template = "Times without a zone in {column!r} are read as UTC: {count}."
    template_pl = "Czasy bez strefy w {column!r} odczytano jako UTC: {count}."
    keys = ("column", "count")


class UnknownField(SzkarpawaWarning):
    """A file a person wrote has fields its reader does not know (DAT-6.1).

    The reader passes over them, so a file of a later version opens; the notice shows
    a misspelt name. Details: the ``fields``.
    """

    template = "Unknown fields are passed over: {fields}."
    template_pl = "Pominięto nieznane pola: {fields}."
    keys = ("fields",)


class SettingsFileIgnored(SzkarpawaWarning):
    """``nogat.toml`` is there and cannot be read, so none of its settings holds.

    A broken file does not stop a calculation, but a directory of data it names is then
    not the one that is used. Details: the ``problem``. ``config show`` gives the path,
    which a server's answer must not.
    """

    template = (
        "The settings file nogat.toml is ignored and the defaults hold: {problem}. "
        "'config show' gives its path."
    )
    template_pl = (
        "Plik ustawień nogat.toml jest pominięty i obowiązują wartości domyślne: "
        "{problem}. Ścieżkę podaje 'config show'."
    )
    keys = ("problem",)


_NOTED: ContextVar[list[SzkarpawaWarning] | None] = ContextVar(
    "szkarpawa_noted", default=None
)


@contextmanager
def noting() -> Iterator[list[SzkarpawaWarning]]:
    """Collect what :func:`notify` says inside the block.

    :func:`~szkarpawa.run_command` opens it around each operation. The list is kept in
    a context variable, so runs in other threads and tasks do not see it; recording
    Python's warnings instead (:func:`~szkarpawa.capture_warnings`) would hold a lock
    of the whole process for as long as the operation runs.

    Yields
    ------
    list of SzkarpawaWarning
        Read it after the block.
    """
    noted: list[SzkarpawaWarning] = []
    token = _NOTED.set(noted)
    try:
        yield noted
    finally:
        _NOTED.reset(token)


def is_noting() -> bool:
    """Tell whether a command runs, so that :func:`notify` reaches its notices."""
    return _NOTED.get() is not None


def notify(warning: SzkarpawaWarning) -> None:
    """Put a warning among the notices of the running command.

    For the readers of a tool, which no operation has to wrap: ``notify(UnknownField(
    fields=["perido"]))``. Outside a run the warning is issued to the caller of the
    function that notifies (``warnings.warn``).

    Parameters
    ----------
    warning : SzkarpawaWarning
        The warning, made from its details.
    """
    noted = _NOTED.get()
    if noted is None:
        warnings.warn(warning, stacklevel=3)
    else:
        noted.append(warning)


FRAMEWORK_WARNINGS: Final[tuple[type[SzkarpawaWarning], ...]] = (
    OutsideApplicability,
    OutsideUnverifiedRange,
    UnreferencedFormula,
    Deprecated,
    AssumedUtc,
    UnknownField,
    SettingsFileIgnored,
)
"""The warning classes of the framework, one per code."""
