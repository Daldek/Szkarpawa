"""The options that commands share and their labels (AGI-1.3, AGI-2.3, DEV-19.9)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from szkarpawa.catalog.spec import Option

OPTION_LABELS: Final[Mapping[str, tuple[str, str]]] = {
    "calls": ("Calls", "Wywołania"),
    "check": ("Plan only", "Tylko plan"),
    "command": ("Command", "Polecenie"),
    "commands batch input_file": ("File of the calls", "Plik z wywołaniami"),
    "commands guide format": ("Kind of guide", "Rodzaj przewodnika"),
    "cursor": ("Next page", "Następna strona"),
    "force": ("Replace existing files", "Zastąp istniejące pliki"),
    "inject": ("Put into AGENTS.md", "Wstaw do AGENTS.md"),
    "limit": ("Page size", "Liczba pozycji na stronie"),
    "output": ("Output file", "Plik wynikowy"),
}
"""The labels of the options the framework declares or shares, English and Polish, as
:attr:`szkarpawa.Tool.option_labels` gives a tool's own."""

FORCE = Option(
    name="force",
    type="boolean",
    description=(
        "Replace the `output` file if it exists; without it nothing is overwritten."
    ),
    description_pl=(
        "Zastąp plik `output`, jeśli istnieje; bez tej opcji nic nie jest nadpisywane."
    ),
    default=False,
)
CHECK = Option(
    name="check",
    type="boolean",
    description=(
        "Plan without effects: return the target file and its action (`write`, "
        "`replace` or `conflict`) and write nothing."
    ),
    description_pl=(
        "Plan bez skutków: zwróć plik docelowy i jego akcję (`write`, `replace` lub "
        "`conflict`), niczego nie zapisując."
    ),
    default=False,
)
