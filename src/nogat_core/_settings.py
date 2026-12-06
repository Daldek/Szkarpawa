"""Shared user settings of the Nogat tools (DEV-18.1): file, environment, defaults.

A setting comes from the first of: the command-line option, the environment variable
(``<TOOL>_<KEY>`` before ``NOGAT_<KEY>``), ``nogat.toml`` (section ``[<tool>]`` before
``[nogat]``) and the built-in default. The file is ``nogat.toml`` in the user
configuration directory (``platformdirs.user_config_path("nogat")``) or the path in
``NOGAT_CONFIG``; it is read with ``tomllib`` and every tool works without it.

The framework knows six settings of every tool: ``lang`` (language of human-readable
output), ``log_level`` (verbosity of the CLI log on stderr), ``data_dir`` (the shared
data directory, DEV-18.2), ``state_dir`` (the shared state directory: a server writes
its logs to ``<state_dir>/<tool>/logs``, Nogat DEV-12.6), and ``request_limit`` and
``request_window`` (the requests a public server answers per client address in a
window of that many seconds, Nogat DEV-15.9). Credentials come from the environment
only (DEV-18.4): the key of a tool's server is ``<TOOL>_API_KEY`` or the file that
``<TOOL>_API_KEY_FILE`` names (:func:`api_key`); a tool's other keys are read the same
way (:func:`secret`). The deployment's tables ``gui`` (DEV-15.4) and ``operator``
(DEV-15.7) of ``[nogat]`` are read by :func:`gui_addresses` and
:func:`operator_table`.
"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

import platformdirs

__all__ = [
    "DEFAULTS",
    "KEYS",
    "Setting",
    "api_key",
    "api_key_names",
    "config_path",
    "credentials",
    "default_data_dir",
    "default_state_dir",
    "gui_addresses",
    "load_file",
    "operator_table",
    "resolve_setting",
    "secret",
]

KEYS: Final = (
    "lang",
    "log_level",
    "data_dir",
    "state_dir",
    "request_limit",
    "request_window",
)
"""Names of the settings every tool has."""
DEFAULTS: Final[Mapping[str, str]] = {
    "lang": "pl",
    "log_level": "warning",
    "request_limit": "300",
    "request_window": "60",
}
"""Built-in default of each setting but the directories (:func:`default_data_dir`,
:func:`default_state_dir`)."""
_PATHS: Final = frozenset({"data_dir", "state_dir"})
"""The settings that are directories: ``~`` expanded, case kept."""
_COUNTS: Final[Mapping[str, int]] = {
    "request_limit": 1_000_000,
    "request_window": 86_400,
}
"""The settings that are whole numbers, each with its largest value (at least 1)."""

SettingSource = Literal["option", "environment", "file", "default"]


@dataclass(frozen=True)
class Setting:
    """One setting with its value and where the value comes from.

    Attributes
    ----------
    key : str
        Name of the setting.
    value : str
        Effective value.
    source : {"option", "environment", "file", "default"}
        Where the value comes from.
    detail : str or None
        The environment variable, the ``[section]`` of the file or the option that
        gave the value; ``None`` for the default.
    """

    key: str
    value: str
    source: SettingSource
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return ``{"key", "value", "source", "detail"}``."""
        return {
            "key": self.key,
            "value": self.value,
            "source": self.source,
            "detail": self.detail,
        }


def config_path(environ: Mapping[str, str] | None = None) -> Path:
    """Return the path of ``nogat.toml`` (``NOGAT_CONFIG`` or the user config dir).

    Parameters
    ----------
    environ : Mapping, optional
        Environment to read; defaults to ``os.environ``.

    Returns
    -------
    pathlib.Path
        The path; the file need not exist.
    """
    source = os.environ if environ is None else environ
    given = source.get("NOGAT_CONFIG", "").strip()
    if given:
        return Path(given).expanduser()
    return Path(platformdirs.user_config_path("nogat")) / "nogat.toml"


def load_file(path: Path) -> dict[str, Any]:
    """Read ``nogat.toml``; a file that cannot be used is an empty configuration.

    Parameters
    ----------
    path : pathlib.Path
        The file.

    Returns
    -------
    dict
        The parsed TOML, or ``{}`` when the file is missing, unreadable, not UTF-8 or
        not valid TOML (a broken settings file must not stop a calculation).
    """
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def default_data_dir() -> str:
    """Return the default ``data_dir``: the user data directory of ``nogat`` (DEV-18.2).

    Returns
    -------
    str
        ``platformdirs.user_data_path("nogat")``, e.g. ``~/.local/share/nogat``.
    """
    return str(platformdirs.user_data_path("nogat"))


def default_state_dir() -> str:
    """Return the default ``state_dir``: the user state directory of ``nogat``.

    Returns
    -------
    str
        ``platformdirs.user_state_path("nogat")``, e.g. ``~/.local/state/nogat``.
    """
    return str(platformdirs.user_state_path("nogat"))


def _normalize(key: str, raw: object) -> str | None:
    """Return the value of ``key`` from ``raw``, or ``None`` when it is not usable."""
    if key in _COUNTS:
        return _count(raw, _COUNTS[key])
    if not isinstance(raw, str) or not raw.strip():
        return None
    if key in _PATHS:
        return str(Path(raw.strip()).expanduser())
    value = raw.strip().lower()
    if key == "lang":
        language = re.split(r"[_.\-@]", value, maxsplit=1)[0]
        return language if language in ("pl", "en") else None
    if key == "log_level":
        return value if value in ("debug", "info", "warning", "error") else None
    return value


def _count(raw: object, maximum: int) -> str | None:
    """Return a whole number of 1 to ``maximum`` as text: a TOML integer or digits."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text.isascii() or not text.isdigit():
            return None
        raw = int(text)
    if not isinstance(raw, int) or not 1 <= raw <= maximum:
        return None
    return str(raw)


def resolve_setting(
    key: str,
    *,
    tool: str,
    explicit: str | None = None,
    environ: Mapping[str, str] | None = None,
    file_data: Mapping[str, Any] | None = None,
) -> Setting:
    """Resolve one setting of a tool by the order of DEV-18.1.

    Parameters
    ----------
    key : str
        One of :data:`KEYS`.
    tool : str
        Name of the tool: ``<TOOL>_<KEY>`` and ``[<tool>]`` come before the shared
        ``NOGAT_<KEY>`` and ``[nogat]``.
    explicit : str, optional
        The value of the command-line option, already validated by the caller.
    environ : Mapping, optional
        Environment to read; defaults to ``os.environ``.
    file_data : Mapping, optional
        Parsed ``nogat.toml``; defaults to the file at :func:`config_path`.

    Returns
    -------
    Setting
        The effective value and its source. An environment variable or file value
        that is not valid for the key is ignored, as an ambient setting should not
        stop a calculation.

    Raises
    ------
    KeyError
        If ``key`` is not one of :data:`KEYS`.
    """
    if key not in KEYS:
        raise KeyError(key)
    if explicit is not None:
        return Setting(key, explicit, "option", f"--{key.replace('_', '-')}")
    source = os.environ if environ is None else environ
    for prefix in (tool.upper(), "NOGAT"):
        name = f"{prefix}_{key.upper()}"
        value = _normalize(key, source.get(name))
        if value is not None:
            return Setting(key, value, "environment", name)
    data = load_file(config_path(source)) if file_data is None else file_data
    for section in (tool, "nogat"):
        table = data.get(section)
        if isinstance(table, Mapping):
            value = _normalize(key, table.get(key))
            if value is not None:
                return Setting(key, value, "file", f"[{section}] {key}")
    defaults = {"data_dir": default_data_dir, "state_dir": default_state_dir}
    default = defaults[key]() if key in defaults else DEFAULTS[key]
    return Setting(key, default, "default")


def api_key_names(tool: str) -> tuple[str, str]:
    """Return the variables of the key of a tool's server.

    Parameters
    ----------
    tool : str
        Name of the tool.

    Returns
    -------
    tuple of str
        ``<TOOL>_API_KEY`` and ``<TOOL>_API_KEY_FILE`` (AGI-6.8, DEV-18.4).

    Examples
    --------
    >>> api_key_names("hydrolog")
    ('HYDROLOG_API_KEY', 'HYDROLOG_API_KEY_FILE')
    """
    prefix = tool.upper()
    return f"{prefix}_API_KEY", f"{prefix}_API_KEY_FILE"


def credentials(
    names: Iterable[str], environ: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    """Return each credential variable and whether it is set (DEV-18.6).

    Parameters
    ----------
    names : iterable of str
        The variables, in the order ``config show`` lists them.
    environ : Mapping, optional
        Environment to read; defaults to ``os.environ``.

    Returns
    -------
    list of dict
        ``{"name", "present"}`` for each variable, ``present`` when it is set and not
        blank; never the value.
    """
    source = os.environ if environ is None else environ
    return [
        {"name": name, "present": bool(source.get(name, "").strip())} for name in names
    ]


def secret(
    name: str, file_name: str, environ: Mapping[str, str] | None = None
) -> str | None:
    """Return a key from a variable, else from the file another variable names.

    The key is the variable ``name``; without it, the text of the file that
    ``file_name`` names (the secret file of a service or a container). Surrounding
    whitespace is dropped. A key is never read from ``nogat.toml`` (DEV-18.4).

    Parameters
    ----------
    name : str
        The variable that holds the key.
    file_name : str
        The variable that names a file holding it.
    environ : Mapping, optional
        Environment to read; defaults to ``os.environ``.

    Returns
    -------
    str or None
        The key; ``None`` when both variables are unset or blank, or the file is
        missing, unreadable, not UTF-8 or blank.
    """
    source = os.environ if environ is None else environ
    key = source.get(name, "").strip()
    if key:
        return key
    path = source.get(file_name, "").strip()
    if not path:
        return None
    try:
        key = Path(path).expanduser().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return key or None


def api_key(tool: str, environ: Mapping[str, str] | None = None) -> str | None:
    """Return the key of a tool's server, or ``None`` when none is set.

    The key is ``<TOOL>_API_KEY``; without it, the text of the file that
    ``<TOOL>_API_KEY_FILE`` names (:func:`secret`). A run of a command whose
    ``rest.key`` is true (``commands batch``, ``config show``) needs it in
    ``X-API-Key`` (AGI-6.8).

    Parameters
    ----------
    tool : str
        Name of the tool.
    environ : Mapping, optional
        Environment to read; defaults to ``os.environ``.

    Returns
    -------
    str or None
        The key.
    """
    return secret(*api_key_names(tool), environ)


def gui_addresses(
    environ: Mapping[str, str] | None = None,
    file_data: Mapping[str, Any] | None = None,
) -> dict[str, str] | None:
    """Return the deployment's GUI addresses: the table ``gui`` of ``[nogat]``.

    The table names each GUI of the ecosystem by its registry name in lower case and
    gives its address, absolute or a path on the same origin (DEV-15.4, DEV-18.1),
    e.g. ``hydrograf = "http://127.0.0.1:8080/"``. It describes the deployment, so
    only ``[nogat]`` gives it: no environment variable and no table of a tool.

    Parameters
    ----------
    environ : Mapping, optional
        Environment to read (``NOGAT_CONFIG``); defaults to ``os.environ``.
    file_data : Mapping, optional
        Parsed ``nogat.toml``; defaults to the file at :func:`config_path`.

    Returns
    -------
    dict or None
        Name -> address for each entry whose name and address are strings, the address
        not blank (surrounding whitespace dropped), in the file's order; ``None`` when
        the file is missing or unusable or gives no table ``gui`` in ``[nogat]``.
    """
    source = os.environ if environ is None else environ
    data = load_file(config_path(source)) if file_data is None else file_data
    shared = data.get("nogat")
    table = shared.get("gui") if isinstance(shared, Mapping) else None
    if not isinstance(table, Mapping):
        return None
    return {
        name: address.strip()
        for name, address in table.items()
        if isinstance(name, str) and isinstance(address, str) and address.strip()
    }


def operator_table(
    environ: Mapping[str, str] | None = None,
    file_data: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return the deployment's operator: the table ``operator`` of ``[nogat]``.

    A deployment that opens a GUI to anyone sets it (Nogat DEV-15.7, DEV-18.1):
    ``name``, ``email``, ``terms_effective`` (a date), ``processor``,
    ``processor_transfer``, ``processor_cookie``, ``mail_provider`` and
    ``mail_transfer``. Like ``gui``, only ``[nogat]`` gives it.

    Parameters
    ----------
    environ : Mapping, optional
        Environment to read (``NOGAT_CONFIG``); defaults to ``os.environ``.
    file_data : Mapping, optional
        Parsed ``nogat.toml``; defaults to the file at :func:`config_path`.

    Returns
    -------
    dict or None
        The table as the file gives it (its values unchecked); ``None`` when the file
        is missing or unusable or has no such table.
    """
    source = os.environ if environ is None else environ
    data = load_file(config_path(source)) if file_data is None else file_data
    shared = data.get("nogat")
    table = shared.get("operator") if isinstance(shared, Mapping) else None
    return dict(table) if isinstance(table, Mapping) else None
