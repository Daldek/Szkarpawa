"""Group ``config``: a tool's settings and where each one comes from (DEV-18.6).

``config show`` reports every setting with its value and source, the settings file,
where each credential the tool reads comes from (never its value) and its store root.
The framework's tools have no store of their own, so the root is null.

The group is the framework's: :func:`commands` returns its declaration for a tool's
name, and :func:`config_show` reads the settings of the running tool
(:func:`~szkarpawa.current_tool`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from szkarpawa._serialization import JsonResultMixin
from szkarpawa._settings import (
    KEYS,
    config_path,
    credentials,
    resolve_setting,
    server_credentials,
)
from szkarpawa.catalog.spec import Command, operation_id_of

__all__ = ["ConfigShow", "commands", "config_show"]


def commands(tool: str) -> tuple[Command, ...]:
    """Return the group ``config`` of a tool: ``config show``.

    Parameters
    ----------
    tool : str
        Name of the tool, the prefix of the command's ``operation_id`` and schema.

    Returns
    -------
    tuple of Command
        The one command of the group.
    """
    return (
        Command(
            name="config show",
            operation_id=operation_id_of(tool, "config show"),
            rest_key=True,
            summary="Show the effective settings of the tool and the source of each.",
            summary_pl="Pokaż obowiązujące ustawienia narzędzia i źródło każdego.",
            description=(
                "Reports each setting (`lang`, `log_level`, `data_dir`, `state_dir` "
                "and the server's) with its value and source (command line, "
                "environment, nogat.toml or default), the settings file, the key file "
                "each credential comes from (never its value) and the store root "
                "(none: the tool has no store). Use it to explain a setting; it "
                "changes nothing."
            ),
            description_pl=(
                "Podaje każde ustawienie (`lang`, `log_level`, `data_dir`, "
                "`state_dir` i ustawienia serwera) z wartością i źródłem (linia "
                "poleceń, środowisko, nogat.toml albo domyślne), plik ustawień, plik "
                "klucza, z którego pochodzą każde dane uwierzytelniające (nigdy ich "
                "wartość), i katalog magazynu (brak: narzędzie nie ma magazynu). "
                "Wyjaśnia ustawienie; niczego nie zmienia."
            ),
            function="szkarpawa.catalog.config.config_show",
            options=(),
            examples=({},),
            result_schema=f"{tool}-config/1",
            computation_version=2,
            rules=(
                "Read `settings[].source` to see why a value applies.",
                "The tool has no store: `store` is null. A credential shows its "
                "`state` and `files`, the two places it is read from, never its value.",
            ),
            rules_pl=(
                "Z `settings[].source` odczytasz, skąd wynika wartość.",
                "Narzędzie nie ma magazynu: `store` to null. Dane uwierzytelniające "
                "mają `state` i `files`, dwa miejsca odczytu, nigdy wartości.",
            ),
            errors=("validation_error", "io_error"),
            example_results=(
                {
                    "credentials": [
                        {"name": name} for name in server_credentials(tool)
                    ],
                    "store": None,
                },
            ),
        ),
    )


@dataclass
class ConfigShow(JsonResultMixin):
    """A tool's settings as ``config show`` reports them.

    Attributes
    ----------
    settings : list of dict
        Each setting with ``key``, ``value``, ``source`` (``option``, ``environment``,
        ``file`` or ``default``) and ``detail`` (the variable or section that gave
        the value).
    config_file : dict
        ``path`` of ``nogat.toml`` and whether it ``exists``.
    credentials : list of dict
        Each credential the tool reads (its server's ``<TOOL>_FRONT_KEY`` and
        ``<TOOL>_API_KEY``, then its own ``Tool.credentials``) with ``name``,
        ``present``, ``state``, ``files``, ``source`` and ``hidden`` (DEV-18.6); never
        its value.
    store : dict or None
        The store root with its source and size; ``None``: the tool writes no store.
    """

    settings: list[dict[str, Any]]
    config_file: dict[str, Any]
    credentials: list[dict[str, Any]] = field(default_factory=list)
    store: dict[str, Any] | None = None


def config_show() -> ConfigShow:
    """Show the effective settings of the running tool (``config show``).

    The command line options of a call (``--lang``) apply to that call only and are
    not part of this report: it shows what the environment and ``nogat.toml`` give.

    Returns
    -------
    ConfigShow
        ``settings``, the settings file, ``credentials`` (present or missing) and
        ``store`` (``None``).

    Raises
    ------
    SzkarpawaError
        If a credential's value stands in the environment, a ``*_FILE`` variable is
        blank or the directory of the keys cannot be read.
    RuntimeError
        If no command of a tool is running (:func:`~szkarpawa.current_tool`).
    """
    from szkarpawa.tool import current_tool

    tool = current_tool()
    if tool is None:
        raise RuntimeError("config show runs as a command of a tool")
    path = config_path()
    return ConfigShow(
        settings=[resolve_setting(key, tool=tool.name).to_dict() for key in KEYS],
        config_file={"path": str(path), "exists": path.is_file()},
        credentials=credentials(
            tool.name, (*server_credentials(tool.name), *tool.credentials)
        ),
    )
