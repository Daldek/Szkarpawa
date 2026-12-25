"""Registries of notice codes: the framework's and each tool's.

Every notice a tool puts in a ``<tool>-result/1`` envelope has a code listed in the
tool's :class:`NoticeRegistry` with its level, its English template and the keys of
its ``details``, so that a client can word each notice by its code (a GUI in Polish)
and fall back to the English ``message``, which is :meth:`NoticeSpec.message` of the
details:

* an operation builds its notices with :meth:`NoticeRegistry.notice`: the message is
  the template filled with the details (:func:`szkarpawa.render`), and the details
  are next to it in the envelope;
* a warning (a :class:`~szkarpawa.SzkarpawaWarning`, class ``OutsideApplicability``
  for ``outside_applicability``) caught by :func:`~szkarpawa.capture_warnings`
  becomes a notice with the code, message and details of its class; the specs of
  those codes are made from the classes (:func:`warning_spec`) and word the details
  as the class does (``SzkarpawaWarning.message_of``);
* an ``own_text`` code carries the English text of its emitter and no details: the
  warnings of other libraries (``user_warning``, ``runtime_warning``) and the notices
  of a model whose code words its own messages. Their template only says what such a
  notice means.

:data:`FRAMEWORK_NOTICES` holds the codes of the framework itself: the warnings of the
formula specs and ranges, ``deprecated`` of a former name, those of the readers of files
(``assumed_utc``, ``unknown_field``), a ``nogat.toml`` that cannot be read
(``settings_file_ignored``), those of the REST server and its runner, and the
warnings of other libraries. A tool builds its registry from it:
``FRAMEWORK_NOTICES.extended(own_specs)``.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Final

from szkarpawa._warnings import (
    FRAMEWORK_WARNINGS,
    SzkarpawaWarning,
    render,
)
from szkarpawa.catalog.envelope import Notice, NoticeLevel

__all__ = [
    "FRAMEWORK_NOTICES",
    "NoticeRegistry",
    "NoticeSpec",
    "own_text_spec",
    "warning_spec",
]


@dataclass(frozen=True)
class NoticeSpec:
    """One code of a :class:`NoticeRegistry`.

    Parameters
    ----------
    code : str
        Stable ``snake_case`` identifier of the notice.
    level : {"info", "warning"}
        Level of every notice of the code.
    template : str
        English message whose ``{name}`` fields are keys of ``details`` (a list is
        written as its items, at most 10); for an ``own_text`` code, a sentence of what
        such a notice means.
    details : tuple of str, optional
        Keys of the ``details`` that every notice of the code carries (a value may be
        null), by default none.
    own_text : bool, optional
        The notice carries the English text of its emitter and no details, by
        default ``False``.
    warning : type of SzkarpawaWarning or None, optional
        The warning whose notices these are, which words them (:meth:`message`);
        ``None`` for a code of an operation, by default.
    template_pl : str, optional
        The template in Polish, for a person at the command line (AGI-9.2); without
        one the English message is shown.
    """

    code: str
    level: NoticeLevel
    template: str
    details: tuple[str, ...] = ()
    own_text: bool = False
    warning: type[SzkarpawaWarning] | None = None
    template_pl: str = ""

    def message_pl(self, details: Mapping[str, Any]) -> str:
        """Return the message in Polish, or the English one without a Polish wording."""
        if self.warning is not None:
            return self.warning.message_pl_of(details)
        if self.template_pl:
            return render(self.template_pl, details, "pl")
        return self.message(details)

    def message(self, details: Mapping[str, Any]) -> str:
        """Return the English message of a notice of the code with these details.

        Parameters
        ----------
        details : Mapping
            The values of the detail keys of the code.

        Returns
        -------
        str
            The template filled with the details (:func:`szkarpawa.render`), or for a
            warning the wording of its class (``SzkarpawaWarning.message_of``), which
            words a range with one end of ``outside_applicability`` by that end.

        Examples
        --------
        >>> range_details = dict.fromkeys(FRAMEWORK_NOTICES["outside_applicability"].details)
        >>> range_details |= {"method": "m", "parameter": "n", "field": "n"}
        >>> range_details |= {"value": 6, "minimum": 12}
        >>> FRAMEWORK_NOTICES["outside_applicability"].message(range_details)
        'm: n=6 is below its applicability range, from 12. Results may be unreliable.'
        """  # noqa: E501
        if self.warning is not None:
            return self.warning.message_of(details)
        return render(self.template, details)


def warning_spec(warning: type[SzkarpawaWarning]) -> NoticeSpec:
    """Return the spec of a warning class: its code, level, template and keys.

    Parameters
    ----------
    warning : type of SzkarpawaWarning
        A warning class with a code.

    Returns
    -------
    NoticeSpec
        The spec whose notices the class words.
    """
    return NoticeSpec(
        warning.code(), warning.level, warning.template, warning.keys, warning=warning
    )


def own_text_spec(code: str, level: NoticeLevel, meaning: str) -> NoticeSpec:
    """Return the spec of a code whose notices carry their emitter's text.

    Parameters
    ----------
    code : str
        The code.
    level : {"info", "warning"}
        Its level.
    meaning : str
        One sentence of what such a notice means.

    Returns
    -------
    NoticeSpec
        An ``own_text`` spec.
    """
    return NoticeSpec(code, level, meaning, own_text=True)


class NoticeRegistry(Mapping[str, NoticeSpec]):
    """Notice codes and their specs, read-only, in the order declared.

    Parameters
    ----------
    specs : iterable of NoticeSpec
        The codes; each once.

    Raises
    ------
    ValueError
        If a code appears twice.

    Examples
    --------
    >>> registry = FRAMEWORK_NOTICES.extended(
    ...     [NoticeSpec("tc_not_used", "info", "tc = {tc_min:g} min is not used.",
    ...                 ("tc_min",))]
    ... )
    >>> registry.notice("tc_not_used", tc_min=90.0).message
    'tc = 90 min is not used.'
    """

    def __init__(self, specs: Iterable[NoticeSpec] = ()) -> None:
        self._specs: dict[str, NoticeSpec] = {}
        for spec in specs:
            if spec.code in self._specs:
                raise ValueError(f"Notice code {spec.code!r} is declared twice")
            self._specs[spec.code] = spec

    def __getitem__(self, code: str) -> NoticeSpec:
        """Return the spec of ``code``; ``KeyError`` for an unknown code."""
        return self._specs[code]

    def __iter__(self) -> Iterator[str]:
        """Iterate over the codes in the order declared."""
        return iter(self._specs)

    def __len__(self) -> int:
        """Return the number of codes."""
        return len(self._specs)

    def extended(self, specs: Iterable[NoticeSpec]) -> NoticeRegistry:
        """Return a registry with the codes of this one and then ``specs``.

        Parameters
        ----------
        specs : iterable of NoticeSpec
            The added codes; none may be in this registry already.

        Returns
        -------
        NoticeRegistry
            A new registry.

        Raises
        ------
        ValueError
            If a code is declared twice.
        """
        return NoticeRegistry((*self._specs.values(), *specs))

    def notice(self, code: str, /, **details: Any) -> Notice:
        """Build a notice of a registered code from its details.

        Parameters
        ----------
        code : str
            A code of the registry that is not ``own_text``.
        **details : Any
            Exactly the detail keys of the code (``registry[code].details``); a value
            may be ``None``.

        Returns
        -------
        Notice
            The level of the code, its message (:meth:`NoticeSpec.message`, the
            template filled with the details) and the details in the order of the
            registry (``None`` when the code has none).

        Raises
        ------
        ValueError
            If the code is not in the registry, carries the text of its emitter
            (``own_text``), or the details are not exactly its keys.
        """
        spec = self._specs.get(code)
        if spec is None:
            raise ValueError(f"Unknown notice code {code!r}: it is not in the registry")
        if spec.own_text:
            raise ValueError(
                f"Notice {code!r} carries the text of its emitter: build a Notice "
                "directly"
            )
        if set(details) != set(spec.details):
            raise ValueError(
                f"Notice {code!r} takes the details "
                f"{', '.join(spec.details) or '(none)'}; "
                f"got {', '.join(details) or '(none)'}"
            )
        ordered = {key: details[key] for key in spec.details}
        return Notice(spec.level, code, spec.message(ordered), ordered or None)

    def deprecated(
        self, name: str, replacement: str, removed_in: str | None = None
    ) -> Notice:
        """Build the notice ``deprecated`` of a former name that a call gave.

        Parameters
        ----------
        name : str
            The former name, as given: a command, an MCP tool or an option.
        replacement : str
            The current name of the same kind.
        removed_in : str or None, optional
            The version of the tool that removes the former name (``Tool.removed_in``);
            ``None`` names none.

        Returns
        -------
        Notice
            A ``warning`` with the details ``name``, ``replacement`` and
            ``removed_in``.

        Examples
        --------
        >>> FRAMEWORK_NOTICES.deprecated("x old", "x new", "0.12.0").message
        "'x old' is deprecated: use 'x new'; version 0.12.0 removes it."
        """
        return self.notice(
            "deprecated", name=name, replacement=replacement, removed_in=removed_in
        )


FRAMEWORK_NOTICES: Final = NoticeRegistry(
    (
        *(warning_spec(warning) for warning in FRAMEWORK_WARNINGS),
        NoticeSpec(
            "exposed_without_auth",
            "warning",
            "The server listens on {host}, beyond this computer, and has no sign-in: "
            "anyone who reaches {url} can use it. Expose it only behind an "
            "authenticating proxy.",
            ("host", "url"),
            template_pl=(
                "Serwer nasłuchuje na {host}, poza tym komputerem, i nie ma logowania: "
                "użyje go każdy, kto dotrze do {url}. Wystawiaj go tylko za serwerem "
                "pośredniczącym z logowaniem."
            ),
        ),
        NoticeSpec(
            "superseded",
            "info",
            "A newer run of the same channel replaced this one.",
            template_pl="Zastąpiło je nowsze uruchomienie tego samego kanału.",
        ),
        NoticeSpec(
            "timeout",
            "warning",
            "The run took longer than {timeout_s:g} s and was stopped.",
            ("timeout_s",),
            template_pl="Uruchomienie trwało ponad {timeout_s:g} s i je przerwano.",
        ),
        NoticeSpec(
            "job_cancelled",
            "info",
            "The job was cancelled at its client's request.",
            template_pl="Zadanie anulowano na żądanie klienta.",
        ),
        own_text_spec(
            "user_warning",
            "warning",
            "A warning of another library, in its own words.",
        ),
        own_text_spec(
            "runtime_warning",
            "warning",
            "A numerical warning (NumPy, SciPy), in its own words.",
        ),
    )
)
"""The notice codes of the framework (read-only).

The warnings of the formula specs and ranges (``outside_applicability``,
``outside_unverified_range``, ``unreferenced_formula``) and of a former name
(``deprecated``), what a reader of a person's file did (``assumed_utc``,
``unknown_field``), a ``nogat.toml`` that cannot be read
(``settings_file_ignored``), the notices of the REST server and its runner
(``exposed_without_auth``, ``superseded``, ``timeout``, ``job_cancelled``) and the
warnings of other libraries (``user_warning``, ``runtime_warning``). Every tool's
registry starts with them.
"""
