"""The toy tool's own notice codes, warning and typical ranges."""

from __future__ import annotations

from szkarpawa import (
    FRAMEWORK_NOTICES,
    NoticeSpec,
    SzkarpawaWarning,
    TypicalRange,
    own_text_spec,
    warning_spec,
)


class ShortList(SzkarpawaWarning):
    """A list has fewer values than an estimate needs (a toy warning)."""

    template = "Only {count} value(s), fewer than {minimum}: the mean is uncertain."
    template_pl = "Tylko {count} wartości, mniej niż {minimum}: średnia jest niepewna."
    keys = ("count", "minimum")


NOTICES = FRAMEWORK_NOTICES.extended(
    (
        NoticeSpec(
            "values_removed",
            "warning",
            "{removed} of {total} values are negative and were removed",
            ("removed", "total"),
            template_pl="{removed} z {total} wartości jest ujemnych i je usunięto",
        ),
        warning_spec(ShortList),
        own_text_spec(
            "model_note",
            "info",
            "A note of a model, in its own words.",
        ),
    )
)
"""Every notice code of the toy tool: the framework's, then its own."""

RANGES = (
    TypicalRange(
        method="toy_ratio",
        parameter="denominator",
        minimum=0.5,
        maximum=100.0,
        unit="-",
        source="Toy source of the tests, eq. 1",
        source_pl="Toyowe źródło testów, wzór 1",
    ),
    TypicalRange(
        method="scale",
        parameter="factor",
        minimum=0.0,
        maximum=10.0,
        unit="-",
        source="Toy data of the tests, to be verified",
        source_pl="Toyowe dane testów, do weryfikacji",
        notice="outside_unverified_range",
        verified=False,
    ),
)
"""The toy tool's table of typical ranges."""
