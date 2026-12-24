"""Tests for the generic terminal summary of results and errors.

Ported from Hydrolog's ``tests/unit/test_cli_render.py``. The results are those of a
command of their own (``demo run`` of the toy tool); the framework's documents
(``toy-plan/1``...) and the toy's renderer of ``toy-calc-add/1`` are the running tool's.
The words of a summary are the CLI's texts (:func:`text`): the tests check where each
stands and what it shows, not its wording.
"""

from __future__ import annotations

import dataclasses
import random
import re

import pytest

from szkarpawa import (
    Command,
    InvalidParameterError,
    Option,
    Rendered,
    error_document,
)
from szkarpawa.cli import render
from szkarpawa.cli.render import (
    format_number,
    render_error,
    render_notices,
    render_result,
)
from szkarpawa.cli.texts import text
from tests.toy import TOOL

COMMAND = Command(
    name="demo run",
    operation_id="toy_demo_run",
    summary="Summary.",
    summary_pl="Podsumowanie.",
    description="Description.",
    description_pl="Opis.",
    function="tests.toy.operations.demo_run",
    options=(
        Option("length_km", "number", "Length", "Długość", unit="km"),
        Option("values", "number_list", "Values", "Wartości", unit="mm"),
        Option("mode", "string", "Mode", "Tryb"),
    ),
    result_schema="toy-demo-run/1",
    examples=({"length_km": 1.0},),
    example_results=({},),
)
DIGEST = "ab" * 32


def _label(key, lang="pl", **values):
    """A word of the summary in ``lang``."""
    return text(key, lang, **values)


def _render(
    result=None,
    *,
    inputs=None,
    notices=(),
    files=(),
    lang="pl",
    width=100,
    page=None,
    tool=TOOL,
    **envelope,
):
    """Render the envelope of ``demo run``; ``files`` go to ``result.files``."""
    if files:
        result = {**(result or {}), "files": list(files)}
    data = {"inputs": inputs or {}, "result": result, "notices": list(notices)}
    if page is not None:
        data["page"] = page
    return render_result(tool, {**data, **envelope}, COMMAND, lang, width)


def _table(lines):
    """The cells of a table, by the columns of the rule under its header."""
    header, rule, *rows = lines
    starts = [match.start() for match in re.finditer(r"-+", rule)]
    bounds = [*starts, None]
    assert rule == "  ".join("-" * len(m.group()) for m in re.finditer(r"-+", rule))
    return [
        [line[bounds[i] : bounds[i + 1]].strip() for i in range(len(starts))]
        for line in (header, *rows)
    ]


def _file_line(path, status, size, lang="pl"):
    """The line of a written file: path, status, size and the start of its digest."""
    shown = _label(f"file_{status}", lang)
    size_text = _label("file_bytes", lang, size=size)
    return f"  {path}  ({shown}, {size_text}, sha256 {DIGEST[:12]}…)"


class TestFormatNumber:
    """Six significant digits, whole numbers without a fraction."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (3.0, "3"),
            (-0.0, "0"),
            (85.97330594494066, "85.9733"),
            (0.30000000000000004, "0.3"),
            (1234567.891, "1234568"),
            (1e15, "1000000000000000"),
            (0.0000123, "1.23e-05"),
            (float("inf"), "inf"),
            (float("-inf"), "-inf"),
            (float("nan"), "nan"),
        ],
    )
    def test_format(self, value, expected):
        assert format_number(value) == expected


class TestScalars:
    """Aligned ``key: value`` lines with units, in Polish and English."""

    def test_polish_summary_with_units(self):
        summary = _render(
            {"ratio": 85.97330594494066, "ok": True, "note": None},
            inputs={"length_km": 8.2, "mode": "fast"},
        )
        assert summary.splitlines() == [
            "demo run: Podsumowanie.",
            f"{_label('input')}:",
            "  length_km: 8.2 km",
            "  mode:      fast",
            f"{_label('result')}:",
            "  ratio: 85.9733",
            f"  ok:    {_label('yes')}",
            f"  note:  {_label('none')}",
        ]

    def test_english_summary(self):
        summary = _render({"ok": False, "note": None}, inputs={"mode": "x"}, lang="en")
        assert summary.splitlines() == [
            "demo run: Summary.",
            f"{_label('input', 'en')}:",
            "  mode: x",
            f"{_label('result', 'en')}:",
            f"  ok:   {_label('no', 'en')}",
            f"  note: {_label('none', 'en')}",
        ]

    def test_unit_is_not_added_to_text_values(self):
        summary = _render({}, inputs={"length_km": "n/a"})
        assert summary.splitlines()[2] == "  length_km: n/a"

    def test_unit_follows_a_numeric_list(self):
        summary = _render({}, inputs={"values": [1.5, 2, 3]})
        assert "  values: [1.5, 2, 3] mm" in summary.splitlines()

    @pytest.mark.parametrize(
        ("result", "shown"),
        [(5, "5"), (2.5, "2.5"), ("ok", "ok"), ([1, 2], "[1, 2]")],
    )
    def test_scalar_and_short_list_results(self, result, shown):
        assert _render(result).splitlines()[-1] == f"{_label('result')}: {shown}"

    def test_multiline_text_result_is_an_indented_block(self):
        summary = _render("first\nsecond\n", inputs={"mode": "x"}, lang="en")
        assert summary.splitlines()[3:] == [
            f"{_label('result', 'en')}:",
            "  first",
            "  second",
        ]
        assert not summary.endswith("\n")

    def test_empty_containers(self):
        lines = _render({"a": {}, "b": []}).splitlines()
        assert "  a: {}" in lines
        assert "  b: []" in lines
        assert _render({}).splitlines()[-1] == f"{_label('result')}: {{}}"
        assert _render([]).splitlines()[-1] == f"{_label('result')}: []"


class TestNesting:
    """Nested objects are indented and bounded in depth."""

    def test_nested_objects_are_indented(self):
        summary = _render({"outer": {"a": 1, "inner": {"b": [1, 2, 3]}}, "z": 2})
        assert summary.splitlines()[2:] == [
            "  outer:",
            "    a: 1",
            "    inner:",
            "      b: [1, 2, 3]",
            "  z: 2",
        ]

    def test_objects_below_the_depth_limit_become_compact_json(self):
        # The result itself is level 1; the object at level MAX_DEPTH is compacted.
        deep = {"l1": {"l2": {"l3": {"l4": {"l5": 1}}}}}
        assert _render(deep).splitlines()[2:] == [
            "  l1:",
            "    l2:",
            "      l3:",
            '        l4: {"l5":1}',
        ]


class TestLists:
    """Lists of scalars are summarized; records become tables or blocks."""

    def test_long_numeric_list_shows_head_last_count_and_range(self):
        summary = _render({"series": list(range(1, 31))})
        assert summary.endswith("series: [1, 2, 3, 4, 5, …, 30] (n=30, min=1, max=30)")

    def test_long_list_of_text_has_no_range(self):
        summary = _render({"names": [f"n{i}" for i in range(12)]})
        assert summary.endswith("names: [n0, n1, n2, n3, n4, …, n11] (n=12)")

    def test_long_text_items_are_listed_one_per_line(self):
        sections = [
            f"{number}. Section with a rather long title" for number in range(1, 8)
        ]
        lines = _render({"sections": sections, "n": 7}).splitlines()
        assert lines[2:6] == [
            "  sections:",
            "    - 1. Section with a rather long title",
            "    - 2. Section with a rather long title",
            "    - 3. Section with a rather long title",
        ]
        assert lines[-1] == "  n: 7"

    def test_bullets_are_limited_with_a_note(self):
        items = [
            f"item {number} " + "x" * 30 for number in range(render.RECORD_BLOCKS + 5)
        ]
        lines = _render({"items": items}, lang="en").splitlines()
        assert lines[-1] == "    " + _label("more_items", "en", count=5)
        bullets = [line for line in lines if line.startswith("    - ")]
        assert len(bullets) == render.RECORD_BLOCKS

    def test_none_in_numbers_is_skipped_for_the_range(self):
        values = [None, 4.0, 9.0] + [5.0] * 8
        assert "(n=11, min=4, max=9)" in _render({"v": values})

    def test_records_become_a_table_with_right_aligned_numbers(self):
        summary = _render([{"name": "a", "value": 1}, {"name": "bb", "value": 2.5}])
        assert summary.splitlines()[1:] == [
            f"{_label('result')} (2):",
            "  name  value",
            "  ----  -----",
            "  a         1",
            "  bb      2.5",
        ]

    def test_short_nested_cells_stay_in_the_table(self):
        records = [{"name": "forest", "share": {"A": 30, "B": 55}}]
        summary = _render(records)
        assert '{"A":30,"B":55}' in summary
        assert not any(line.startswith("  - ") for line in summary.splitlines())

    def test_records_with_long_nested_cells_become_blocks(self):
        records = [
            {"name": "alpha", "info": {"k": list(range(30))}, "v": 1},
            {"name": "beta", "info": {"k": [1]}, "v": 2},
        ]
        assert _render(records).splitlines()[1:] == [
            f"{_label('result')} (2):",
            "  - name: alpha",
            "    info:",
            "      k: [0, 1, 2, 3, 4, …, 29] (n=30, min=0, max=29)",
            "    v:    1",
            "  - name: beta",
            "    info:",
            "      k: [1]",
            "    v:    2",
        ]

    def test_missing_keys_are_shown_as_empty_values(self):
        lines = _render([{"a": 1}, {"a": 2, "b": "x"}]).splitlines()
        assert lines[-2:] == [f"  1  {_label('none')}", "  2  x"]

    def test_table_rows_are_limited_with_a_note(self):
        lines = _render([{"k": i} for i in range(render.RECORD_ROWS + 60)]).splitlines()
        assert lines[-1] == "  " + _label("more_items", count=60)
        assert lines[-2].strip() == str(render.RECORD_ROWS - 1)

    def test_a_few_rows_over_the_limit_are_shown_in_full(self):
        total = render.RECORD_ROWS + 2
        lines = _render([{"k": i} for i in range(total)]).splitlines()
        assert [line.strip() for line in lines[4:]] == [str(i) for i in range(total)]

    def test_blocks_are_limited_with_a_note(self):
        records = [
            {"a": {"x": list(range(40))}} for _ in range(render.RECORD_BLOCKS + 5)
        ]
        summary = _render(records, lang="en")
        assert summary.splitlines()[-1] == "  " + _label("more_items", "en", count=5)
        assert summary.count("  - a:") == render.RECORD_BLOCKS


class TestOddShapes:
    """Values that fit no table or line."""

    def test_multiline_text_field_becomes_an_indented_block(self):
        summary = _render({"note": "first\nsecond", "n": 1})
        assert summary.splitlines()[2:] == [
            "  note:",
            "    first",
            "    second",
            "  n: 1",
        ]

    def test_empty_record_among_blocks(self):
        records = [{}, {"a": {"x": list(range(40))}}]
        lines = _render(records).splitlines()
        assert lines[2] == "  - {}"
        assert lines[3] == "  - a:"

    def test_records_without_fields_are_listed_not_tabulated(self):
        assert _render([{}, {}]).splitlines()[1:] == [
            f"{_label('result')} (2):",
            "  - {}",
            "  - {}",
        ]

    def test_mixed_list_is_compact_json(self):
        assert _render({"m": [1, {"a": 1}]}).splitlines()[-1] == '  m: [1,{"a":1}]'
        assert _render([1, {"a": 1}]).splitlines()[-1] == (
            _label("result") + ': [1,{"a":1}]'
        )

    def test_long_compact_json_is_shortened(self):
        line = _render({"m": [{"k": list(range(200))}, 1]}, width=60).splitlines()[-1]
        assert line.endswith("…") and len(line) <= 60


class TestTables:
    """Fitting tables to the terminal."""

    def test_long_text_is_wrapped_and_numbers_are_not_cut(self):
        records = [
            {
                "id": "a",
                "text": "alpha beta gamma delta epsilon zeta eta theta",
                "n": 1234567.891,
            },
            {"id": "bb", "text": "short", "n": 2},
        ]
        assert _render(records, width=40).splitlines()[1:] == [
            f"{_label('result')} (2):",
            "  id  text                             n",
            "  --  -------------------------  -------",
            "  a   alpha beta gamma delta     1234568",
            "      epsilon zeta eta theta",
            "  bb  short                            2",
        ]

    def test_wide_numeric_table_keeps_its_headers(self):
        summary = _render(
            [{"a_long_header_name": 1, "another_long_header": 2}], width=30
        )
        header = summary.splitlines()[2]
        assert "a_long_header_name" in header and "another_long_header" in header

    def test_a_long_word_is_broken_instead_of_cut(self):
        path = "/very/long/path/" + "x" * 80 + ".csv"
        lines = _render([{"p": path}], width=50).splitlines()
        assert "".join(line.strip() for line in lines[4:]) == path
        assert all(len(line) <= 50 for line in lines[1:])


class TestArrays:
    """Parallel numeric arrays become one table of the first rows."""

    def test_two_long_arrays_make_a_table_with_a_note(self):
        times = list(range(0, 100, 5))
        flows = [index / 4 for index in range(20)]
        summary = _render({"t_min": times, "q": flows, "peak": 4.75})
        assert summary.splitlines()[1:] == [
            f"{_label('result')}:",
            "  t_min     q",
            "  -----  ----",
            "      0     0",
            "      5  0.25",
            "     10   0.5",
            "     15  0.75",
            "     20     1",
            "     25  1.25",
            "     30   1.5",
            "     35  1.75",
            "     40     2",
            "     45  2.25",
            "     50   2.5",
            "     55  2.75",
            "  " + _label("more_items", count=8),
            "",
            "  peak: 4.75",
        ]

    def test_arrays_just_over_the_limit_are_shown_in_full(self):
        count = render.ARRAY_ROWS + 2
        lines = _render({"t": list(range(count)), "q": list(range(count))}).splitlines()
        assert [line.split() for line in lines[4:]] == [
            [str(i), str(i)] for i in range(count)
        ]

    def test_a_lone_long_array_is_summarized_in_a_line(self):
        lines = _render({"t": list(range(40)), "q": list(range(41))}).splitlines()
        assert "  t: [0, 1, 2, 3, 4, …, 39] (n=40, min=0, max=39)" in lines
        assert "  q: [0, 1, 2, 3, 4, …, 40] (n=41, min=0, max=40)" in lines

    def test_short_arrays_stay_in_lines(self):
        summary = _render({"t": [0, 5, 10], "q": [1, 2, 3]})
        assert summary.splitlines()[-2:] == ["  t: [0, 5, 10]", "  q: [1, 2, 3]"]


class TestResultSchema:
    """The ``schema`` of a result and its ``files`` are sections, not fields."""

    def test_schema_of_the_result_is_not_listed_as_a_field(self):
        summary = _render({"schema": "toy-demo-run/1", "x": 1}, lang="en")
        assert summary.splitlines() == [
            "demo run: Summary.",
            f"{_label('result', 'en')}:",
            "  x: 1",
        ]

    def test_a_schema_key_further_down_is_an_ordinary_field(self):
        summary = _render({"outer": {"schema": "plain text"}}, lang="en")
        assert summary.splitlines()[-1] == "    schema: plain text"


class TestToolRenderers:
    """A result whose schema the tool renders is shown in the tool's own lines."""

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_the_toy_renders_its_sum(self, lang):
        command = TOOL.get_command("calc add")
        data = TOOL.run_command(command, {"a": 1.5, "b": 2}).to_dict()
        own = TOOL.renderers["toy-calc-add/1"](data["result"], lang)

        lines = render_result(TOOL, data, command, lang).splitlines()

        assert lines == [f"calc add: {command.summarize(lang)}", *own]

    def test_the_sections_after_the_result_follow_the_tool_lines(self):
        command = TOOL.get_command("calc add")
        data = TOOL.run_command("calc plus", {"a": 1, "b": 2}).to_dict()
        own = TOOL.renderers["toy-calc-add/1"](data["result"], "en")

        lines = render_result(TOOL, data, command, "en").splitlines()

        assert lines[1 : 1 + len(own)] == own
        assert len(lines) == 1 + len(own), "the notices go to standard error"
        assert render_notices(TOOL, data, "en").startswith("Warning (deprecated): ")

    def test_without_a_renderer_the_result_has_the_generic_layout(self):
        plain = dataclasses.replace(TOOL, renderers={})
        command = TOOL.get_command("calc add")
        data = TOOL.run_command(command, {"a": 1.5, "b": 2}).to_dict()

        lines = render_result(plain, data, command, "en").splitlines()

        assert lines[1:] == [
            f"{_label('input', 'en')}:",
            "  a: 1.5",
            "  b: 2",
            f"{_label('result', 'en')}:",
            "  sum:   3.5",
            "  total: 3.5",
        ]


class TestRenderedWithoutTitle:
    """A renderer's ``Rendered(title=False)`` drops the title; ``None`` is generic."""

    def test_no_title_line_and_the_sections_still_follow(self):
        tool = dataclasses.replace(
            TOOL,
            renderers={
                "toy-demo-run/1": lambda result, lang: Rendered(
                    ["# A", "b"], title=False
                )
            },
        )
        summary = _render(
            {"schema": "toy-demo-run/1", "markdown": "# A\nb"},
            attribution=["Source: x"],
            lang="en",
            tool=tool,
        )

        assert summary.splitlines() == [
            "# A",
            "b",
            f"{_label('sources', 'en')}:",
            "  Source: x",
        ]

    def test_rendered_with_a_title_is_a_plain_list(self):
        tool = dataclasses.replace(
            TOOL, renderers={"toy-demo-run/1": lambda result, lang: Rendered(["x"])}
        )

        summary = _render({"schema": "toy-demo-run/1"}, lang="en", tool=tool)

        assert summary.splitlines() == ["demo run: Summary.", "x"]

    def test_a_renderer_returning_none_keeps_the_generic_layout(self):
        tool = dataclasses.replace(
            TOOL, renderers={"toy-demo-run/1": lambda result, lang: None}
        )

        summary = _render(
            {"schema": "toy-demo-run/1", "x": 1},
            inputs={"mode": "fast"},
            lang="en",
            tool=tool,
        )

        assert summary.splitlines() == [
            "demo run: Summary.",
            f"{_label('input', 'en')}:",
            "  mode: fast",
            f"{_label('result', 'en')}:",
            "  x: 1",
        ]


class TestResultView:
    """A tool's ``result_view`` is what the generic layout shows of a result."""

    @staticmethod
    def _view(result, lang):
        return {**result, "drawing": f"SVG, {len(result['drawing'])} B"}

    def test_the_view_replaces_the_result_and_keeps_the_inputs(self):
        tool = dataclasses.replace(TOOL, result_view=self._view)

        summary = _render(
            {"schema": "toy-demo-run/1", "drawing": "<svg></svg>", "n": 2},
            inputs={"mode": "fast"},
            lang="en",
            tool=tool,
        )

        assert summary.splitlines()[1:] == [
            f"{_label('input', 'en')}:",
            "  mode: fast",
            f"{_label('result', 'en')}:",
            "  drawing: SVG, 11 B",
            "  n:       2",
        ]

    def test_the_view_gets_the_result_without_its_envelope_keys_and_the_lang(self):
        seen = []
        tool = dataclasses.replace(
            TOOL, result_view=lambda result, lang: seen.append((result, lang)) or result
        )

        _render({"schema": "toy-demo-run/1", "x": 1}, files=[], lang="pl", tool=tool)

        assert seen == [({"x": 1}, "pl")]


class TestIntervals:
    """The first level's bounds stand beside the estimates; the levels in one line."""

    TOOL = dataclasses.replace(
        TOOL, interval_estimates=("quantiles", "annual_median_values")
    )

    @staticmethod
    def _interval(level, method, lower, upper):
        return {
            "confidence_level": level,
            "ci_method": method,
            "ci_lower": lower,
            "ci_upper": upper,
            "ci_samples": None,
        }

    def test_inline_quantiles_carry_the_bounds_of_the_first_level(self):
        fit = {
            "quantiles": [10.0, 20.0, 30.0],
            "intervals": [
                self._interval(0.68, "delta", [9.5, 18.25, None], [10.5, 21.0, None]),
                self._interval(0.95, "delta", [9.0, 17.0, None], [11.0, 23.0, None]),
            ],
        }
        summary = _render({"fit": fit}, lang="en", tool=self.TOOL)
        assert summary.splitlines()[-2:] == [
            "    quantiles: [10 [9.5–10.5], 20 [18.25–21], 30]",
            "    intervals: 0.68 delta, 0.95 delta",
        ]

    def test_an_interval_not_computed_leaves_the_quantiles_alone(self):
        fit = {
            "quantiles": [10.0, 20.0],
            "intervals": [self._interval(0.95, None, None, None)],
        }
        summary = _render(fit, lang="en", tool=self.TOOL)
        assert summary.splitlines()[-2:] == [
            "  quantiles: [10, 20]",
            f"  intervals: 0.95 {_label('none', 'en')}",
        ]

    def test_a_long_curve_gets_columns_of_the_bounds(self):
        count = 10
        result = {
            "curve_exceedance_percents": [float(p) for p in range(count)],
            "annual_median_values": [float(100 - p) for p in range(count)],
            "intervals": [
                self._interval(
                    0.9,
                    "order_statistics",
                    [float(99 - p) for p in range(count)],
                    [float(101 - p) for p in range(count)],
                )
            ],
        }
        lines = _render(result, lang="en", tool=self.TOOL).splitlines()
        assert lines[2].split() == [
            "curve_exceedance_percents",
            "annual_median_values",
            "ci_lower",
            "ci_upper",
        ]
        assert lines[4].split() == ["0", "100", "99", "101"]
        assert lines[-1] == "  intervals: 0.9 order_statistics"

    def test_without_estimate_fields_intervals_are_an_ordinary_field(self):
        fit = {
            "quantiles": [10.0],
            "intervals": [self._interval(0.95, "delta", [9.0], [11.0])],
        }
        lines = _render(fit, lang="en").splitlines()
        assert "  quantiles: [10]" in lines
        assert "  intervals (1):" in lines


class TestPlan:
    """The plan of ``--check`` lists each target with its action."""

    PLAN = {
        "schema": "toy-plan/1",
        "targets": [
            {"option": "output", "path": "/tmp/a.md", "action": "write"},
            {
                "option": "output_b",
                "path": "/tmp/b.md",
                "action": "conflict",
                "reason": "output_exists",
            },
            {"option": "output_c", "path": "/tmp/c.md", "action": "replace"},
        ],
    }

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_plan_with_a_conflict(self, lang):
        lines = _render(self.PLAN, lang=lang).splitlines()
        assert lines[:2] == [
            f"demo run: {COMMAND.summarize(lang)}",
            _label("plan_title", lang),
        ]
        assert _table(lines[2:-1]) == [
            [
                _label("plan_action", lang),
                _label("plan_option", lang),
                _label("plan_path", lang),
                _label("plan_note", lang),
            ],
            [_label("plan_write", lang), "output", "/tmp/a.md", ""],
            [
                _label("plan_conflict", lang),
                "output_b",
                "/tmp/b.md",
                _label("plan_output_exists", lang),
            ],
            [_label("plan_replace", lang), "output_c", "/tmp/c.md", ""],
        ]
        assert lines[-1] == _label("plan_blocked", lang)

    def test_plan_without_a_conflict_has_no_warning(self):
        plan = {**self.PLAN, "targets": [self.PLAN["targets"][0]]}
        lines = _render(plan).splitlines()
        assert _table(lines[2:]) == [
            [
                _label("plan_action"),
                _label("plan_option"),
                _label("plan_path"),
                _label("plan_note"),
            ],
            [_label("plan_write"), "output", "/tmp/a.md", ""],
        ]

    def test_plan_without_targets(self):
        plan = {"schema": "toy-plan/1", "targets": []}
        assert _render(plan, lang="en").splitlines()[1:] == [
            _label("plan_title", "en"),
            _label("plan_empty", "en"),
        ]

    def test_the_plan_of_another_tool_is_an_ordinary_result(self):
        """The framework's documents are the running tool's (``<tool>-plan/1``)."""
        plan = {"schema": "other-plan/1", "targets": []}
        assert _render(plan, lang="en").splitlines()[1:] == [
            f"{_label('result', 'en')}:",
            "  targets: []",
        ]


class TestCommandList:
    """``commands list`` is a table of names and summaries, then the page."""

    ENTRIES = [
        {"name": "calc add", "operation_id": "toy_calc_add", "summary": "X"},
        {"name": "demo run", "operation_id": "toy_demo_run", "summary": "Own"},
    ]

    def _document(self):
        return {"schema": "toy-command-list/1", "commands": self.ENTRIES}

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_summaries_come_from_the_catalog_in_the_language(self, lang):
        lines = _render(self._document(), lang=lang).splitlines()
        add = TOOL.get_command("calc add")
        assert _table(lines[1:5]) == [
            [_label("command", lang), _label("summary", lang)],
            ["calc add", add.summarize(lang)],
            ["demo run", "Own"],
        ]

    def test_complete_listing_reports_the_total(self):
        page = {"total": 2, "truncated": False, "next_cursor": None}
        lines = _render(self._document(), lang="en", page=page).splitlines()
        assert lines[-1] == _label("page_total", "en", total=2)

    def test_truncated_listing_names_the_next_cursor(self):
        page = {"total": 40, "truncated": True, "next_cursor": "2"}
        lines = _render(self._document(), lang="en", page=page).splitlines()
        assert lines[-2:] == [
            _label("page_shown", "en", shown=2, total=40),
            _label("page_next", "en", cursor="2"),
        ]


class TestCatalog:
    """``commands schema``: each command with its options, without a title line."""

    def test_the_description_of_a_command_starts_with_its_name(self):
        document = TOOL.command_schema("calc mean").to_dict()
        lines = _render(document, lang="en").splitlines()
        assert (
            lines[0]
            == "calc mean (toy_calc_mean): " + document["commands"][0]["summary"]
        )
        assert any(line.split()[:2] == ["values", "array[number]"] for line in lines)
        assert "  mode: geometric = The count-th root of the product." in lines

    def test_the_polish_texts_are_shown_in_polish(self):
        command = TOOL.get_command("calc mean")
        document = TOOL.command_schema(command).to_dict()
        lines = _render(document).splitlines()
        assert lines[0] == f"calc mean (toy_calc_mean): {command.summary_pl}"
        assert (
            f"  mode: geometric = {command.option('mode').meanings_pl['geometric']}"
            in lines
        )


def _credential(name, source, *, hidden=False):
    files = [f"keys/{name}.key", f"{name}_FILE"]
    return {"name": name, "files": files, "source": source, "hidden": hidden}


class TestConfigShow:
    """``config show``: settings with their source, the file, credentials, store."""

    DOCUMENT = {
        "schema": "toy-config/1",
        "settings": [
            {"key": "lang", "value": "pl", "source": "default"},
            {"key": "log_level", "value": "debug", "source": "file", "name": "[x]"},
        ],
        "config_file": {"path": "/x/nogat.toml", "exists": True},
        "credentials": [
            _credential("TOKEN", None),
            _credential("API", "API_FILE"),
            _credential("FRONT", "keys/FRONT.key", hidden=True),
        ],
        "store": None,
    }

    def test_english(self):
        lines = _render(self.DOCUMENT, lang="en").splitlines()
        assert _table(lines[1:5]) == [
            [
                _label("config_setting", "en"),
                _label("config_value", "en"),
                _label("config_source", "en"),
            ],
            ["lang", "pl", _label("source_default", "en")],
            ["log_level", "debug", _label("source_file", "en") + " ([x])"],
        ]
        assert lines[5:] == [
            _label(
                "config_file",
                "en",
                path="/x/nogat.toml",
                state=_label("config_file_exists", "en"),
            ),
            f"{_label('config_credentials', 'en')}:",
            "  TOKEN: missing (keys/TOKEN.key, TOKEN_FILE)",
            "  API: present, from API_FILE",
            "  FRONT: present, from keys/FRONT.key; FRONT_FILE is ignored",
            f"{_label('config_store', 'en')}: {_label('none', 'en')}",
        ]

    def test_polish_without_credentials_and_file(self):
        document = {
            **self.DOCUMENT,
            "credentials": [],
            "config_file": {"path": "/x/nogat.toml", "exists": False},
            "store": {
                "root": "/data",
                "source": "env",
                "name": "TOY_ROOT",
                "exists": True,
                "size_bytes": 102,
            },
        }
        assert _render(document).splitlines()[-3:] == [
            _label(
                "config_file",
                path="/x/nogat.toml",
                state=_label("config_file_absent"),
            ),
            f"{_label('config_credentials')}: {_label('none')}",
            f"{_label('config_store')}: /data ({_label('source_env')}; 102 B)",
        ]


class TestGuide:
    """``commands guide`` prints the guide itself, or the file it wrote."""

    def test_guide_text_is_printed_as_it_is(self):
        document = {"schema": "toy-guide/1", "text": "# Toy\n\nbody\n"}
        assert _render(document) == "# Toy\n\nbody"

    def test_written_guide_shows_the_title_and_the_file(self):
        record = {
            "path": "/tmp/llms.txt",
            "size_bytes": 10,
            "sha256": DIGEST,
            "status": "written",
        }
        document = {"schema": "toy-guide/1", "files": [record]}
        assert _render(document, lang="en").splitlines() == [
            "demo run: Summary.",
            f"{_label('files', 'en')}:",
            _file_line("/tmp/llms.txt", "written", 10, "en"),
        ]


class TestSectionsAfterTheResult:
    """The providers' lines and the written files; the notices go to standard error."""

    RECORD = {
        "path": "/tmp/a.tif",
        "size_bytes": 12,
        "sha256": DIGEST,
        "status": "written",
    }

    def test_files(self):
        summary = _render(
            {"x": 1},
            files=[
                self.RECORD,
                {**self.RECORD, "path": "/tmp/b.tif", "status": "replaced"},
            ],
        )
        assert summary.splitlines()[-3:] == [
            f"{_label('files')}:",
            _file_line("/tmp/a.tif", "written", 12),
            _file_line("/tmp/b.tif", "replaced", 12),
        ]

    def test_notices_are_worded_by_their_code_in_the_language(self):
        details = {"count": 1, "minimum": 3}
        english = TOOL.notices["short_list"].message(details)
        data = {
            "notices": [
                {
                    "level": "warning",
                    "code": "short_list",
                    "message": english,
                    "details": details,
                },
                {"level": "warning", "code": "short_list", "message": "Its text"},
                {"level": "info", "code": "model_note", "message": "FYI"},
                {"level": "info", "code": "unknown", "message": "FYI"},
            ]
        }
        polish = TOOL.notices["short_list"].message_pl(details)
        assert polish != english
        assert render_notices(TOOL, data, "pl").splitlines() == [
            f"Ostrzeżenie (short_list): {polish}",
            "Ostrzeżenie (short_list): Its text",
            "Informacja (model_note): FYI",
            "Informacja (unknown): FYI",
        ]
        assert render_notices(TOOL, data, "en").splitlines()[0] == (
            f"Warning (short_list): {english}"
        )

    @pytest.mark.parametrize("lang", ["pl", "en"])
    def test_providers_lines_come_verbatim(self, lang):
        summary = _render(
            {"x": 1},
            lang=lang,
            attribution=["Źródło danych: dostawca"],
            terms_notice=["Regulamin: https://example.org/terms"],
        )
        assert summary.splitlines()[-3:] == [
            f"{_label('sources', lang)}:",
            "  Źródło danych: dostawca",
            "  Regulamin: https://example.org/terms",
        ]

    def test_files_are_listed_once_not_among_the_result_fields(self):
        summary = _render({"x": 1}, files=[self.RECORD], lang="en")
        assert summary.count("/tmp/a.tif") == 1
        assert summary.splitlines()[:3] == [
            "demo run: Summary.",
            f"{_label('result', 'en')}:",
            "  x: 1",
        ]

    def test_no_empty_sections(self):
        lines = _render({"x": 1}, attribution=[], terms_notice=[]).splitlines()
        assert lines == ["demo run: Podsumowanie.", f"{_label('result')}:", "  x: 1"]


class TestErrors:
    """Readable error text: title, message, hint."""

    def test_polish_error_with_hint(self):
        document = {
            "code": "validation_error",
            "title": "Nieprawidłowe dane wejściowe",
            "message": "Line 1\nLine 2",
            "hint": "Do this.",
        }
        assert render_error(document, "pl", TOOL).splitlines() == [
            f"{_label('error')} (validation_error): Nieprawidłowe dane wejściowe",
            "  Line 1",
            "  Line 2",
            f"{_label('hint')}: Do this.",
        ]

    def test_english_error_without_message_and_hint(self):
        document = {
            "code": "not_found",
            "title": "Not found",
            "message": "",
            "hint": None,
        }
        assert render_error(document, "en", TOOL) == (
            f"{_label('error', 'en')} (not_found): Not found"
        )

    def test_polish_words_the_reason_and_the_tools_own_wording_comes_first(self):
        document = {
            "code": "validation_error",
            "title": "T",
            "message": "Option 'a' is required",
            "hint": "Give 'a'.",
            "details": {"option": "a", "reason": "missing_option", "why": "x"},
        }
        assert render_error(document, "pl", TOOL).splitlines()[1:] == [
            "  Brak wymaganej opcji --a",
            f"{_label('hint')}: Podaj --a; wszystkie opcje: --help",
        ]
        own = dataclasses.replace(
            TOOL,
            error_texts_pl={
                "missing_option": (("Nie ma {absent}", ""), ("Brak {flag}: {why}", ""))
            },
        )
        assert render_error(document, "pl", own).splitlines()[1:] == ["  Brak --a: x"]

    @pytest.mark.parametrize(
        ("details", "said"),
        [
            (
                {"reason": "wrong_type", "expected": "number", "value": ""},
                '  Opcja --a: "" to nie jest liczba',
            ),
            (
                {
                    "reason": "wrong_type",
                    "expected": "number",
                    "value": None,
                    "index": 1,
                },
                "  Opcja --a, element 1 (licząc od 0): null to nie jest liczba",
            ),
            (
                {"reason": "wrong_type", "expected": "JSON value"},
                "  Opcja --a: wartość ma zły typ",
            ),
            (
                {"reason": "wrong_type", "expected": "no value"},
                "  Opcja --a nie przyjmuje wartości",
            ),
            (
                {"reason": "conflict", "replacement": "a_m"},
                "  Opcja --a to dawna nazwa opcji --a-m, a wartości obu są różne",
            ),
        ],
    )
    def test_polish_says_what_is_wrong_with_the_value(self, details, said):
        document = {
            "code": "validation_error",
            "title": "T",
            "message": "m",
            "details": {"option": "a", **details},
        }
        assert render_error(document, "pl", TOOL).splitlines()[1] == said

    def test_polish_explains_years_in_the_wrong_order(self):
        option = Option("years", "years", "Years.", "Lata.")
        with pytest.raises(InvalidParameterError) as caught:
            option.normalize("2020-1991")
        document = error_document(caught.value, tool="toy")
        shown = render_error(document, "pl", TOOL).splitlines()
        assert shown[1] == "  Opcja --years: 2020-1991 to nie jest poprawny okres"
        assert "wcześniejszego roku" in shown[2]

    @pytest.mark.parametrize("lang", ["pl", "en"])
    @pytest.mark.parametrize(
        "reason", ["output_exists", "duplicate_output_name", "output_in_store"]
    )
    def test_a_conflict_of_outputs_is_explained_in_the_language(self, lang, reason):
        document = {
            "code": "conflict",
            "title": "State conflict",
            "message": "The output file already exists: /a, /b",
            "hint": "An English hint.",
            "details": {"reason": reason, "paths": ["/a", "/b"]},
        }
        assert render_error(document, lang, TOOL).splitlines() == [
            f"{_label('error', lang)} (conflict): State conflict",
            "  " + _label(f"conflict_{reason}", lang),
            "    /a",
            "    /b",
            f"{_label('hint', lang)}: {_label(f'conflict_{reason}_hint', lang)}",
        ]

    def test_another_conflict_keeps_its_message_and_hint(self):
        document = {
            "code": "conflict",
            "title": "State conflict",
            "message": "Port 8070 of 127.0.0.1 is in use",
            "hint": "Choose another with --port.",
            "details": {"reason": "port_in_use", "host": "127.0.0.1", "port": 8070},
        }
        assert render_error(document, "en", TOOL).splitlines()[1:] == [
            "  Port 8070 of 127.0.0.1 is in use",
            f"{_label('hint', 'en')}: Choose another with --port.",
        ]


def _random_json(rng, depth=0):
    """A random JSON-native value, favouring the shapes that results have."""
    kinds = ["none", "bool", "int", "float", "text"]
    if depth < 4:
        kinds += ["numbers", "texts", "records", "mixed", "object"]
    kind = rng.choice(kinds)
    if kind == "none":
        return None
    if kind == "bool":
        return rng.random() < 0.5
    if kind == "int":
        return rng.randint(-(10**12), 10**12)
    if kind == "float":
        return rng.choice([0.0, -0.0, 1e-300, 1e300, 123456789.123, 2.5, -7.25e-9])
    if kind == "text":
        return rng.choice(
            ["", "a", "x" * 120, "one\ntwo", "Młynówka", "/p a/" + "y" * 90]
        )
    length = rng.choice([0, 1, 2, 7, 8, 9, 14, 15, 40, 230])
    if kind == "numbers":
        return [
            rng.choice([None, rng.random() * 10, rng.randint(0, 99)])
            for _ in range(length)
        ]
    if kind == "texts":
        return [rng.choice(["a", "bb" * 20, "c" * 70]) for _ in range(length)]
    if kind == "records":
        keys = ["a", "b", "c", "dd", "e"]
        return [
            {
                k: _random_json(rng, depth + 2)
                for k in rng.sample(keys, rng.randint(0, 4))
            }
            for _ in range(min(length, 30))
        ]
    if kind == "mixed":
        return [_random_json(rng, depth + 1) for _ in range(min(length, 8))]
    names = ["a", "b", "key_long_name", "schema", "t", "q"]
    obj = {
        rng.choice(names): _random_json(rng, depth + 1)
        for _ in range(rng.randint(0, 6))
    }
    if rng.random() < 0.2:  # a time axis and its values
        size = rng.choice([9, 15, 30])
        obj["t"] = [rng.random() for _ in range(size)]
        obj["q"] = [rng.random() for _ in range(size)]
    return obj


class TestNeverFails:
    """Whatever JSON a command returns, the summary is produced."""

    @pytest.mark.parametrize("width", [20, 80, 200])
    def test_random_results_render_to_text(self, width):
        rng = random.Random(width)
        for _ in range(200):
            data = {
                "inputs": {"v": _random_json(rng)},
                "result": _random_json(rng),
                "notices": [],
            }
            for lang in ("pl", "en"):
                assert isinstance(render_result(TOOL, data, COMMAND, lang, width), str)
