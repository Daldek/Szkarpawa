"""Declarations of a tool's command catalog: commands and their options.

A :class:`Command` describes one operation of a tool (a public function) for every
interface generated from the catalog (Python, CLI, MCP server, REST server, agent
guides); an :class:`Option` describes one keyword argument of that function. Both are
frozen dataclasses that check their own declaration in ``__post_init__``: a wrong
declaration raises ``ValueError`` when the group module is imported, never when a
command runs. What a declaration cannot check alone (that its prefix is the tool's
name, that its typical ranges are in the tool's table) the :class:`~szkarpawa.Tool`
checks when it first reads its catalog.

An option also knows how to validate and normalize one value
(:meth:`Option.normalize`) and how to describe itself as JSON Schema
(:meth:`Option.json_schema`); the command-level rules (required options, ``one_of``
groups, defaults) live in :mod:`szkarpawa.catalog.dispatch`.

Option types
------------
==================  ==========================  ==================================
type                accepted value              normalized value
==================  ==========================  ==================================
``number``          int or float (not bool)     ``float`` (finite)
``integer``         int, or float without       ``int``
                    fractional part (not bool)
``string``          non-blank ``str``           the same ``str``
``boolean``         ``bool``                    ``bool``
``choice``          ``str`` from ``choices``    the same ``str``
``number_list``     non-empty list of numbers   ``list[float]`` (bounds per item)
``number_or_list``  a number, or a non-empty    ``float``, or ``list[float]``
                    list of numbers             (bounds per item)
``string_list``     non-empty list of strings   ``list[str]``
``object_list``     non-empty list of objects   ``list[dict]`` (JSON-native)
``years``           a year, a range or a list   the same years in one form, ``str``
                    of them (AGI-3.13), ``str`` (:mod:`szkarpawa._years`)
``path``            non-blank ``str`` or        ``str`` (resolved later by
                    ``os.PathLike``             :func:`~szkarpawa.run_command`)
``object``          JSON object                 ``dict`` (JSON-native deep copy)
==================  ==========================  ==================================

Only JSON-native values are accepted (no numeric strings): the CLI and the MCP server
convert their text input before validation.

Notes
-----
``string_list`` and ``object_list`` extend the eight types of the design spec: they
are needed for inline dates and for inline lists of stations or network segments.
``number_or_list`` is one value or several distinct values of the same quantity (the
confidence levels of an interval estimate): the form given is kept, so a number stays
a number. Its JSON Schema says the items are distinct (``uniqueItems``); the operation
enforces that, with the reason of its own domain.

Deprecated names
----------------
A command and an option may keep the names they had before a rename
(:attr:`Command.deprecated_names`, :attr:`Option.deprecated_names`; Nogat ECO-101): a
call by an old name runs the command, or takes the option, as the new one, and the
envelope carries the notice ``deprecated``. Several former options that together make
one new option (``first_year`` and ``last_year``, now ``years``) are its
:attr:`Option.merges`. The catalog documents, the lists of the help, the MCP tools and
OpenAPI name only the current names; the help of a command and of a group say below
which former names still work, and the tool's ``removed_in`` names the version that
removes them (AGI-3.20).

Replaced commands
-----------------
A command that moved to another program keeps running in its former tool for a
bounded time (:attr:`Command.replaced_by`; Nogat ECO-108): its name, MCP tool and route
answer as before, each envelope carrying the notice ``deprecated`` that names the
command of the other program and the tool's ``removed_in``. No listing names it
(:meth:`~szkarpawa.Tool.listed_commands`): neither the catalog documents, nor the help,
the MCP tool list, OpenAPI, ``nogat-server/1`` nor the agent guides.

Computation versions
--------------------
:attr:`Command.computation_version` is an integer, 1 at first, raised whenever the
command's result or error for the same input and options can change: a formula, a
default, input handling, a dependency's numerics (Nogat CMP-2.9). A new option whose
default keeps today's result needs no raise; a new output field does. The catalog
documents and every envelope publish it.
"""

from __future__ import annotations

import copy
import keyword
import math
import numbers
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal, NoReturn, get_args

from szkarpawa._years import YEARS_PATTERN, YearsError, format_years, parse_years
from szkarpawa.exceptions import COMMAND_ERRORS, InvalidParameterError

OptionType = Literal[
    "number",
    "integer",
    "string",
    "boolean",
    "choice",
    "number_list",
    "number_or_list",
    "string_list",
    "object_list",
    "years",
    "path",
    "object",
]
PathRole = Literal["input", "output", "root"]
Cardinality = Literal["single", "bounded", "unbounded"]
Lang = Literal["pl", "en"]

OPTION_TYPES: Final[tuple[str, ...]] = get_args(OptionType)
"""Allowed values of :attr:`Option.type`."""
LANGUAGES: Final[tuple[str, ...]] = get_args(Lang)
"""Languages of catalog texts (English is authored, Polish is the translation)."""
TOOL_NAME: Final = re.compile(r"[a-z][a-z0-9]*")
"""Form of a tool's name, the prefix of every name it publishes (AGI-2.2, AGI-4.1)."""
SUMMARY_MAX_CHARS: Final = 100
"""Maximum length of :attr:`Command.summary` and its Polish copy (DOC-1.7)."""
MCP_DESCRIPTION_MAX_CHARS: Final = 600
"""Maximum length of :attr:`Command.mcp_description` (DOC-1.7, AGI-5.3)."""
TOOL_NAME_MAX_CHARS: Final = 48
"""Maximum length of an ``operation_id``, the MCP tool name (AGI-5.2)."""
API_BASE: Final = "/api/v1"
"""The base of the routes of a tool's server, major 1 of its API (AGI-6.1)."""
SCALAR_TYPES: Final[tuple[str, ...]] = (
    "number",
    "integer",
    "string",
    "boolean",
    "choice",
    "years",
)
"""Option types a URL query carries: a command with no other option is a ``GET``."""
SWITCHES: Final = frozenset({"check", "force", "yes"})
"""Boolean options that are given or not, so without a ``--no-`` flag (AGI-3.11)."""
TARGETS: Final = frozenset({"root", "output_dir"})
"""The two targets of a command that writes files, never both (DEV-19.1)."""
ERROR_CODE_NAMES: Final[tuple[str, ...]] = COMMAND_ERRORS
"""Registry codes a command can declare in :attr:`Command.errors`."""

_NUMERIC_TYPES: Final = ("number", "integer", "number_list", "number_or_list")
_OPTION_NAME = re.compile(r"[a-z][a-z0-9_]*")
_COMMAND_NAME = re.compile(r"[a-z][a-z0-9]* [a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_REPLACEMENT = re.compile(r"([a-z][a-z0-9]*) " + _COMMAND_NAME.pattern)
_RESULT_SCHEMA = re.compile(r"([a-z][a-z0-9]*)-[a-z][a-z0-9-]*/[1-9][0-9]*")
_FUNCTION_PATH = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
_SHOWN_MAX_CHARS = 200

_EXPECTED: Final[Mapping[str, str]] = {
    "number": "number",
    "integer": "integer",
    "string": "string",
    "boolean": "boolean",
    "choice": "string",
    "number_list": "array of numbers",
    "number_or_list": "number or array of numbers",
    "string_list": "array of strings",
    "object_list": "array of objects",
    "years": "string (years: 2024, 1991-2020, 1991-, or a list of them)",
    "path": "string (path)",
    "object": "object",
}
_ITEM_EXPECTED: Final[Mapping[str, str]] = {
    "number_list": "number",
    "number_or_list": "number",
    "string_list": "string",
    "object_list": "object",
}


# --- validation helpers ---------------------------------------------------------------


def operation_id_of(tool: str, name: str) -> str:
    """Return the ``operation_id`` of a command name: ``<tool>_<group>_<verb>``.

    Parameters
    ----------
    tool : str
        Name of the tool (the prefix, AGI-2.2).
    name : str
        Catalog name of the command (``"tc kirpich"``).

    Returns
    -------
    str
        Spaces and hyphens of ``name`` become underscores after ``<tool>_``.

    Examples
    --------
    >>> operation_id_of("hydrolog", "stats flood-frequency")
    'hydrolog_stats_flood_frequency'
    """
    return f"{tool}_" + name.replace(" ", "_").replace("-", "_")


def _shown(value: object) -> object:
    """JSON-compatible, bounded rendering of an offending value for ``details``."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        number = float(value)
        return number if math.isfinite(number) else str(number)
    if isinstance(value, str):
        if len(value) > _SHOWN_MAX_CHARS:
            return value[: _SHOWN_MAX_CHARS - 1] + "…"
        return value
    return f"<{type(value).__name__}>"


def _text(value: object) -> str:
    """Value for a message: ``repr`` of scalars, the type name of anything else."""
    if value is None or isinstance(value, bool | str | numbers.Real):
        return repr(_shown(value))
    return f"a value of type {type(value).__name__}"


def _label(option: Option, index: int | None) -> str:
    return option.name if index is None else f"{option.name}[{index}]"


def _fail(
    option: Option,
    index: int | None,
    reason: str,
    message: str,
    *,
    hint: str | None = None,
    **details: object,
) -> NoReturn:
    """Raise the ``validation_error`` of an option value."""
    payload: dict[str, object] = {"option": option.name, "reason": reason}
    if index is not None:
        payload["index"] = index
    payload.update(details)
    raise InvalidParameterError(
        f"Option {_label(option, index)!r}: {message}", details=payload, hint=hint
    )


def _fail_type(option: Option, value: object, index: int | None = None) -> NoReturn:
    expected = _EXPECTED[option.type] if index is None else _ITEM_EXPECTED[option.type]
    _fail(
        option,
        index,
        "wrong_type",
        f"expected {expected}, got {_text(value)}",
        expected=expected,
        value=_shown(value),
        got=type(value).__name__,
    )


def _check_bounds(option: Option, number: float, index: int | None) -> None:
    if option.minimum is not None and number < option.minimum:
        _fail(
            option,
            index,
            "out_of_range",
            f"must be >= {option.minimum:g}, got {number:g}",
            hint=f"Give a value of at least {option.minimum:g}.",
            minimum=option.minimum,
            value=number,
        )
    if option.maximum is not None and number > option.maximum:
        _fail(
            option,
            index,
            "out_of_range",
            f"must be <= {option.maximum:g}, got {number:g}",
            hint=f"Give a value of at most {option.maximum:g}.",
            maximum=option.maximum,
            value=number,
        )
    if option.exclusive_minimum is not None and number <= option.exclusive_minimum:
        _fail(
            option,
            index,
            "out_of_range",
            f"must be > {option.exclusive_minimum:g}, got {number:g}",
            hint=f"Give a value above {option.exclusive_minimum:g}.",
            exclusive_minimum=option.exclusive_minimum,
            value=number,
        )
    if option.exclusive_maximum is not None and number >= option.exclusive_maximum:
        _fail(
            option,
            index,
            "out_of_range",
            f"must be < {option.exclusive_maximum:g}, got {number:g}",
            hint=f"Give a value below {option.exclusive_maximum:g}.",
            exclusive_maximum=option.exclusive_maximum,
            value=number,
        )


def _number(option: Option, value: object, index: int | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        _fail_type(option, value, index)
    number = float(value)
    if not math.isfinite(number):
        _fail(
            option,
            index,
            "not_finite",
            f"must be a finite number, got {number}",
            value=str(number),
        )
    _check_bounds(option, number, index)
    return number


def _integer(option: Option, value: object, index: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        _fail_type(option, value, index)
    if isinstance(value, numbers.Integral):
        number = int(value)
    else:
        real = float(value)
        if not math.isfinite(real):
            _fail(
                option,
                index,
                "not_finite",
                f"must be a finite number, got {real}",
                value=str(real),
            )
        if not real.is_integer():
            _fail_type(option, value, index)
        number = int(real)
    _check_bounds(option, number, index)
    return number


def _string(option: Option, value: object, index: int | None = None) -> str:
    if not isinstance(value, str):
        _fail_type(option, value, index)
    if not value.strip():
        _fail(option, index, "empty", "must not be empty", value=value)
    return value


def _boolean(option: Option, value: object, index: int | None = None) -> bool:
    if not isinstance(value, bool):
        _fail_type(option, value, index)
    return value


def _choice(option: Option, value: object, index: int | None = None) -> str:
    if not isinstance(value, str):
        _fail_type(option, value, index)
    if value not in option.choices:
        allowed = ", ".join(option.choices)
        _fail(
            option,
            index,
            "not_allowed",
            f"{value!r} is not one of: {allowed}",
            hint=f"Allowed values: {allowed}.",
            allowed=list(option.choices),
            value=_shown(value),
        )
    return value


def _years(option: Option, value: object, index: int | None = None) -> str:
    text = _string(option, value, index)
    try:
        return format_years(parse_years(text))
    except YearsError as exc:
        _fail(
            option,
            index,
            exc.reason,
            str(exc),
            hint="Give years as 2024, 1991-2020, 1991- or 2001,2010-2012.",
            expected=_EXPECTED["years"],
            value=_shown(value),
        )


def _path(option: Option, value: object, index: int | None = None) -> str:
    text = os.fspath(value) if isinstance(value, str | os.PathLike) else None
    if not isinstance(text, str):
        _fail_type(option, value, index)
    if not text.strip():
        _fail(option, index, "empty", "must not be empty", value=text)
    if "\0" in text:
        _fail(option, index, "invalid_path", "must not contain a NUL character")
    return text


def _native(option: Option, value: object, where: str) -> Any:
    """Deep copy of a JSON-native value; everything else is a ``wrong_type`` error."""
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        number = float(value)
        if not math.isfinite(number):
            _fail(
                option,
                None,
                "not_finite",
                f"{where} contains a non-finite number ({number})",
                value=str(number),
            )
        return number
    if isinstance(value, list | tuple):
        return [_native(option, item, f"{where}[{i}]") for i, item in enumerate(value)]
    if isinstance(value, Mapping):
        copied: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                _fail(
                    option,
                    None,
                    "wrong_type",
                    f"{where} has a non-string key {_shown(key)!r}",
                    expected="object with string keys",
                    value=_shown(key),
                )
            copied[key] = _native(option, item, f"{where}.{key}")
        return copied
    _fail(
        option,
        None,
        "wrong_type",
        f"{where} holds a value that is not JSON-native: {type(value).__name__}",
        expected="JSON value",
        got=type(value).__name__,
    )


def _object(option: Option, value: object, index: int | None = None) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        _fail_type(option, value, index)
    converted: dict[str, Any] = _native(option, value, _label(option, index))
    return converted


def _items(option: Option, value: object) -> Sequence[object]:
    if not isinstance(value, list | tuple):
        _fail_type(option, value)
    if not value:
        _fail(option, None, "empty", "must not be an empty list")
    return value


def _number_list(
    option: Option, value: object, index: int | None = None
) -> list[float]:
    return [_number(option, item, i) for i, item in enumerate(_items(option, value))]


def _number_or_list(
    option: Option, value: object, index: int | None = None
) -> float | list[float]:
    if isinstance(value, list | tuple):
        return _number_list(option, value)
    return _number(option, value)


def _string_list(option: Option, value: object, index: int | None = None) -> list[str]:
    return [_string(option, item, i) for i, item in enumerate(_items(option, value))]


def _object_list(
    option: Option, value: object, index: int | None = None
) -> list[dict[str, Any]]:
    return [_object(option, item, i) for i, item in enumerate(_items(option, value))]


_NORMALIZERS: Final[Mapping[str, Callable[..., Any]]] = {
    "number": _number,
    "integer": _integer,
    "string": _string,
    "boolean": _boolean,
    "choice": _choice,
    "number_list": _number_list,
    "number_or_list": _number_or_list,
    "string_list": _string_list,
    "object_list": _object_list,
    "years": _years,
    "path": _path,
    "object": _object,
}


# --- declarations ---------------------------------------------------------------------


@dataclass(frozen=True)
class Effects:
    """What a command does to the outside world (AGI-2.2 ``effects``).

    Attributes
    ----------
    read_only : bool
        The command changes nothing.
    writes : {"none", "add", "replace", "delete"}
        Kind of write; ``"replace"`` for a command that writes a file and replaces
        an existing one with ``force``.
    idempotent : bool
        Calling it again with the same options gives the same state.
    network : bool
        The command uses the network.
    destructive : bool
        The command can replace or delete existing data.
    """

    read_only: bool
    writes: Literal["none", "add", "replace", "delete"]
    idempotent: bool
    network: bool
    destructive: bool


@dataclass(frozen=True)
class MergedOptions:
    """Former options that one option of the command replaces together.

    A call that gives any of them gives the option (Nogat AGI-3.20): each value is
    checked by its own declaration, ``merge`` makes the option's value of them, and each
    name gives the notice ``deprecated``.

    Parameters
    ----------
    options : tuple of Option
        The former options as they were declared; none is required.
    merge : callable
        Called with the value of each in order, ``None`` for one that is not given;
        returns the value of the option (:func:`szkarpawa.year_range`).

    Examples
    --------
    >>> first = Option("first_year", "integer", "First year.", "Pierwszy rok.")
    >>> last = Option("last_year", "integer", "Last year.", "Ostatni rok.")
    >>> from szkarpawa import year_range
    >>> years = Option("years", "years", "The years.", "Lata.",
    ...                merges=MergedOptions((first, last), year_range))
    """

    options: tuple[Option, ...]
    merge: Callable[..., object]


@dataclass(frozen=True)
class Option:
    """One option of a command: a keyword argument of its operation.

    The same ``name`` is used in Python, in JSON/MCP input and, as ``--kebab-case``
    (:attr:`flag`), on the command line.

    Parameters
    ----------
    name : str
        ``snake_case`` name; must be a valid Python identifier and not a keyword.
    type : OptionType
        Value type (see the module docstring).
    description : str
        English description, for humans and agents.
    description_pl : str
        Polish translation of ``description`` (the ``i18n.pl`` text).
    required : bool, optional
        The option must be given; incompatible with ``default``.
    default : object, optional
        Default value, only when the underlying API has a documented default;
        ``None`` means "no default" (the operation applies its own).
    choices : tuple of str, optional
        Allowed values; required for ``choice`` and forbidden for other types.
    minimum, maximum : float, optional
        Inclusive bounds of ``number``/``integer``/``number_list``/``number_or_list``
        (per item of a list).
    exclusive_minimum, exclusive_maximum : float, optional
        Exclusive bounds (per item of a list); ``exclusive_minimum`` is not
        combinable with ``minimum``, ``exclusive_maximum`` not with ``maximum``.
    unit : str, optional
        Unit of the value (``"km"``, ``"m/m"``, ``"mm"``, ``"min"``, ``"km2"``,
        ``"m3/s"``...).
    path_role : {"input", "output", "root"}, optional
        Role of a ``path`` option, required for it and forbidden for other types:
        ``"input"`` is read, ``"output"`` is a file or a directory of plain files the
        command writes, ``"root"`` the root of the tool's store it writes into
        (DEV-19.1). A store that a command only reads is an ``"input"``.
    meanings, meanings_pl : Mapping of str to str, optional
        One-line meaning of every allowed value of a ``choice`` option (English,
        Polish); the keys are exactly ``choices``.
    deprecated_names : tuple of str, optional
        Former names of the option (Nogat ECO-101, ADR-0077): a call that gives one is
        taken as giving this option, with the notice ``deprecated``; given beside the
        option it must have the same value (``validation_error``, reason
        ``conflict``). Never listed: the catalog documents, the help, MCP and OpenAPI
        name only :attr:`name`.
    merges : MergedOptions or None, optional
        Former options that together are now this one.
    split : bool, optional
        Whether the command line splits the text of a ``string_list`` at its commas, by
        default ``True``. ``False`` for texts that may hold a comma, such as the lines
        of a data provider: each flag gives one text, or a JSON array all of them
        (AGI-3.12).
    format : {"date", "date-time"} or None, optional
        The form of a ``string`` (AGI-2.3): an ISO 8601 date, or a date-time. It is
        published, and the operation checks the value.

    Raises
    ------
    ValueError
        If the declaration is inconsistent.
    """

    name: str
    type: OptionType
    description: str
    description_pl: str
    required: bool = False
    default: object = None
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: float | None = None
    exclusive_maximum: float | None = None
    unit: str | None = None
    path_role: PathRole | None = None
    meanings: Mapping[str, str] = field(default_factory=dict)
    meanings_pl: Mapping[str, str] = field(default_factory=dict)
    deprecated_names: tuple[str, ...] = ()
    merges: MergedOptions | None = None
    split: bool = True
    format: Literal["date", "date-time"] | None = None

    def __post_init__(self) -> None:
        """Validate the field values."""
        name = self.name
        if (
            not isinstance(name, str)
            or not _OPTION_NAME.fullmatch(name)
            or keyword.iskeyword(name)
        ):
            raise ValueError(
                f"Option name {name!r} must be snake_case and not a Python keyword"
            )
        self._check_declaration()
        if self.default is not None:
            try:
                self.normalize(self.default)
            except InvalidParameterError as exc:
                raise ValueError(
                    f"Option {name!r}: invalid default {self.default!r}: {exc}"
                ) from exc

    def _check_declaration(self) -> None:
        name = self.name

        def bad(problem: str) -> ValueError:
            return ValueError(f"Option {name!r}: {problem}")

        if self.type not in OPTION_TYPES:
            raise bad(f"unknown type {self.type!r}; allowed: {', '.join(OPTION_TYPES)}")
        for field_name in ("description", "description_pl"):
            text = getattr(self, field_name)
            if not isinstance(text, str) or not text.strip():
                raise bad(f"{field_name} must be a non-empty string")
        if self.required and self.default is not None:
            raise bad("a required option cannot have a default")
        if self.type == "choice":
            if not isinstance(self.choices, tuple) or not self.choices:
                raise bad("a choice option needs a non-empty tuple of choices")
            if not all(isinstance(c, str) and c for c in self.choices):
                raise bad("choices must be non-empty strings")
            if len(set(self.choices)) != len(self.choices):
                raise bad("choices must be unique")
            for label, meanings in (
                ("meanings", self.meanings),
                ("meanings_pl", self.meanings_pl),
            ):
                if set(meanings) != set(self.choices):
                    raise bad(f"{label} must give a meaning for every choice")
                if not all(
                    isinstance(text, str) and text.strip() for text in meanings.values()
                ):
                    raise bad(f"{label} must be non-empty strings")
        elif self.choices or self.meanings or self.meanings_pl:
            raise bad("choices and meanings are allowed only for type 'choice'")
        bounds = {
            "minimum": self.minimum,
            "maximum": self.maximum,
            "exclusive_minimum": self.exclusive_minimum,
            "exclusive_maximum": self.exclusive_maximum,
        }
        given = {key: value for key, value in bounds.items() if value is not None}
        if given and self.type not in _NUMERIC_TYPES:
            raise bad(f"{', '.join(given)} are allowed only for numeric types")
        for key, value in given.items():
            if (
                isinstance(value, bool)
                or not isinstance(value, numbers.Real)
                or not math.isfinite(value)
            ):
                raise bad(f"{key} must be a finite number")
        if self.minimum is not None and self.exclusive_minimum is not None:
            raise bad("minimum and exclusive_minimum are mutually exclusive")
        if self.maximum is not None and self.exclusive_maximum is not None:
            raise bad("maximum and exclusive_maximum are mutually exclusive")
        lower = self.minimum if self.minimum is not None else self.exclusive_minimum
        if lower is not None and self.maximum is not None and lower > self.maximum:
            raise bad("the lower bound exceeds maximum")
        upper = self.exclusive_maximum
        if lower is not None and upper is not None and lower >= upper:
            raise bad("the lower bound must be below exclusive_maximum")
        if self.type == "path":
            if self.path_role not in get_args(PathRole):
                raise bad("a path option needs path_role 'input', 'output' or 'root'")
        elif self.path_role is not None:
            raise bad("path_role is allowed only for type 'path'")
        if self.unit is not None and (not isinstance(self.unit, str) or not self.unit):
            raise bad("unit must be a non-empty string")
        old = self.deprecated_names
        if not isinstance(old, tuple) or not all(
            isinstance(item, str)
            and _OPTION_NAME.fullmatch(item)
            and not keyword.iskeyword(item)
            for item in old
        ):
            raise bad("deprecated_names must be a tuple of snake_case names")
        if name in old or len(set(old)) != len(old):
            raise bad("deprecated_names must be unique and other than the name")
        if self.merges is not None and not all(
            isinstance(item, Option) and not item.required and item.type != "path"
            for item in self.merges.options
        ):
            raise bad("merges holds options that are neither required nor paths")
        if not self.split and self.type != "string_list":
            raise bad("only a string_list has split=False")
        if self.format is not None and self.type != "string":
            raise bad("format is allowed only for type 'string'")

    @property
    def flag(self) -> str:
        """str: command-line flag, ``--kebab-case`` of :attr:`name`."""
        return "--" + self.name.replace("_", "-")

    @property
    def names(self) -> tuple[str, ...]:
        """Tuple of str: :attr:`name` and :attr:`deprecated_names`."""
        return (self.name, *self.deprecated_names)

    @property
    def former(self) -> tuple[Option, ...]:
        """Tuple of Option: a declaration of each former option this one replaces.

        This option under each of :attr:`deprecated_names`, then those it
        :attr:`merges`.
        """
        renamed = tuple(
            replace(
                self,
                name=old,
                required=False,
                default=None,
                deprecated_names=(),
                merges=None,
            )
            for old in self.deprecated_names
        )
        return renamed if self.merges is None else (*renamed, *self.merges.options)

    @property
    def deprecated_flags(self) -> tuple[str, ...]:
        """Tuple of str: the command-line flags of :attr:`former`."""
        return tuple(option.flag for option in self.former)

    @property
    def short_flag(self) -> str | None:
        """Str or None: the short command-line flag, ``-o`` of ``output_dir``.

        AGI-3.4 reserves ``-o`` as the short form of ``--output-dir`` and of no other
        option, so no other option has one.
        """
        return "-o" if self.name == "output_dir" else None

    @property
    def writes(self) -> bool:
        """bool: the command writes there (``path_role`` ``output`` or ``root``)."""
        return self.path_role in ("output", "root")

    def describe(self, lang: Lang = "en") -> str:
        """Return the description in ``lang``.

        Parameters
        ----------
        lang : {"pl", "en"}, optional
            Language of the text.

        Returns
        -------
        str
            ``description`` for ``"en"``, ``description_pl`` for ``"pl"``.
        """
        return self.description_pl if lang == "pl" else self.description

    def normalize(self, value: object) -> Any:
        """Validate one value and return its normalized form.

        Parameters
        ----------
        value : object
            JSON-native value of the option (``None`` is handled by the caller).

        Returns
        -------
        object
            Normalized value (see the module docstring for the type table).

        Raises
        ------
        InvalidParameterError
            If the value has the wrong type or violates a bound, the choices or an
            emptiness rule. ``details`` hold ``option``, ``reason`` (``wrong_type``,
            ``not_finite``, ``out_of_range`` with the bound, ``not_allowed``,
            ``empty``, ``invalid_path``), the offending ``value`` and, for list
            items, the ``index``.
        """
        return _NORMALIZERS[self.type](self, value)

    def json_schema(self, lang: Lang = "en", *, tool: str) -> dict[str, Any]:
        """Describe the option as a JSON Schema (2020-12) property.

        Parameters
        ----------
        lang : {"pl", "en"}, optional
            Language of the ``description``.
        tool : str
            Name of the tool, the prefix of the keywords of its own
            (``x-<tool>-type``).

        Returns
        -------
        dict
            Property schema: ``type`` (``anyOf`` number/array for
            ``number_or_list``) and constraints (``minimum``, ``maximum``,
            ``exclusiveMinimum``, ``exclusiveMaximum``, ``enum``, ``minItems``,
            ``uniqueItems``...),
            ``description`` (with the unit in brackets when the text does not name
            it), ``default`` and for paths ``x-<tool>-type`` (and
            ``x-<tool>-writes``).
        """
        schema: dict[str, Any] = {}
        bounds: dict[str, Any] = {}
        if self.minimum is not None:
            bounds["minimum"] = self.minimum
        if self.maximum is not None:
            bounds["maximum"] = self.maximum
        if self.exclusive_minimum is not None:
            bounds["exclusiveMinimum"] = self.exclusive_minimum
        if self.exclusive_maximum is not None:
            bounds["exclusiveMaximum"] = self.exclusive_maximum
        if self.type in ("number", "integer"):
            schema = {"type": self.type, **bounds}
        elif self.type == "string":
            schema = {"type": "string", "minLength": 1}
            if self.format is not None:
                schema["format"] = self.format
        elif self.type == "years":
            schema = {"type": "string", "pattern": YEARS_PATTERN}
        elif self.type == "boolean":
            schema = {"type": "boolean"}
        elif self.type == "choice":
            schema = {"type": "string", "enum": list(self.choices)}
        elif self.type == "number_list":
            schema = {
                "type": "array",
                "items": {"type": "number", **bounds},
                "minItems": 1,
            }
        elif self.type == "number_or_list":
            schema = {
                "anyOf": [
                    {"type": "number", **bounds},
                    {
                        "type": "array",
                        "items": {"type": "number", **bounds},
                        "minItems": 1,
                        "uniqueItems": True,
                    },
                ]
            }
        elif self.type == "string_list":
            schema = {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 1,
            }
        elif self.type == "object_list":
            schema = {"type": "array", "items": {"type": "object"}, "minItems": 1}
        elif self.type == "path":
            schema = {"type": "string", "minLength": 1, f"x-{tool}-type": "path"}
            if self.writes:
                schema[f"x-{tool}-writes"] = True
        else:
            schema = {"type": "object"}
        text = self.describe(lang)
        if self.unit is not None and f"[{self.unit}]" not in text:
            text = f"{text} [{self.unit}]"
        schema["description"] = text
        if self.default is not None:
            schema["default"] = copy.deepcopy(self.normalize(self.default))
        return schema


@dataclass(frozen=True)
class RangeCheck:
    """A typical range that a command checks, served as its ``typical_ranges``.

    The bounds, the unit and the source are those of the tool's table of typical
    ranges (``Tool.ranges``, a tuple of :class:`~szkarpawa.TypicalRange`); the
    declaration says where the command takes the value from.

    Parameters
    ----------
    method, parameter : str
        The range, a key of the tool's table.
    inputs : tuple of str, optional
        The options of the command, or the fields of a record it takes in an
        ``object`` option (a watershed), the value is taken from, first choice
        first; empty for a value the command derives.
    result : str or None, optional
        The field of the result that holds the value, for a value that is not an
        input (the length of a record).
    """

    method: str
    parameter: str
    inputs: tuple[str, ...] = ()
    result: str | None = None


@dataclass(frozen=True)
class RestRoute:
    """The route of a command on its tool's server (``rest`` of commands-1, AGI-6.1).

    Attributes
    ----------
    method : {"GET", "POST"}
        ``GET`` when every option the server takes is a scalar a URL query carries,
        ``POST`` (a JSON object of the options) otherwise; both are read-only.
    path : str
        ``/api/v1/<group>/<verb>``.
    key : bool
        A run needs the server's key ``X-API-Key`` (AGI-6.8).
    """

    method: Literal["GET", "POST"]
    path: str
    key: bool

    def to_dict(self) -> dict[str, Any]:
        """Return ``{"method", "path", "key"}``."""
        return {"method": self.method, "path": self.path, "key": self.key}


@dataclass(frozen=True)
class Command:
    """One catalog command: a public function of a tool.

    Parameters
    ----------
    name : str
        ``"<group> <command>"``, lowercase, e.g. ``"tc kirpich"`` or
        ``"stats flood-frequency"``.
    operation_id : str
        MCP tool name; must equal the tool's name, ``_`` and ``name`` with spaces and
        hyphens replaced by underscores (``"hydrolog_tc_kirpich"``,
        :func:`operation_id_of`). Its prefix is :attr:`tool`.
    summary, summary_pl : str
        One-line summary (English, Polish), at most 100 characters (DOC-1.7).
    description, description_pl : str
        Longer text for agents, including the method and literature (English,
        Polish).
    function : str
        Dotted path of the operation, e.g. ``"hydrolog.operations.tc_kirpich"``;
        imported lazily by ``run_command`` and called with keyword arguments named
        like the options.
    options : tuple of Option
        Options in catalog order; names are unique.
    one_of : tuple of tuple of str, optional
        Alternative option groups; exactly one group must be given completely.
    at_most_one : tuple of tuple of str, optional
        Groups of options of which at most one is given. ``root`` and ``output_dir``
        of one command always are such a group (DEV-19.1), declared or not.
    result_schema : str
        Id of the domain document in the ``result`` of the envelope
        (``"<tool>-<group>-<command>/1"``), with the prefix of :attr:`operation_id`.
    cardinality : {"single", "bounded", "unbounded"}, optional
        Size class of the result (AGI-2.2).
    rules, rules_pl : tuple of str, optional
        Short imperative rules for agents (English, Polish).
    typical_ranges : tuple of RangeCheck, optional
        The typical ranges the command checks; a value outside one is a notice.
    errors : tuple of str, optional
        Registry codes the command can raise besides ``internal_error``.
    core : bool, optional
        The command belongs to the ``core`` family of MCP tools (at most 10).
    agent_tool : bool, optional
        The command is a tool for agents (default): an MCP tool and a line of the
        command index of the agent guides. ``False`` for a command that a person
        starts, such as a GUI server, which serves until it is stopped; it stays in
        ``commands list`` and ``commands schema``, but has no MCP family.
    network : bool, optional
        The command uses the network; every other command runs offline. It is
        ``effects.network`` and the ``openWorldHint`` of its MCP tool, and its tool's
        server answers it from a cache of the provider (AGI-6.8).
    long : bool, optional
        A run can outlast a request (``long`` of commands-1, AGI-6.10): the tool's
        server also serves it as a job, ``nogat-job/1``.
    rest_key : bool or None, optional
        Whether a run on the tool's server needs its key ``X-API-Key`` (``rest.key``,
        AGI-6.8): true for a command the server keeps for its operator. ``None``
        (default) is false: a write to an option with ``path_role`` is refused by the
        server, so it serves such a command read-only.
    served : bool, optional
        The tool's server serves the command (default); ``False`` gives ``rest``
        ``null``, for a command whose inputs are files with no inline form or that
        starts a server itself.
    example_results : tuple of Mapping, optional
        Excerpt of the result of each example, in the order of ``examples``.
    examples : tuple of Mapping, optional
        Example option sets (valid inputs of the command).
    deprecated_names : tuple of str, optional
        Former names of the command in its group (Nogat ECO-101): each still runs it,
        with the notice ``deprecated``, on the command line, as an MCP tool (its
        former ``operation_id``, :attr:`deprecated_operation_ids`) and at its former
        route (:attr:`deprecated_routes`). ``commands list``, the MCP tool list,
        OpenAPI and the agent guides name only :attr:`name`.
    deprecated_result_fields : tuple of (str, str), optional
        Pairs ``(old, new)``: the result document also carries the field ``old``, right
        after ``new`` and with its value, for the readers of a former name.
    computation_version : int, optional
        The computation version of the command (Nogat CMP-2.9), 1 by default: raised
        whenever its result or error for the same input and options can change (a
        formula, a default, input handling, a dependency's numerics, a new output
        field), never for a new option whose default keeps today's result. Published
        in ``commands list``, ``commands schema`` and every envelope.
    replaced_by : str or None, optional
        The command of another program that replaces this one, as its command line
        names it, ``"<program> <group> <verb>"`` (``"statystyk series frequency"``;
        Nogat ECO-108): the command still runs by its name, its ``operation_id`` and
        its route, each envelope carrying the notice ``deprecated`` that names
        ``replaced_by`` and the tool's ``removed_in``, but no listing names it
        (:meth:`~szkarpawa.Tool.listed_commands`). ``None`` (default): the command is
        the tool's own. A command of the same tool is renamed by
        :attr:`deprecated_names`, not replaced.

    Raises
    ------
    ValueError
        If the declaration is inconsistent.
    """

    name: str
    operation_id: str
    summary: str
    summary_pl: str
    description: str
    description_pl: str
    function: str
    options: tuple[Option, ...]
    one_of: tuple[tuple[str, ...], ...] = ()
    examples: tuple[Mapping[str, object], ...] = ()
    result_schema: str = ""
    cardinality: Cardinality = "single"
    rules: tuple[str, ...] = ()
    rules_pl: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    core: bool = False
    agent_tool: bool = True
    example_results: tuple[Mapping[str, object], ...] = ()
    typical_ranges: tuple[RangeCheck, ...] = ()
    network: bool = False
    long: bool = False
    rest_key: bool | None = None
    served: bool = True
    deprecated_names: tuple[str, ...] = ()
    deprecated_result_fields: tuple[tuple[str, str], ...] = ()
    computation_version: int = 1
    replaced_by: str | None = None
    at_most_one: tuple[tuple[str, ...], ...] = ()

    def __post_init__(self) -> None:
        """Validate the field values."""

        def bad(problem: str) -> ValueError:
            return ValueError(f"Command {self.name!r}: {problem}")

        if not isinstance(self.name, str) or not _COMMAND_NAME.fullmatch(self.name):
            raise bad(
                "name must be '<group> <command>' in lowercase "
                "(letters, digits, hyphens inside the command)"
            )
        tool = self.tool
        if not TOOL_NAME.fullmatch(tool) or self.operation_id != operation_id_of(
            tool, self.name
        ):
            raise bad(
                "operation_id must be '<tool>_' and the name in snake_case, e.g. "
                f"{operation_id_of('tool', self.name)!r}; got {self.operation_id!r}"
            )
        for field_name in ("summary", "summary_pl"):
            text = getattr(self, field_name)
            if not isinstance(text, str) or not text.strip() or "\n" in text:
                raise bad(f"{field_name} must be a non-empty single line")
            if len(text) > SUMMARY_MAX_CHARS:
                raise bad(f"{field_name} is longer than {SUMMARY_MAX_CHARS} characters")
        for field_name in ("description", "description_pl"):
            text = getattr(self, field_name)
            if not isinstance(text, str) or not text.strip():
                raise bad(f"{field_name} must be a non-empty string")
        schema = _RESULT_SCHEMA.fullmatch(self.result_schema)
        if schema is None or schema.group(1) != tool:
            raise bad(
                f"result_schema must look like '{tool}-<kind>/<n>', got "
                f"{self.result_schema!r}"
            )
        version = self.computation_version
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise bad(f"computation_version must be an integer >= 1, got {version!r}")
        if len(self.operation_id) > TOOL_NAME_MAX_CHARS:
            raise bad(f"operation_id is longer than {TOOL_NAME_MAX_CHARS} characters")
        if not isinstance(self.function, str) or not _FUNCTION_PATH.fullmatch(
            self.function
        ):
            raise bad("function must be a dotted path 'package.module.function'")
        for field_name in (
            "options",
            "one_of",
            "examples",
            "rules",
            "rules_pl",
            "errors",
            "example_results",
            "typical_ranges",
        ):
            if not isinstance(getattr(self, field_name), tuple):
                raise bad(f"{field_name} must be a tuple")
        if len(self.rules) != len(self.rules_pl):
            raise bad("rules and rules_pl must have the same number of entries")
        if not self.examples:
            raise bad("at least one example is required")
        if len(self.example_results) != len(self.examples):
            raise bad("example_results must hold one excerpt per example")
        if not all(isinstance(item, Mapping) for item in self.example_results):
            raise bad("each example result must be a mapping")
        unknown_errors = sorted(set(self.errors) - set(ERROR_CODE_NAMES))
        if unknown_errors or len(set(self.errors)) != len(self.errors):
            raise bad(f"errors must be unique registry codes, got {list(self.errors)}")
        if self.core and not self.agent_tool:
            raise bad("a command of the core family must be an agent tool")
        for flag in ("long", "served"):
            if not isinstance(getattr(self, flag), bool):
                raise bad(f"{flag} must be a boolean")
        if self.rest_key is not None and not isinstance(self.rest_key, bool):
            raise bad("rest_key must be a boolean or None")
        if not self.served and (self.long or self.rest_key is not None):
            raise bad("a command the server does not serve has no long or rest_key")
        budget = len(self.mcp_description)
        if budget > MCP_DESCRIPTION_MAX_CHARS:
            raise bad(
                f"summary, description and rules take {budget} characters as an MCP "
                f"tool's description, which allows {MCP_DESCRIPTION_MAX_CHARS}"
            )
        if not all(isinstance(option, Option) for option in self.options):
            raise bad("options must hold Option instances")
        names = [option.name for option in self.options]
        if len(set(names)) != len(names):
            raise bad("option names must be unique")
        every = names + [old.name for option in self.options for old in option.former]
        if len(set(every)) != len(every):
            raise bad("the deprecated names of the options must be unique names")
        self._check_deprecated(bad)
        self._check_one_of(names, bad)
        self._check_at_most_one(names, bad)
        check = next((o for o in self.options if o.name == "check"), None)
        if check is not None and check.type != "boolean":
            raise bad("the option 'check' must be a boolean (it asks for the plan)")
        if self.writes and check is None:
            raise bad("a command that writes a file needs the option 'check'")
        for number, example in enumerate(self.examples):
            if not isinstance(example, Mapping):
                raise bad(f"example #{number} must be a mapping")
            unknown = sorted(set(example) - set(names))
            if unknown:
                raise bad(f"example #{number} uses unknown options: {unknown}")
        self._check_typical_ranges(names, bad)

    def _check_deprecated(self, bad: Callable[[str], ValueError]) -> None:
        old = self.deprecated_names
        if not isinstance(old, tuple) or not all(
            isinstance(item, str) and _COMMAND_NAME.fullmatch(item) for item in old
        ):
            raise bad("deprecated_names must be a tuple of command names")
        if self.name in old or len(set(old)) != len(old):
            raise bad("deprecated_names must be unique and other than the name")
        if any(item.split(" ", 1)[0] != self.group for item in old):
            raise bad("a deprecated name must be in the group of the command")
        if any(
            len(operation_id_of(self.tool, item)) > TOOL_NAME_MAX_CHARS for item in old
        ):
            raise bad(f"a deprecated operation_id exceeds {TOOL_NAME_MAX_CHARS} chars")
        fields = self.deprecated_result_fields
        if not isinstance(fields, tuple) or not all(
            isinstance(pair, tuple)
            and len(pair) == 2
            and all(isinstance(item, str) and item for item in pair)
            and pair[0] != pair[1]
            for pair in fields
        ):
            raise bad("deprecated_result_fields must be a tuple of (old, new) names")
        replacement = self.replaced_by
        if replacement is None:
            return
        found = (
            _REPLACEMENT.fullmatch(replacement)
            if isinstance(replacement, str)
            else None
        )
        if found is None:
            raise bad(
                "replaced_by must be '<program> <group> <command>' in lowercase, got "
                f"{replacement!r}"
            )
        if found.group(1) == self.tool:
            raise bad(
                "replaced_by must name another program: a command of the same tool is "
                "renamed by deprecated_names"
            )

    def _check_typical_ranges(
        self, names: list[str], bad: Callable[[str], ValueError]
    ) -> None:
        records = any(option.type == "object" for option in self.options)
        for check in self.typical_ranges:
            if not isinstance(check, RangeCheck):
                raise bad("typical_ranges must hold RangeCheck instances")
            # The fields of a record (an object option) are not options of the command
            unknown = [name for name in check.inputs if name not in names]
            if unknown and not records:
                raise bad(f"typical range inputs are not options: {unknown}")

    def _check_one_of(self, names: list[str], bad: Callable[[str], ValueError]) -> None:
        if not self.one_of:
            return
        if len(self.one_of) < 2:
            raise bad("one_of needs at least two alternative groups")
        required = {option.name for option in self.options if option.required}
        for group in self.one_of:
            if not isinstance(group, tuple) or not group:
                raise bad("each one_of group must be a non-empty tuple")
            if len(set(group)) != len(group):
                raise bad(f"one_of group {group} repeats an option")
            unknown = [name for name in group if name not in names]
            if unknown:
                raise bad(f"one_of group {group} uses unknown options: {unknown}")
            overlap = sorted(required.intersection(group))
            if overlap:
                raise bad(f"required options cannot be part of one_of: {overlap}")

    def _check_at_most_one(
        self, names: list[str], bad: Callable[[str], ValueError]
    ) -> None:
        groups = self.at_most_one
        if not isinstance(groups, tuple) or not all(
            isinstance(group, tuple) and len(group) > 1 and set(group) <= set(names)
            for group in groups
        ):
            raise bad("at_most_one holds groups of two options of the command or more")
        if len({name for group in groups for name in group}) != sum(map(len, groups)):
            raise bad("an option belongs to one group of at_most_one")

    @property
    def exclusive(self) -> tuple[tuple[str, ...], ...]:
        """Tuple of tuple of str: :attr:`at_most_one` with the group of the targets."""
        names = {option.name for option in self.options}
        grouped = {
            name for group in (*self.at_most_one, *self.one_of) for name in group
        }
        if names >= TARGETS and not TARGETS & grouped:
            return (*self.at_most_one, tuple(sorted(TARGETS, reverse=True)))
        return self.at_most_one

    @property
    def mcp_description(self) -> str:
        """str: the description of its MCP tool: summary, description and rules.

        English, the parts a blank line apart (AGI-5.3).
        """
        parts = [self.summary, self.description]
        if self.rules:
            parts.append(" ".join(self.rules))
        return "\n\n".join(parts)

    @property
    def writes(self) -> bool:
        """bool: the command writes (an option has ``path_role`` output or root)."""
        return any(option.writes for option in self.options)

    @property
    def effects(self) -> Effects:
        """Effects: what the command does to the outside world (AGI-2.2).

        A plain file can be replaced (``force``); a store only grows (DEV-19.9).
        """
        plain = any(option.path_role == "output" for option in self.options)
        return Effects(
            read_only=not self.writes,
            writes="replace" if plain else "add" if self.writes else "none",
            idempotent=True,
            network=self.network,
            destructive=plain,
        )

    @property
    def check(self) -> str | None:
        """Return the command that plans this one (itself, with ``check``) or None.

        A command plans itself when it has the boolean option ``check``: every command
        that writes a file, and ``gui serve``, whose plan is the address it would
        serve on.
        """
        return self.name if any(o.name == "check" for o in self.options) else None

    @property
    def rest(self) -> RestRoute | None:
        """Return the route of the command on its tool's server, or None.

        ``None`` for a command the server does not serve (:attr:`served`). The server
        refuses every option with ``path_role`` (AGI-6.1), so the method looks at the
        other options only: ``GET`` when each is a scalar (:data:`SCALAR_TYPES`),
        ``POST`` when one is a list or an object, which a URL cannot carry.
        """
        if not self.served:
            return None
        scalar = all(
            option.type in SCALAR_TYPES
            for option in self.options
            if option.path_role is None
        )
        return RestRoute(
            method="GET" if scalar else "POST",
            path=f"{API_BASE}/{self.group}/{self.subcommand}",
            key=bool(self.rest_key),
        )

    @property
    def deprecated_operation_ids(self) -> tuple[str, ...]:
        """Tuple of str: the former MCP tool names, of :attr:`deprecated_names`."""
        return tuple(operation_id_of(self.tool, old) for old in self.deprecated_names)

    @property
    def deprecated_routes(self) -> tuple[RestRoute, ...]:
        """Tuple of RestRoute: the former routes, of :attr:`deprecated_names`.

        Each has the method and key of :attr:`rest`; none for a command the server does
        not serve.
        """
        route = self.rest
        if route is None:
            return ()
        return tuple(
            RestRoute(
                method=route.method,
                path=f"{API_BASE}/{old.replace(' ', '/')}",
                key=route.key,
            )
            for old in self.deprecated_names
        )

    @property
    def families(self) -> tuple[str, ...]:
        """Return the MCP tool families: the group, and ``core`` where it applies.

        A command that is not an agent tool (:attr:`agent_tool`) has none.
        """
        if not self.agent_tool:
            return ()
        return (self.group, "core") if self.core else (self.group,)

    @property
    def tool(self) -> str:
        """str: the tool's name, the prefix of :attr:`operation_id` (``"hydrolog"``)."""
        operation_id = self.operation_id
        if not isinstance(operation_id, str):
            return ""
        suffix = "_" + str(self.name).replace(" ", "_").replace("-", "_")
        if operation_id.endswith(suffix):
            return operation_id[: -len(suffix)]
        return operation_id.split("_", 1)[0]

    @property
    def group(self) -> str:
        """str: first word of :attr:`name` (``"tc"``)."""
        return self.name.split(" ", 1)[0]

    @property
    def subcommand(self) -> str:
        """str: second word of :attr:`name` (``"kirpich"``)."""
        return self.name.split(" ", 1)[1]

    def option(self, name: str) -> Option:
        """Return the option called ``name``.

        Parameters
        ----------
        name : str
            Option name.

        Returns
        -------
        Option
            The declared option.

        Raises
        ------
        KeyError
            If the command has no such option.
        """
        for option in self.options:
            if option.name == name:
                return option
        raise KeyError(name)

    def current_options(
        self, options: Mapping[str, object]
    ) -> tuple[dict[str, object], tuple[tuple[str, str], ...]]:
        """Return the options under their current names and the former names used.

        A value given under a former name of an option (:attr:`Option.deprecated_names`,
        Nogat ECO-101) is the option's value, and the former options it
        :attr:`~Option.merges` make its value; given beside the option, the two values
        must be equal. Other keys are kept as given.

        Parameters
        ----------
        options : Mapping
            Option values by name, current or former.

        Returns
        -------
        dict
            The options under their current names.
        tuple of (str, str)
            Each former name used, with the current name that replaces it.

        Raises
        ------
        InvalidParameterError
            If a former and the current name give different values
            (``details.reason`` ``conflict``, ``details.option`` the former name,
            ``details.replacement`` the current one).

        Examples
        --------
        >>> b = Option("b", "number", "B.", "B.", deprecated_names=("addend",))
        >>> command = Command(
        ...     name="calc add", operation_id="toy_calc_add", summary="Add.",
        ...     summary_pl="Dodaj.", description="Add.", description_pl="Dodaj.",
        ...     function="toy.add", result_schema="toy-calc-add/1", options=(b,),
        ...     examples=({"b": 1},), example_results=({},),
        ... )
        >>> command.current_options({"addend": 2})
        ({'b': 2}, (('addend', 'b'),))
        """
        renamed = dict(options)
        former: list[tuple[str, str]] = []

        def take(option: Option, old: str, value: object) -> None:
            current = renamed.get(option.name)
            if current is not None and option.normalize(current) != option.normalize(
                value
            ):
                raise InvalidParameterError(
                    f"Options {old!r} and {option.name!r} of command "
                    f"{self.name!r} give different values; {old!r} is the "
                    f"deprecated name of {option.name!r}",
                    details={
                        "option": old,
                        "reason": "conflict",
                        "replacement": option.name,
                    },
                    hint=f"Give only {option.name!r}.",
                )
            renamed[option.name] = value

        for option in self.options:
            for old in option.deprecated_names:
                value = renamed.pop(old, None)
                if value is not None:
                    take(option, old, value)
                    former.append((old, option.name))
            if option.merges is None:
                continue
            parts = option.merges.options
            given = {part.name: renamed.pop(part.name, None) for part in parts}
            used = [name for name, value in given.items() if value is not None]
            if used:
                values = [
                    None
                    if (value := given[part.name]) is None
                    else part.normalize(value)
                    for part in parts
                ]
                take(option, used[0], option.merges.merge(*values))
                former.extend((name, option.name) for name in used)
        return renamed, tuple(former)

    def summarize(self, lang: Lang = "en") -> str:
        """Return the one-line summary in ``lang``."""
        return self.summary_pl if lang == "pl" else self.summary

    def describe(self, lang: Lang = "en") -> str:
        """Return the long description in ``lang``."""
        return self.description_pl if lang == "pl" else self.description
