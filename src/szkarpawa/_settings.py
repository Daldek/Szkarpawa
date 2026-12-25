"""Shared user settings of the Nogat tools (DEV-18.1): file, environment, defaults.

A setting comes from the first of: the command-line option, the environment variable
(``<TOOL>_<KEY>`` before ``NOGAT_<KEY>``), ``nogat.toml`` (section ``[<tool>]`` before
``[nogat]``) and the built-in default. The file is ``nogat.toml`` in the user
configuration directory (``platformdirs.user_config_path("nogat")``) or the path in
``NOGAT_CONFIG``; it is read with ``tomllib`` and every tool works without it.

The framework knows nine settings of every tool: ``lang`` (language of human-readable
output), ``log_level`` (verbosity of the CLI log on stderr), ``data_dir`` (the shared
data directory, DEV-18.2), ``state_dir`` (the shared state directory: a server writes
its logs to ``<state_dir>/<tool>/logs``, Nogat DEV-12.6), and those of the tool's
server: ``port``, ``hosts`` (the names it answers for beside this computer's own),
``request_limit`` in ``request_window`` seconds and ``job_limit`` (the requests and the
active jobs of one client, AGI-6.9, AGI-6.10). ``port`` is the tool's own: no shared
``NOGAT_PORT`` or ``[nogat] port`` gives it, and its default is the one the tool
declares (``Tool.port``); a tool that declares none has none (:func:`server_port`).

Credentials come from files only (DEV-13.1, DEV-18.4), read with Tuga: first the fixed
file ``<config>/nogat/keys/<tool>-<name>.key``, then the file that the variable
``<NAME>_FILE`` names (:func:`credential`); a value in the variable ``<NAME>`` itself is
an error. The deployment's tables ``gui`` (DEV-15.4) and ``operator``
(DEV-15.7) of ``[nogat]`` are read by :func:`gui_addresses` and
:func:`operator_table`.
"""

from __future__ import annotations

import contextlib
import os
import re
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, cast

import platformdirs

from szkarpawa.exceptions import ErrorCode, InvalidParameterError, SzkarpawaError

if TYPE_CHECKING:
    from tuga import CredentialSource

    from szkarpawa.tool import Tool

__all__ = [
    "DEFAULTS",
    "KEYS",
    "LOG_LEVELS",
    "ROOT",
    "Setting",
    "api_key",
    "config_path",
    "credential",
    "credential_source",
    "credentials",
    "default_data_dir",
    "default_state_dir",
    "gui_addresses",
    "load_file",
    "operator_table",
    "resolve_setting",
    "settings_file_problem",
    "server_credentials",
    "server_port",
    "tuga_errors",
]

KEYS: Final = (
    "lang",
    "log_level",
    "data_dir",
    "state_dir",
    "port",
    "hosts",
    "request_limit",
    "request_window",
    "job_limit",
)
"""Names of the settings every tool has."""
DEFAULTS: Final[Mapping[str, str]] = {
    "lang": "pl",
    "log_level": "warning",
    "port": "",
    "hosts": "",
    "request_limit": "300",
    "request_window": "60",
    "job_limit": "2",
}
"""Built-in default of each setting but the directories (:func:`default_data_dir`,
:func:`default_state_dir`) and the ``port`` of a tool that declares one."""
ROOT: Final = "root"
"""The setting of a tool with a store: its root (DEV-19.2)."""
_PATHS: Final = frozenset({"data_dir", "state_dir", ROOT})
"""The settings that are directories: ``~`` expanded, case kept."""
_COUNTS: Final[Mapping[str, int]] = {
    "port": 65_535,
    "request_limit": 1_000_000,
    "request_window": 86_400,
    "job_limit": 1_000,
}
"""The settings that are whole numbers, each with its largest value (at least 1)."""
_OWN: Final = frozenset({"port", ROOT})
"""The settings that only the tool's own variable and section give."""

SettingSource = Literal["option", "env", "file", "default"]
LOG_LEVELS: Final = ("debug", "info", "warning", "error")
"""The values of ``log_level``."""


@dataclass(frozen=True)
class Setting:
    """One setting with its value and where the value comes from.

    Attributes
    ----------
    key : str
        Name of the setting.
    value : str
        Effective value.
    source : {"option", "env", "file", "default"}
        Where the value comes from.
    name : str or None
        The environment variable, the ``[section]`` of the file or the option that
        gave the value; ``None`` for the default.
    """

    key: str
    value: str
    source: SettingSource
    name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return ``{"key", "value", "source", "name"}`` (DEV-18.6)."""
        return {
            "key": self.key,
            "value": self.value,
            "source": self.source,
            "name": self.name,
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
        not valid TOML (a broken settings file must not stop a calculation). A command
        that reads a broken file while it runs has the notice
        ``settings_file_ignored``.
    """
    data, problem = _parsed(path)
    if problem is not None:
        from szkarpawa._warnings import SettingsFileIgnored, is_noting, notify

        if is_noting():
            notify(SettingsFileIgnored(problem=problem))
    return data


def settings_file_problem(environ: Mapping[str, str] | None = None) -> str | None:
    """Return why ``nogat.toml`` is ignored, ``None`` when it is read or missing.

    Parameters
    ----------
    environ : Mapping, optional
        Environment to read; defaults to ``os.environ``.
    """
    return _parsed(config_path(os.environ if environ is None else environ))[1]


def _parsed(path: Path) -> tuple[dict[str, Any], str | None]:
    """Return the settings of a file and why there are none (``None``: no file)."""
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream), None
    except FileNotFoundError:
        return {}, None
    except UnicodeDecodeError:
        return {}, "it is not UTF-8"
    except tomllib.TOMLDecodeError as exc:
        return {}, f"it is not valid TOML: {exc}"
    except OSError as exc:
        return {}, f"it cannot be read: {exc.strerror}"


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
    if key == "hosts" and isinstance(raw, list):  # a list in the file
        raw = ",".join(name for name in raw if isinstance(name, str))
    if not isinstance(raw, str) or not raw.strip():
        return None
    if key in _PATHS:
        return str(Path(raw.strip()).expanduser())
    value = raw.strip().lower()
    if key == "lang":
        language = re.split(r"[_.\-@]", value, maxsplit=1)[0]
        return language if language in ("pl", "en") else None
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


def _check_level(key: str, value: str, name: str) -> None:
    """Refuse an unknown ``log_level`` (AGI-3.18), naming what gives it."""
    if key == "log_level" and value not in LOG_LEVELS:
        allowed = ", ".join(LOG_LEVELS)
        raise InvalidParameterError(
            f"Unknown log level {value!r} in {name}",
            details={
                "reason": "invalid_level",
                "name": name,
                "value": value,
                "allowed": list(LOG_LEVELS),
            },
            hint=f"Set {name} to one of: {allowed}.",
        )


def resolve_setting(
    key: str,
    *,
    tool: str | Tool,
    explicit: str | None = None,
    environ: Mapping[str, str] | None = None,
    file_data: Mapping[str, Any] | None = None,
) -> Setting:
    """Resolve one setting of a tool by the order of DEV-18.1.

    Parameters
    ----------
    key : str
        One of :data:`KEYS`, or ``root``, the store root of a tool that declares a
        store (``Tool.store``): its default is ``<data_dir>/<store.directory>``.
    tool : str or Tool
        The tool or its name: ``<TOOL>_<KEY>`` and ``[<tool>]`` come before the shared
        ``NOGAT_<KEY>`` and ``[nogat]``. The default of ``port`` is the one the tool
        declares, so it needs the tool: a name alone has the default ``""``, none.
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
        stop a calculation; an unknown ``log_level`` alone is an error.

    Raises
    ------
    KeyError
        If ``key`` is not one of :data:`KEYS`, nor ``root`` of a tool with a store.
    InvalidParameterError
        For an unknown ``log_level`` (``details.reason`` ``invalid_level``).
    """
    store = None if isinstance(tool, str) else tool.store
    if key not in KEYS and (key != ROOT or store is None):
        raise KeyError(key)
    if explicit is not None:
        return Setting(key, explicit, "option", f"--{key.replace('_', '-')}")
    name = tool if isinstance(tool, str) else tool.name
    source = os.environ if environ is None else environ
    sections = (name,) if key in _OWN else (name, "nogat")
    for prefix in (section.upper() for section in sections):
        variable = f"{prefix}_{key.upper()}"
        value = _normalize(key, source.get(variable))
        if value is not None:
            _check_level(key, value, variable)
            return Setting(key, value, "env", variable)
    data = load_file(config_path(source)) if file_data is None else file_data
    for section in sections:
        table = data.get(section)
        if isinstance(table, Mapping):
            value = _normalize(key, table.get(key))
            if value is not None:
                _check_level(key, value, f"[{section}] {key}")
                return Setting(key, value, "file", f"[{section}] {key}")
    if key == "port" and not isinstance(tool, str) and tool.port is not None:
        return Setting(key, str(tool.port), "default")
    if store is not None and key == ROOT:
        shared = resolve_setting("data_dir", tool=tool, environ=source, file_data=data)
        return Setting(key, str(Path(shared.value) / store.directory), "default")
    defaults = {"data_dir": default_data_dir, "state_dir": default_state_dir}
    default = defaults[key]() if key in defaults else DEFAULTS[key]
    return Setting(key, default, "default")


def server_port(tool: Tool) -> int:
    """Return the port of a tool's server where the caller gives none.

    Parameters
    ----------
    tool : Tool
        The tool.

    Returns
    -------
    int
        The setting ``port``: ``<TOOL>_PORT``, ``[<tool>] port`` or the port the tool
        declares.

    Raises
    ------
    InvalidParameterError
        If neither a setting nor the tool gives one (``details.reason``
        ``no_default_port``): the port of another tool is never taken instead.
    """
    port = resolve_setting("port", tool=tool).value
    if not port:
        raise InvalidParameterError(
            f"{tool.title} declares no default port for its server",
            details={"option": "port", "reason": "no_default_port"},
            hint=(
                f"Give one with --port, {tool.env('port')} or port in "
                f"[{tool.name}] of nogat.toml."
            ),
        )
    return int(port)


@contextlib.contextmanager
def tuga_errors() -> Iterator[None]:
    """Raise an error of Tuga's settings and key files as :class:`SzkarpawaError`."""
    from tuga import TugaError

    try:
        yield
    except TugaError as exc:
        code = cast(ErrorCode, exc.code)  # both read Nogat's registry
        raise SzkarpawaError(exc.message, code=code, details=exc.details) from None


def server_credentials(tool: str) -> tuple[str, str]:
    """Return the credentials of a tool's server.

    Parameters
    ----------
    tool : str
        Name of the tool.

    Returns
    -------
    tuple of str
        ``<TOOL>_FRONT_KEY``, its clients' keys (AGI-6.13), and ``<TOOL>_API_KEY``, its
        run key (AGI-6.8).

    Examples
    --------
    >>> server_credentials("hydrolog")
    ('HYDROLOG_FRONT_KEY', 'HYDROLOG_API_KEY')
    """
    prefix = tool.upper()
    return f"{prefix}_FRONT_KEY", f"{prefix}_API_KEY"


def _key_name(tool: str, name: str) -> str:
    """Return ``<name>`` of a credential's fixed file ``<tool>-<name>.key``.

    ``TOY_API_KEY`` of the tool ``toy`` is ``api``; a name that is not the tool's own,
    such as a provider's ``CDSAPI_KEY``, stays whole: ``cdsapi-key``.
    """
    prefix = f"{tool.upper()}_"
    if name.startswith(prefix):
        name = name.removeprefix(prefix).removesuffix("_KEY")
    return name.lower().replace("_", "-")


def credential_source(
    tool: str, name: str, environ: Mapping[str, str] | None = None
) -> CredentialSource:
    """Return where a credential comes from, without reading it.

    Parameters
    ----------
    tool, name, environ
        As in :func:`credential`.

    Returns
    -------
    tuga.CredentialSource
        Its two places in order and the one it comes from.

    Raises
    ------
    SzkarpawaError
        ``validation_error`` or ``io_error``, as :func:`credential` raises them.
    """
    import tuga

    with tuga_errors():
        return tuga.credential_source(
            tool, _key_name(tool, name), variable=name, environ=environ
        )


def credential(
    tool: str, name: str, environ: Mapping[str, str] | None = None
) -> str | None:
    """Return a credential from its key file (DEV-13.1, DEV-18.4).

    The file is ``<config>/nogat/keys/<tool>-<key>.key``, ``<config>/nogat`` being the
    user configuration directory (``NOGAT_CONFIG`` does not move it); without it, the
    file that the variable ``<name>_FILE`` names. ``<key>`` is the name in lower case
    with ``-`` for ``_``, without the tool's prefix and ``_KEY`` where it has the
    prefix.

    Parameters
    ----------
    tool : str
        Name of the tool that reads it.
    name : str
        The credential, such as ``TOY_API_KEY`` (``toy-api.key``) or a provider's
        ``CDSAPI_KEY`` (``koga-cdsapi-key.key``).
    environ : Mapping, optional
        Environment to read; defaults to ``os.environ``.

    Returns
    -------
    str or None
        The one value of the file; ``None`` when neither place has one.

    Raises
    ------
    SzkarpawaError
        ``validation_error`` when the variable ``name`` holds a value
        (``credential_in_environment``) or ``<name>_FILE`` is blank
        (``key_file_unnamed``); ``io_error`` for a file that cannot be read or is open
        to others; ``data_error`` for one that is empty or holds several values. No
        message holds the value.
    """
    import tuga

    with tuga_errors():
        return tuga.credential(
            tool, _key_name(tool, name), variable=name, environ=environ
        )


def api_key(tool: str, environ: Mapping[str, str] | None = None) -> str | None:
    """Return the run key of a tool's server, or ``None`` when it has none.

    The :func:`credential` ``<TOOL>_API_KEY``: ``<tool>-api.key``, else the file of
    ``<TOOL>_API_KEY_FILE``. A run of a command whose ``rest.key`` is true
    (``commands batch``, ``config show``) needs it in ``X-API-Key`` (AGI-6.8).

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

    Raises
    ------
    SzkarpawaError
        As :func:`credential`.
    """
    return credential(tool, server_credentials(tool)[1], environ)


def credentials(
    tool: str, names: Iterable[str], environ: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    """Return where each credential comes from, never its value (DEV-18.6).

    Parameters
    ----------
    tool : str
        Name of the tool that reads them.
    names : iterable of str
        The credentials, in the order ``config show`` lists them.
    environ : Mapping, optional
        Environment to read; defaults to ``os.environ``.

    Returns
    -------
    list of dict
        For each its ``name``, ``state`` (``present`` or ``missing``), ``files`` (its
        two places in order), ``source`` (the one it comes from) and ``hidden``
        (whether the fixed file hides the one the variable names).

    Raises
    ------
    SzkarpawaError
        As :func:`credential_source`.
    """
    found = []
    for name in names:
        place = credential_source(tool, name, environ)
        found.append({"name": name, **place.to_dict()})
    return found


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
