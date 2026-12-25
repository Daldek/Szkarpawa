"""The operations of the toy tool: one keyword-only function per command."""

from __future__ import annotations

import math
import os
import time
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from szkarpawa import (
    Attribution,
    CalculationError,
    InvalidParameterError,
    JsonResultMixin,
    Notice,
    OperationOutput,
    OutputError,
    RangeTable,
    atomic_output,
    capture_warnings,
    cite,
    conflict_error,
    current_attribution,
    plan_output,
    plan_outputs,
    read_json,
    report_progress,
    year_bounds,
)
from tests.toy.formulas import ratio
from tests.toy.registry import NOTICES, RANGES, ShortList

PROVIDER = Attribution(
    lines=("Źródło danych: dostawca zabawki testów",),
    terms_notice=("Regulamin danych zabawki: https://example.org/terms",),
)
"""The lines of the provider whose data ``net fetch`` takes."""

TYPICAL = RangeTable(RANGES)
"""The toy tool's typical ranges, as its operations check them."""


@dataclass
class AddResult(JsonResultMixin):
    """The sum of ``calc add``.

    Attributes
    ----------
    sum : float
        ``a + b``.
    """

    sum: float


def calc_add(*, a: float, b: float) -> AddResult:
    """Add two numbers (``calc add``).

    Parameters
    ----------
    a, b : float
        The numbers.

    Returns
    -------
    AddResult
        Their sum.
    """
    return AddResult(sum=a + b)


def calc_divide(*, numerator: float, denominator: float) -> OperationOutput:
    """Divide two numbers with the formula ``toy_ratio`` (``calc divide``).

    Parameters
    ----------
    numerator, denominator : float
        The numbers.

    Returns
    -------
    OperationOutput
        ``{"ratio"}`` and the notices of the formula.

    Raises
    ------
    CalculationError
        If the denominator is zero.
    """
    with capture_warnings() as notices:
        value = ratio(numerator, denominator)
    return OperationOutput({"ratio": value}, notices)


def calc_period(*, years: str | None = None) -> dict[str, int | None]:
    """Return the bounds of a period (``calc period``).

    Parameters
    ----------
    years : str, optional
        The years, one period.

    Returns
    -------
    dict
        ``{"first_year", "last_year"}``, ``None`` for an open end.
    """
    first, last = year_bounds(years)
    return {"first_year": first, "last_year": last}


def calc_mean(*, values: list[float], mode: str = "arithmetic") -> OperationOutput:
    """Average the non-negative values of a list (``calc mean``).

    Parameters
    ----------
    values : list of float
        The values; negative ones are removed with a notice.
    mode : {"arithmetic", "geometric"}, optional
        The mean.

    Returns
    -------
    OperationOutput
        ``{"mean", "count"}`` with the notices ``values_removed`` and ``short_list``.

    Raises
    ------
    CalculationError
        If no value is left, or a geometric mean meets a zero.
    """
    kept = [value for value in values if value >= 0]
    notices: list[Notice] = []
    if len(kept) < len(values):
        notices.append(
            NOTICES.notice(
                "values_removed", removed=len(values) - len(kept), total=len(values)
            )
        )
    if not kept:
        raise CalculationError(
            "No value is left to average",
            details={"reason": "no_values"},
        )
    with capture_warnings() as captured:
        if len(kept) < 3:
            warnings.warn(ShortList(count=len(kept), minimum=3), stacklevel=2)
    if mode == "geometric":
        if any(value == 0 for value in kept):
            raise CalculationError(
                "A geometric mean of a zero is zero only by convention",
                details={"reason": "zero_value"},
            )
        mean = math.exp(sum(math.log(value) for value in kept) / len(kept))
    else:
        mean = sum(kept) / len(kept)
    return OperationOutput(
        {"mean": mean, "count": len(kept)}, notices=[*notices, *captured]
    )


def calc_scale(
    *,
    value: float | list[float],
    factor: float | None = None,
    percent: float | None = None,
    record: dict[str, Any] | None = None,
) -> OperationOutput:
    """Scale a number or a list by a factor or a percentage (``calc scale``).

    Parameters
    ----------
    value : float or list of float
        What to scale.
    factor : float, optional
        The factor; or ``percent``.
    percent : float, optional
        The percentage, 100 keeping the value.
    record : dict, optional
        Fields copied into the result (``label``).

    Returns
    -------
    OperationOutput
        ``{"scaled", "factor"}`` and the ``label`` of the record; a factor outside
        the typical range of ``scale.factor`` gives ``outside_unverified_range``.
    """
    used = factor if factor is not None else (percent or 0.0) / 100.0
    with capture_warnings() as notices:
        TYPICAL["scale", "factor"].check(used)
    scaled = (
        [item * used for item in value] if isinstance(value, list) else value * used
    )
    result: dict[str, Any] = {"scaled": scaled, "factor": used}
    if record is not None and "label" in record:
        result["label"] = str(record["label"])
    return OperationOutput(result, notices)


@dataclass
class WriteResult(JsonResultMixin):
    """What ``files write`` wrote.

    Attributes
    ----------
    characters : int
        The characters of the text.
    """

    characters: int


def files_write(
    *,
    text: str,
    output: str | os.PathLike[str],
    attribution: list[str] | None = None,
    force: bool = False,
    check: bool = False,
) -> OperationOutput:
    """Write a text to a file (``files write``).

    Parameters
    ----------
    text : str
        The text.
    output : str or os.PathLike
        The file; an existing one is replaced only with ``force``.
    attribution : list of str, optional
        Lines of the providers of the text, written after it.
    force : bool, optional
        Replace an existing file.
    check : bool, optional
        Return the plan and write nothing.

    Returns
    -------
    OperationOutput
        The characters written and the file; with ``check`` the plan.

    Raises
    ------
    ConflictError
        If the file exists and ``force`` is not given.
    OutputError
        If the file cannot be written.
    """
    plan = plan_outputs({"output": output}, force=force)
    if check:
        return plan_output(plan)
    if (error := conflict_error(plan)) is not None:
        raise error
    cite(attribution)
    lines = current_attribution().lines
    content = text if not lines else text + "\n" + "\n".join(lines)
    target = Path(plan.targets[0].path)
    try:
        with atomic_output(target) as temporary:
            temporary.write_text(content, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise OutputError(
            f"Cannot write {target}: {exc}",
            details={"path": str(target), "reason": "output_unwritable"},
        ) from exc
    return OperationOutput(
        WriteResult(characters=len(content)), files=(target,), replaced=plan.replaced
    )


def files_read(*, input_file: str | os.PathLike[str]) -> dict[str, Any]:
    """Read the keys of a JSON object (``files read``).

    The fields ``attribution`` and ``terms_notice`` of the object are its providers'
    lines, which the result carries.

    Parameters
    ----------
    input_file : str or os.PathLike
        A JSON object.

    Returns
    -------
    dict
        ``{"keys"}``, sorted.

    Raises
    ------
    InvalidParameterError
        If the file holds no JSON object.
    """
    document = read_json(input_file)
    if not isinstance(document, dict):
        raise InvalidParameterError(
            "The input file holds no JSON object",
            details={"option": "input_file", "reason": "not_an_object"},
        )
    cite(document.get("attribution") or (), document.get("terms_notice") or ())
    return {"keys": sorted(document)}


def slow_count(*, steps: int = 3, delay_s: float = 0.0) -> dict[str, Any]:
    """Count to ``steps``, sleeping ``delay_s`` each step (``slow count``).

    Parameters
    ----------
    steps : int, optional
        How far to count.
    delay_s : float, optional
        The pause of each step [s].

    Returns
    -------
    dict
        ``{"counted"}``.
    """
    report_progress(0, steps)
    for done in range(1, steps + 1):
        if delay_s:
            time.sleep(delay_s)
        report_progress(done, steps)
    return {"counted": steps}


def net_fetch(*, key: str) -> OperationOutput:
    """Fetch a value of a provider, offline in the toy (``net fetch``).

    Parameters
    ----------
    key : str
        What to fetch.

    Returns
    -------
    OperationOutput
        ``{"key", "value"}`` with the provider's lines.
    """
    return OperationOutput({"key": key, "value": len(key)}, attribution=PROVIDER)


def view_serve(*, port: int = 8000) -> dict[str, Any]:
    """Return the address a viewer would serve on (``view serve``).

    Parameters
    ----------
    port : int, optional
        The port.

    Returns
    -------
    dict
        ``{"url"}``.
    """
    return {"url": f"http://127.0.0.1:{port}/"}
