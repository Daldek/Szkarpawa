"""User-interface texts of a tool's command line (Polish and English).

Catalog texts (summaries, option descriptions) come from the catalog itself; this
module holds only the words the CLI adds around them: help headings, section titles of
the summary, labels of errors. No text names a tool: where one needs the tool's name,
title or one of its variables it has a ``{placeholder}`` that the caller fills from the
:class:`~szkarpawa.Tool` at run time. Machine output is English (AGI-9.2), the error
document too; the readable explanation before it follows ``--lang`` (the registry's
title and the wordings of :mod:`szkarpawa._polish`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from szkarpawa._settings import resolve_setting
from szkarpawa.catalog.spec import Lang

__all__ = ["DEFAULT_LANG", "env_lang", "lang_variable", "text"]

DEFAULT_LANG: Final[Lang] = "pl"
"""Language used when neither ``--lang`` nor the settings select one."""
_SHARED: Final = "nogat"
"""Prefix of the settings shared by every tool (``NOGAT_LANG``, ``[nogat]``)."""

_TEXTS: Final[dict[str, tuple[str, str]]] = {
    # --- help ---------------------------------------------------------------------
    "usage_prefix": ("użycie: ", "usage: "),
    "required_options": ("opcje wymagane", "required options"),
    "options": ("opcje", "options"),
    "general_options": ("opcje ogólne", "general options"),
    "help_help": (
        "Pokaż tę pomoc i zakończ.",
        "Show this help and exit.",
    ),
    "help_version": (
        "Pokaż wersję i zakończ.",
        "Show the version and exit.",
    ),
    "help_json": (
        "Wypisz kopertę wyniku ({tool}-result/1) jako jedyny dokument JSON na "
        "stdout, zamiast podsumowania.",
        "Print the result envelope ({tool}-result/1) as the only JSON document on "
        "stdout, instead of the summary.",
    ),
    "help_schema": (
        "Wypisz opis polecenia ({tool}-commands/1) zamiast je uruchamiać.",
        "Print the description of the command ({tool}-commands/1) instead of "
        "running it.",
    ),
    "help_lang": (
        "Język pomocy i podsumowań: pl lub en (domyślnie z {env}, NOGAT_LANG lub "
        "nogat.toml, w przeciwnym razie pl). Wyjście JSON jest zawsze po angielsku.",
        "Language of help and summaries: pl or en (default from {env}, NOGAT_LANG "
        "or nogat.toml, otherwise pl). JSON output is always English.",
    ),
    "help_verbose": (
        "Pokaż komunikaty diagnostyczne (poziom debug) na stderr.",
        "Show diagnostic messages (debug level) on stderr.",
    ),
    "help_quiet": (
        "Pokaż na stderr tylko błędy (poziom error), bez uwag i postępu.",
        "Show only errors on stderr (error level), no notices and no progress.",
    ),
    "default_note": ("domyślnie: {value}", "default: {value}"),
    "one_of_title": (
        "Wymagana dokładnie jedna z grup opcji:",
        "Exactly one of these option groups is required:",
    ),
    "values_title": ("Wartości opcji:", "Option values:"),
    "former_title": (
        "Dawne nazwy, jeszcze przyjmowane (deprecated):",
        "Former names, still accepted (deprecated):",
    ),
    "former_name": ("{old}: użyj {new}", "{old}: use {new}"),
    "former_name_removed": (
        "{old}: użyj {new}; usunie ją wersja {version}",
        "{old}: use {new}; version {version} removes it",
    ),
    "examples": ("Przykłady:", "Examples:"),
    "negative_values": (
        "Wartości ujemne: --opcja -5 i --opcja=-5 są równoważne.",
        "Negative values: --option -5 and --option=-5 are equivalent.",
    ),
    "root_description": (
        "Polecenia są generowane z katalogu, który zasila też bibliotekę Pythona, "
        "serwer MCP i serwer REST.",
        "The commands are generated from the catalog that also drives the Python "
        "library, the MCP server and the REST server.",
    ),
    "group_description": (
        "Polecenia grupy {group} katalogu narzędzia {title}.",
        "Commands of the group {group} of the {title} catalog.",
    ),
    "group_usage_suffix": (
        "[opcje ogólne] <polecenie> [opcje polecenia]",
        "[general options] <command> [command options]",
    ),
    "root_usage_suffix": (
        "[opcje ogólne] <grupa> <polecenie> [opcje polecenia]",
        "[general options] <group> <command> [command options]",
    ),
    "groups_title": ("grupy poleceń", "command groups"),
    "mcp_group_line": (
        "uruchom serwer MCP (stdio) dla agentów",
        "start the MCP server (stdio) for agents",
    ),
    "server_group_line": (
        "uruchom serwer REST /api/v1 katalogu poleceń",
        "start the REST server /api/v1 of the command catalog",
    ),
    "server_description": (
        "Uruchamia serwer REST katalogu poleceń (Nogat AGI §6): każde polecenie z "
        "adresem /api/v1/<grupa>/<polecenie>, długie także jako zadania "
        "(POST /api/v1/jobs), opis serwera pod /api/v1/server, dokument OpenAPI "
        "pod /api/v1/openapi.json i sprawdzenie dostępności pod /health (bez "
        "klucza). Serwer nie przyjmuje ścieżek plików: dane "
        "podaje się w treści żądania. Polecenia z rest.key (commands batch, config "
        "show) wymagają w nagłówku X-API-Key klucza z pliku keys/{tool}-api.key w "
        "katalogu konfiguracji nogat albo z pliku, który wskazuje {variable}. Wymaga "
        "dodatku server; działa do Ctrl+C.",
        "Starts the REST server of the command catalog (Nogat AGI §6): every "
        "command with a route at /api/v1/<group>/<verb>, the long ones also as "
        "jobs (POST /api/v1/jobs), the server's description at /api/v1/server, "
        "the OpenAPI document at /api/v1/openapi.json and the uptime check at "
        "/health (without a key). The server takes no file "
        "path: the data come in the request. The commands with rest.key (commands "
        "batch, config show) need in the X-API-Key header the key of the file "
        "keys/{tool}-api.key in nogat's configuration directory, or of the file "
        "{variable} names. Needs the server extra; runs until Ctrl+C.",
    ),
    "server_host": (
        "Adres nasłuchu; domyślnie {host} (tylko ten komputer).",
        "Address to listen on; {host} (this computer only) by default.",
    ),
    "server_port": (
        "Port TCP, od 0 (dowolny wolny) do 65535; domyślnie {port}.",
        "TCP port, 0 (any free one) to 65535; {port} by default.",
    ),
    "server_port_none": (
        "Port TCP, od 0 (dowolny wolny) do 65535; bez wartości domyślnej.",
        "TCP port, 0 (any free one) to 65535; there is no default.",
    ),
    "root_footer": (
        "Opcje polecenia: {tool} <grupa> <polecenie> --help; "
        "lista poleceń: {tool} commands list.",
        "Command options: {tool} <group> <command> --help; "
        "list of commands: {tool} commands list.",
    ),
    "group_title": ("polecenia grupy {group}", "commands of group {group}"),
    "group_footer": (
        "Opcje polecenia: {tool} {group} <polecenie> --help.",
        "Command options: {tool} {group} <command> --help.",
    ),
    "mcp_description": (
        "Uruchamia serwer MCP (Model Context Protocol) na standardowym "
        "wejściu/wyjściu: narzędziem jest każde polecenie katalogu przeznaczone dla "
        "agentów, z --tools tylko polecenia podanych rodzin. Wymaga dodatku mcp. Na "
        "stdout idzie wyłącznie protokół.",
        "Starts the MCP (Model Context Protocol) server on standard input/output: "
        "every catalog command meant for agents is a tool, with --tools only those "
        "of the families given. Needs the mcp extra. Only the protocol goes to "
        "stdout.",
    ),
    "mcp_allow_dir": (
        "Katalog, z którego narzędzia mogą czytać pliki, a z --allow-writes także "
        "zapisywać (opcję można powtarzać); bez niej polecenia z opcjami typu path "
        "są odrzucane.",
        "Directory from which tools may read files and, with --allow-writes, write "
        "them (repeatable); without it commands with path options are refused.",
    ),
    "mcp_allow_writes": (
        "Pozwól narzędziom zapisywać pliki w katalogach z --allow-dir; bez tej "
        "opcji serwer tylko czyta.",
        "Let tools write files in the directories of --allow-dir; without it the "
        "server only reads.",
    ),
    "mcp_tools": (
        "Rodziny narzędzi do udostępnienia, rozdzielone przecinkami: grupy poleceń "
        "i core.",
        "Tool families to expose, comma-separated: command groups and core.",
    ),
    # --- summary of a result -------------------------------------------------------
    "input": ("Wejście", "Input"),
    "result": ("Wynik", "Result"),
    "sources": ("Źródła danych", "Data sources"),
    "files": ("Pliki", "Files"),
    "none": ("brak", "n/a"),
    "yes": ("tak", "yes"),
    "no": ("nie", "no"),
    "more_items": (
        "… dalsze elementy: {count} (pełne dane: --json)",
        "… more items: {count} (full data: --json)",
    ),
    "level_warning": ("ostrzeżenie", "warning"),
    "level_info": ("informacja", "info"),
    "file_written": ("zapisano", "written"),
    "file_replaced": ("zastąpiono", "replaced"),
    "file_bytes": ("{size} B", "{size} B"),
    # --- plan (--check) ------------------------------------------------------------
    "plan_title": (
        "Plan (--check): nic nie zostało zapisane.",
        "Plan (--check): nothing was written.",
    ),
    "plan_option": ("opcja", "option"),
    "plan_action": ("działanie", "action"),
    "plan_path": ("plik", "file"),
    "plan_note": ("uwaga", "note"),
    "plan_write": ("zapis", "write"),
    "plan_replace": ("zastąpienie", "replace"),
    "plan_conflict": ("konflikt", "conflict"),
    "plan_output_exists": (
        "plik istnieje; dodaj --force, aby go zastąpić",
        "the file exists; add --force to replace it",
    ),
    "plan_duplicate_output_name": (
        "ta sama nazwa pliku w kilku wyjściach",
        "the same file name in several outputs",
    ),
    "plan_output_in_store": (
        "katalog leży w magazynie innego narzędzia",
        "the directory is in the store of another tool",
    ),
    "plan_blocked": (
        "Uruchomienie bez --check zakończyłoby się błędem conflict (kod wyjścia 4).",
        "Running without --check would fail with the error conflict (exit code 4).",
    ),
    "plan_empty": ("Brak plików do zapisu.", "No files would be written."),
    # --- commands list and schema ---------------------------------------------------
    "command": ("polecenie", "command"),
    "summary": ("opis", "summary"),
    "page_total": ("Razem poleceń: {total}.", "Commands in total: {total}."),
    "page_shown": (
        "Pokazano {shown} z {total}.",
        "Showing {shown} of {total}.",
    ),
    "page_next": (
        "Następna strona: --cursor {cursor}",
        "Next page: --cursor {cursor}",
    ),
    "schema_options": ("Opcje", "Options"),
    "schema_name": ("opcja", "option"),
    "schema_type": ("typ", "type"),
    "schema_required": ("wymagana", "required"),
    "schema_default": ("domyślnie", "default"),
    "schema_description": ("opis", "description"),
    "schema_one_of": (
        "Dokładnie jedna z grup opcji: {groups}",
        "Exactly one of these option groups: {groups}",
    ),
    "schema_rules": ("Zasady", "Rules"),
    "schema_examples": ("Przykłady", "Examples"),
    "schema_effects_read_only": ("Tylko odczyt.", "Read-only."),
    "schema_effects_writes": (
        "Zapisuje pliki (--check pokazuje plan, --force zastępuje istniejące).",
        "Writes files (--check shows the plan, --force replaces existing files).",
    ),
    "schema_errors": ("Możliwe błędy", "Possible errors"),
    # --- config show ---------------------------------------------------------------
    "config_setting": ("ustawienie", "setting"),
    "config_value": ("wartość", "value"),
    "config_source": ("źródło", "source"),
    "config_file": (
        "Plik ustawień: {path} ({state})",
        "Settings file: {path} ({state})",
    ),
    "config_file_exists": ("istnieje", "exists"),
    "config_file_absent": ("brak pliku", "no such file"),
    "config_credentials": ("Dane uwierzytelniające", "Credentials"),
    "config_store": ("Magazyn danych", "Data store"),
    "config_store_absent": ("jeszcze nie istnieje", "does not exist yet"),
    "config_present": ("jest, z {source}", "present, from {source}"),
    "config_hidden": (
        "jest, z {source}; {other} jest pomijane",
        "present, from {source}; {other} is ignored",
    ),
    "config_missing": ("brak ({files})", "missing ({files})"),
    "source_option": ("opcja", "option"),
    "source_env": ("zmienna środowiskowa", "environment variable"),
    "source_file": ("plik ustawień", "settings file"),
    "source_default": ("wartość domyślna", "default"),
    # --- errors --------------------------------------------------------------------
    "error": ("Błąd", "Error"),
    "hint": ("Podpowiedź", "Hint"),
    "interrupted": ("Przerwano.", "Interrupted."),
    "conflict_output_exists": (
        "Plik wyjściowy już istnieje, nic nie zapisano:",
        "The output file already exists; nothing was written:",
    ),
    "conflict_output_exists_hint": (
        "Podaj inną ścieżkę albo dodaj --force, aby zastąpić plik.",
        "Give another path or add --force to replace the file.",
    ),
    "conflict_duplicate_output_name": (
        "Kilka wyjść wskazuje ten sam plik, nic nie zapisano:",
        "Several outputs name the same file; nothing was written:",
    ),
    "conflict_duplicate_output_name_hint": (
        "Podaj osobną ścieżkę dla każdego wyjścia.",
        "Give a different path for each output.",
    ),
    "conflict_output_in_store": (
        "Katalog wyjściowy leży w magazynie innego narzędzia, nic nie zapisano:",
        "The output directory lies in the store of another tool; nothing was written:",
    ),
    "conflict_output_in_store_hint": (
        "Podaj katalog poza magazynem; jego właściciel zapisuje do niego własnym "
        "--root.",
        "Give a directory outside the store; the tool that owns it writes into it "
        "with its own --root.",
    ),
}


def text(key: str, lang: Lang = DEFAULT_LANG, **values: object) -> str:
    """Return a UI text in ``lang``.

    Parameters
    ----------
    key : str
        Key of the text.
    lang : {"pl", "en"}, optional
        Language, Polish by default.
    **values : object
        Values for the ``{name}`` placeholders of the text (``tool``, ``title``,
        ``env``...).

    Returns
    -------
    str
        The text with its placeholders filled.

    Raises
    ------
    KeyError
        If ``key`` is unknown, or a placeholder of the text has no value.
    """
    polish, english = _TEXTS[key]
    chosen = english if lang == "en" else polish
    return chosen.format(**values) if values else chosen


def lang_variable(tool: str) -> str:
    """Return the environment variable that selects a tool's language.

    Parameters
    ----------
    tool : str
        Name of the tool (``"statystyk"``).

    Returns
    -------
    str
        ``<TOOL>_LANG`` (DEV-18.3).
    """
    return f"{tool.upper()}_LANG"


def env_lang(tool: str | None = None, environ: Mapping[str, str] | None = None) -> Lang:
    """Return the language of human-readable output from the settings (DEV-18.1).

    The order is ``<TOOL>_LANG``, ``NOGAT_LANG``, ``nogat.toml`` (``[<tool>]`` before
    ``[nogat]``) and Polish. The settings are ambient configuration, so they are read
    leniently: case is ignored, a locale form such as ``pl_PL.UTF-8`` or ``en-US``
    selects its language and an invalid value is ignored.

    Parameters
    ----------
    tool : str, optional
        Name of the tool whose settings come first; ``None`` reads only the shared
        ones (``NOGAT_LANG``, ``[nogat]``).
    environ : Mapping[str, str], optional
        Environment to read; defaults to ``os.environ``.

    Returns
    -------
    {"pl", "en"}
        The language.
    """
    value = resolve_setting("lang", tool=tool or _SHARED, environ=environ).value
    return "en" if value == "en" else DEFAULT_LANG
