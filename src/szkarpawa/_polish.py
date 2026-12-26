"""The Polish texts of errors for a person at the command line (Nogat AGI-9.2, ERR-6).

An error is raised in English, the language of every document. The command line words
it for a person by its ``details.reason`` and fills the template with its ``details``;
:data:`ERRORS_PL` holds the reasons of the framework and
:attr:`~szkarpawa.Tool.error_texts_pl` those of a tool, which come first. An error
without a reason is looked up by its code. A reason may have several wordings: the
first whose fields the details all have is taken. Without one the English text stands,
so a missing translation hides nothing.

The fields of a template are the keys of ``details`` and ``flag`` (the flag as typed,
or that of ``option``), ``replacement_flag``, ``expected_pl``, ``command``, ``message``
and ``program``. A blank ``value`` is written as JSON writes it (``null``, ``""``).
``switch`` is the flag of an option that takes no value, and ``years`` the value of
years that cannot be. A list is written as its items.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, Final

from szkarpawa._warnings import render

__all__ = ["ERRORS_PL", "ErrorTexts", "localized_error"]

ErrorTexts = Mapping[str, Sequence[tuple[str, str]]]
"""Wordings by reason (or code): each a message and a hint, ``""`` for no hint."""

_WHERE: Final = "Opcja {flag}, element {index} (licząc od 0)"
_NUMBER: Final = "Podaj liczbę"
_EXPECTED: Final[Mapping[str, str]] = {
    "number": "liczba",
    "integer": "liczba całkowita",
    "string": "niepusty tekst",
    "boolean": "wartość true ani false",
    "string (path)": "ścieżka",
    "object": "obiekt JSON",
    "array of numbers": "lista liczb",
    "number or array of numbers": "liczba ani lista liczb",
    "array of strings": "lista tekstów",
    "array of objects": "lista obiektów JSON",
    "string (years: 2024, 1991-2020, 1991-, or a list of them)": (
        "rok, zakres lat ani ich lista (2024, 1991-2020, 1991-)"
    ),
}
"""What ``details.expected`` says, after „to nie jest”."""
_YEARS: Final = "string (years: 2024, 1991-2020, 1991-, or a list of them)"

ERRORS_PL: Final[ErrorTexts] = {
    # --- the reasons every tool shares (AGI-3.3) ----------------------------------
    "unknown_command": (
        (
            "Nieznane polecenie lub grupa: {command}",
            "Czy chodziło o: {suggestions}? Lista: {program} --help",
        ),
        ("Nieznane polecenie lub grupa: {command}", "Lista: {program} --help"),
    ),
    "unknown_option": (
        ("Nieznana opcja {flag}", "Dostępne opcje: {allowed}"),
        (
            "Nieznana opcja {flag} przed nazwą polecenia",
            "Opcje podaje się po nazwie polecenia: {program} <grupa> <polecenie> "
            "--opcja WARTOŚĆ",
        ),
    ),
    "missing_option": (
        (
            "Brak wymaganej grupy opcji; brakuje: {missing}",
            "Podaj jedną pełną grupę opcji; opisuje je --help",
        ),
        ("Brak wymaganej opcji {flag}", "Podaj {flag}; wszystkie opcje: --help"),
    ),
    "missing_value": (("Opcja {flag} wymaga wartości", "Podaj wartość po {flag}"),),
    "repeated_option": (
        (
            "Opcja {flag} przyjmuje jedną wartość, a podano ją więcej niż raz",
            "Podaj {flag} raz",
        ),
    ),
    "wrong_type": (
        (
            _WHERE + ": {value} to nie jest {expected_pl}",
            "Przykłady poprawnych wywołań: --help",
        ),
        (
            "Opcja {flag}: {value} to nie jest {expected_pl}",
            "Przykłady poprawnych wywołań: --help",
        ),
        ("Opcja {switch} nie przyjmuje wartości", "Podaj samą opcję {switch}"),
        (
            "Opcja {flag}: wartość ma zły typ",
            "Przykłady poprawnych wywołań: --help",
        ),
    ),
    "out_of_range": (
        (
            "Opcja {flag}: {years} to nie jest poprawny okres",
            "Zacznij zakres od wcześniejszego roku, np. 1991-2020; dla wszystkich "
            "lat pomiń opcję",
        ),
        (
            _WHERE + ": wartość {value} jest mniejsza niż {minimum}",
            "Podaj co najmniej {minimum}",
        ),
        (
            "Opcja {flag}: wartość {value} jest mniejsza niż {minimum}",
            "Podaj co najmniej {minimum}",
        ),
        (
            _WHERE + ": wartość {value} jest większa niż {maximum}",
            "Podaj najwyżej {maximum}",
        ),
        (
            "Opcja {flag}: wartość {value} jest większa niż {maximum}",
            "Podaj najwyżej {maximum}",
        ),
        (
            "Opcja {flag}: wartość {value} musi być większa niż {exclusive_minimum}",
            "Podaj więcej niż {exclusive_minimum}",
        ),
        (
            "Opcja {flag}: wartość {value} musi być mniejsza niż {exclusive_maximum}",
            "Podaj mniej niż {exclusive_maximum}",
        ),
        ("Opcja {flag}: wartość {value} poza zakresem", "Zakres opisuje --help"),
        ("Opcja {flag}: wartość poza zakresem", "Zakres opisuje --help"),
    ),
    "not_allowed": (
        (
            "Opcja {flag}: niedozwolona wartość {value}",
            "Dozwolone wartości: {allowed}",
        ),
        (
            "Opcja {flag}: polecenie przyjmuje jeden okres bez przerw, a podano: "
            "{ranges}",
            "Podaj jeden zakres, np. 1991-2020",
        ),
    ),
    "path_missing": (
        (
            "Nie ma pliku ani katalogu: {path}",
            "Sprawdź ścieżkę; względna liczy się od bieżącego katalogu",
        ),
    ),
    # --- other reasons of a call -----------------------------------------------------
    "one_of": (
        ("Te opcje wykluczają się: {given}", "Zostaw jedną z nich"),
        ("Opcja {flag} wyklucza się z inną podaną", "Zostaw jedną z nich"),
    ),
    "exclusive_options": (
        ("Te opcje wykluczają się: {options}", "Zostaw jedną z nich"),
    ),
    "conflict": (
        (
            "Opcja {flag} to dawna nazwa opcji {replacement_flag}, a wartości obu są "
            "różne",
            "Podaj tylko {replacement_flag}",
        ),
        (
            "Opcja {flag} zastąpiłaby plik wejściowy opcji {input}",
            "Podaj inną nazwę pliku wynikowego",
        ),
        (
            "Opcja {flag} nie łączy się z podanymi: {given}",
            "Zostaw {flag} albo tamte opcje",
        ),
        (
            "Opcja {flag} nie łączy się z inną podaną opcją",
            "Które opcje można łączyć, opisuje --help",
        ),
    ),
    "not_finite": (
        (_WHERE + ": to nie jest zwykła liczba (NaN albo nieskończoność)", _NUMBER),
        ("Opcja {flag}: to nie jest zwykła liczba (NaN albo nieskończoność)", _NUMBER),
    ),
    "empty": (
        (_WHERE + ": pusta wartość", "Podaj wartość"),
        ("Opcja {flag}: pusta wartość", "Podaj wartość albo pomiń opcję"),
        ("Plik {path} jest pusty", ""),
    ),
    "invalid_path": (("Opcja {flag}: ścieżki nie można użyć", "Popraw ścieżkę"),),
    "unexpected_argument": (
        (
            "Zbędne słowo: {value}",
            "Każda wartość ma swoją opcję, zaczynającą się od --; opis: --help",
        ),
    ),
    "no_check": (
        (
            "Polecenie {command} nie ma --check, bo niczego nie zapisuje",
            "Uruchom je bez --check",
        ),
    ),
    "invalid_cursor": (
        (
            "Opcja {flag}: to nie jest znacznik strony tej listy",
            "Podaj bez zmian wartość next_cursor z poprzedniej strony",
        ),
    ),
    "invalid_level": (
        (
            "Nieznany poziom dziennika {value} (z {name})",
            "Dozwolone poziomy: {allowed}",
        ),
    ),
    "invalid_call": (
        (
            "Pozycja {line} nie jest wywołaniem polecenia",
            'Każde wywołanie to {{"command": "<grupa> <polecenie>", "options": '
            "{{...}}}}",
        ),
    ),
    "not_in_batch": (
        (
            "Pozycja {line} to wywołanie, którego nie można uruchomić w serii",
            "Uruchom je osobno",
        ),
    ),
    "not_applicable": (
        ("Opcja {flag} nie ma tu zastosowania", "Kiedy ją podać, opisuje --help"),
    ),
    "usage": (("Niezrozumiały wiersz polecenia", "Opis: {program} --help"),),
    # --- files -----------------------------------------------------------------------
    "encoding": (
        (
            "Plik {path} nie jest tekstem UTF-8 (bajt {position})",
            "Zapisz go jako UTF-8",
        ),
        ("Plik {path} nie jest tekstem UTF-8", "Zapisz go jako UTF-8"),
    ),
    "not_a_file": (("{path} nie jest plikiem", "Podaj plik, nie katalog"),),
    "not_a_directory": (("{path} nie jest katalogiem", "Podaj katalog, nie plik"),),
    "unreadable": (("Nie można odczytać pliku {path}", "Sprawdź uprawnienia"),),
    "invalid_json": (
        (
            "Plik {path} nie jest poprawnym plikiem JSON (wiersz {line}, kolumna "
            "{column})",
            "Popraw plik w tym miejscu",
        ),
        ("Plik {path} nie jest poprawnym plikiem JSON", "Popraw plik"),
        ("To nie jest poprawny JSON", "Popraw tekst"),
    ),
    "output_unwritable": (
        ("Nie można zapisać pliku {path}", "Sprawdź uprawnienia i miejsce na dysku"),
    ),
    # --- tables and series, as the tools that read them say it
    # --------------------------
    "missing_column": (
        ("Plik {path} nie ma kolumny {column}", "Kolumny pliku: {available}"),
    ),
    "ambiguous_column": (
        (
            "W pliku {path} nazwie {column} odpowiada kilka kolumn",
            "Podaj pełną nazwę kolumny: {available}",
        ),
    ),
    "duplicate_column": (("Plik {path} ma powtórzone kolumny: {columns}", ""),),
    "ragged_row": (
        (
            "Plik {path}, wiersz {row}: liczba komórek {cells}, a kolumn {expected}",
            "Popraw ten wiersz",
        ),
    ),
    "invalid_csv": (("Plik {path} nie jest poprawnym plikiem CSV", ""),),
    "bad_number": (
        (
            "Plik {path}, wiersz {row}, kolumna {column}: {value} to nie jest liczba",
            "Popraw wartość albo zostaw pustą komórkę, gdy jej brakuje",
        ),
    ),
    "bad_date": (
        (
            "Plik {path}, wiersz {row}: {value} to nie jest data",
            "Daty mają postać 2024-02-29",
        ),
        (
            "Opcja {flag}, pozycja {row}: {value} to nie jest data",
            "Daty mają postać 2024-02-29",
        ),
    ),
    "time_without_zone": (
        (
            "Wiersz {row}, kolumna {column}: czas {value} nie ma strefy czasowej",
            "Podaj czas w UTC, z literą Z na końcu, np. 2026-01-31T13:00:00Z",
        ),
        (
            "Czas {value} nie ma strefy czasowej",
            "Podaj czas w UTC, z literą Z na końcu, np. 2026-01-31T13:00:00Z",
        ),
    ),
    "names_disagree": (
        (
            "Pola {field} i {former} to jedno pole pod dwiema nazwami, a mają różne "
            "wartości",
            "Zostaw tylko pole {field}",
        ),
    ),
    "dates_not_increasing": (
        (
            "Plik {path}, wiersz {row}: data {value} nie jest późniejsza od "
            "poprzedniej",
            "Daty szeregu mają rosnąć i nie mogą się powtarzać",
        ),
        (
            "Opcja {flag}, pozycja {row}: data {value} nie jest późniejsza od "
            "poprzedniej",
            "Daty szeregu mają rosnąć i nie mogą się powtarzać",
        ),
    ),
    "length_mismatch": (
        ("Opcja {flag}: liczba wartości nie zgadza się z drugą listą", ""),
        ("Plik {path}: listy mają różne długości", ""),
    ),
    "gap_code": (
        (
            "Opcja {flag}: {value} to kod braku danych, a nie wartość (razem: {count})",
            "W pliku zostaw pustą komórkę; wśród wartości podanych wprost pomiń tę "
            "pozycję",
        ),
    ),
    "no_values_in_period": (
        (
            "Brak wartości w wybranych latach",
            "Pierwszy i ostatni rok z wartościami: {available}",
        ),
        ("Brak wartości w wybranych latach", "Wybierz lata, które szereg obejmuje"),
    ),
    # --- settings, credentials, servers ----------------------------------------------
    "credential_in_environment": (
        (
            "Klucz albo hasło jest wpisane w zmiennej środowiskowej, a ma być w pliku",
            "Zapisz je w pliku klucza i usuń zmienną; miejsca tego pliku podaje "
            "{program} config show",
        ),
    ),
    "key_file_unnamed": (
        ("Zmienna z nazwą pliku klucza jest pusta", "Wskaż w niej plik albo ją usuń"),
    ),
    "no_default_port": (
        ("Narzędzie nie ma domyślnego portu serwera", "Podaj port: --port"),
    ),
    "port_in_use": (
        (
            "Port {port} komputera {host} jest zajęty",
            "Zatrzymaj program, który go używa, albo podaj inny: --port",
        ),
    ),
    "invalid_host": (
        ("Nieznany adres nasłuchu: {value}", "Podaj poprawny adres: --host"),
    ),
    # --- codes without a reason ---------------------------------------------------
    "forbidden": (
        (
            "Ścieżka {path} leży poza dozwolonymi katalogami: {allowed_dirs}",
            "Podaj ścieżkę w dozwolonym katalogu",
        ),
    ),
    "missing_dependency": (
        ("Brakuje dodatku {extra}", "Zainstaluj go: {install}"),
        ("Brakuje dodatku {extra}", ""),
    ),
    "internal_error": (
        (
            "Błąd programu: {message}",
            "Zgłoś go razem z poleceniem, danymi i wersją narzędzia",
        ),
    ),
    "io_error": (
        (
            "Błąd zapisu lub odczytu: {path} ({errno})",
            "Sprawdź uprawnienia i miejsce na dysku",
        ),
    ),
    "terminated": (
        (
            "System albo inny program zatrzymał polecenie (sygnał SIGTERM)",
            "Uruchom je ponownie",
        ),
    ),
}
"""The framework's wordings."""


def _fields(document: Mapping[str, Any], program: str) -> dict[str, Any]:
    """Return what a template may name: the details with a value, and a few more."""
    details = document.get("details") or {}
    fields = {k: value for k, value in details.items() if value not in (None, [], "")}
    if "value" in details and "value" not in fields:
        fields["value"] = json.dumps(details["value"])
    for key, name in (("option", "flag"), ("replacement", "replacement_flag")):
        if isinstance(fields.get(key), str):
            fields.setdefault(name, "--" + fields[key].replace("_", "-"))
    if fields.get("expected") == "no value" and "flag" in fields:
        fields["switch"] = fields["flag"]
    if fields.get("expected") == _YEARS and fields["reason"] == "out_of_range":
        fields["years"] = fields["value"]
    if (expected := _EXPECTED.get(str(fields.get("expected")))) is not None:
        fields["expected_pl"] = expected
    if document.get("command"):
        fields.setdefault("command", document["command"])
    if document.get("hint") and document["code"] == "missing_dependency":
        fields.setdefault("install", document["hint"])
    fields.setdefault("message", document["message"])
    return {**fields, "program": program}


def localized_error(
    document: Mapping[str, Any], program: str, texts: ErrorTexts
) -> tuple[str, str] | None:
    """Return the Polish message and hint of an error document.

    Parameters
    ----------
    document : Mapping
        The ``<tool>-error/1`` document.
    program : str
        The name of the program, for the hints.
    texts : ErrorTexts
        The tool's own wordings, before :data:`ERRORS_PL`.

    Returns
    -------
    tuple of (str, str) or None
        The message and the hint (``""`` for none); ``None`` where no wording fits.

    Examples
    --------
    >>> document = {"code": "validation_error", "message": "Option 'a' is required",
    ...             "details": {"option": "a", "reason": "missing_option"}}
    >>> localized_error(document, "toy", {})
    ('Brak wymaganej opcji --a', 'Podaj --a; wszystkie opcje: --help')
    """
    fields = _fields(document, program)
    key = str(fields.get("reason") or document["code"])
    for table in (texts, ERRORS_PL):
        for message, hint in table.get(key, ()):
            try:
                return render(message, fields, "pl"), render(hint, fields, "pl")
            except KeyError:
                continue
    return None
