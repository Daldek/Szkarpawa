"""The providers' lines of a product (Nogat DEV §20), as the framework carries them.

The framework knows no provider: :class:`Attribution` keeps the lines as an input
gives them, each once, and a tool that recognises its providers' lines declares its
own type (here :class:`Ordered`, which adds a provider's processed line and orders the
lines by its table, as DEV-20.4 asks). A run collects the lines that its readers cite
with the tool's type, block by block.
"""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Iterable

import pytest

from nogat_core._attribution import (
    Attribution,
    AttributionLike,
    cite,
    collecting,
    current,
    merge,
)
from tests.toy import TOOL

FIRST = ("Źródło danych: dostawca pierwszy", "Dane dostawcy pierwszego przetworzono")
SECOND = ("Źródło danych: dostawca drugi", "Dane dostawcy drugiego przetworzono")
TABLE = (*FIRST, *SECOND)
"""The provider lines of the tool of :class:`Ordered`, in its order."""
TERMS = "Regulamin danych: https://example.org/terms"


def _ordered(lines: Iterable[str]) -> tuple[str, ...]:
    """Return the lines once each: those of the table in its order, then the rest."""
    unique = dict.fromkeys(lines)
    return tuple(
        [line for line in TABLE if line in unique]
        + [line for line in unique if line not in TABLE]
    )


@dataclasses.dataclass(frozen=True)
class Ordered:
    """A tool's own lines: a source line brings its processed line, table order."""

    lines: tuple[str, ...] = ()
    terms_notice: tuple[str, ...] = ()

    @classmethod
    def from_lines(
        cls, lines: Iterable[object] = (), terms: Iterable[object] = ()
    ) -> Ordered:
        given = [line.strip() for line in lines if isinstance(line, str)]
        for source, processed in (FIRST, SECOND):
            if source in given:
                given.append(processed)
        texts = [term.strip() for term in terms if isinstance(term, str)]
        return cls(_ordered(line for line in given if line), _ordered(texts))

    def __or__(self, other: AttributionLike) -> Ordered:
        return Ordered(
            _ordered((*self.lines, *other.lines)),
            _ordered((*self.terms_notice, *other.terms_notice)),
        )

    def __bool__(self) -> bool:
        return bool(self.lines or self.terms_notice)


class TestAttribution:
    """Lines kept verbatim: each once, in the order first given."""

    def test_lines_are_kept_each_once_in_their_first_order(self):
        attribution = Attribution.from_lines(
            [SECOND[0], FIRST[0], SECOND[0]], [TERMS, TERMS]
        )

        assert attribution.lines == (SECOND[0], FIRST[0])
        assert attribution.terms_notice == (TERMS,)

    def test_a_string_may_hold_several_lines_and_blanks_are_dropped(self):
        """A cell of a table holds a line per row; other items are skipped."""
        attribution = Attribution.from_lines(
            [f"  {FIRST[0]} \n\n {SECOND[0]}  ", "", "   ", None, 7]
        )

        assert attribution.lines == (FIRST[0], SECOND[0])

    def test_a_merge_keeps_the_first_lines_first_and_each_once(self):
        first = Attribution.from_lines([FIRST[0], SECOND[0]], [TERMS])
        second = Attribution.from_lines([SECOND[0], "Inny dostawca"], ["T2", TERMS])

        merged = first | second

        assert merged == Attribution(
            lines=(FIRST[0], SECOND[0], "Inny dostawca"), terms_notice=(TERMS, "T2")
        )

    def test_no_line_is_no_attribution(self):
        attribution = Attribution.from_lines(["", "   ", None])

        assert not attribution
        assert attribution.to_dict() == {}

    def test_the_fields_of_a_document_are_given_only_when_not_empty(self):
        assert Attribution.from_lines([FIRST[0]], [TERMS]).to_dict() == {
            "attribution": [FIRST[0]],
            "terms_notice": [TERMS],
        }
        terms_only = Attribution.from_lines([], [TERMS])
        assert terms_only
        assert terms_only.to_dict() == {"terms_notice": [TERMS]}


class TestMerge:
    """``merge``: the lines of both, an empty or missing side left out."""

    @pytest.mark.parametrize(
        ("first", "second"),
        [
            (None, None),
            (Attribution(), None),
            (None, Attribution()),
            (Attribution(), Attribution()),
        ],
    )
    def test_without_lines_there_is_nothing(self, first, second):
        assert merge(first, second) is None

    def test_the_side_with_lines_is_kept_as_it_is(self):
        lines = Attribution.from_lines([FIRST[0]])

        for first, second in ((None, lines), (lines, None), (Attribution(), lines)):
            assert merge(first, second) is lines

    def test_a_tools_type_merged_with_an_empty_side_keeps_its_type(self):
        """The lines of two types merge only when both have some."""
        own = Ordered.from_lines([SECOND[0]])

        assert merge(own, Attribution()) is own
        assert merge(Attribution(), own) is own

    def test_both_sides_merge_by_the_first_ones_type(self):
        merged = merge(Ordered.from_lines([SECOND[0]]), Attribution.from_lines(FIRST))

        assert isinstance(merged, Ordered)
        assert merged.lines == TABLE


class TestCollecting:
    """``collecting``, ``cite`` and ``current``: the lines of a run."""

    def test_outside_every_block_nothing_is_collected(self):
        cite([FIRST[0]], [TERMS])

        assert current() == Attribution()

    def test_a_block_collects_the_lines_cited_inside_it(self):
        with collecting() as collected:
            cite([FIRST[0]], [TERMS])
            cite(Attribution.from_lines([SECOND[0]]))
            assert current().lines == (FIRST[0], SECOND[0])

        assert collected.value == Attribution(
            lines=(FIRST[0], SECOND[0]), terms_notice=(TERMS,)
        )
        assert current() == Attribution()

    def test_before_any_line_the_lines_are_an_empty_set_of_the_tools_type(self):
        with collecting(Ordered.from_lines) as collected:
            assert current() == Ordered()
            cite(None)
            cite([])

        assert collected.value is None

    def test_the_tools_type_reads_the_strings_cited(self):
        with collecting(Ordered.from_lines) as collected:
            cite(["Inny dostawca", SECOND[0]])
            cite([FIRST[0]])

        assert isinstance(collected.value, Ordered)
        assert collected.value.lines == (*TABLE, "Inny dostawca")

    def test_lines_of_the_tools_type_are_cited_as_they_are(self):
        """Not iterated as strings: the lines of a reader of the tool's own type."""
        with collecting(Ordered.from_lines) as collected:
            cite(Ordered.from_lines([SECOND[0]]), [TERMS])

        assert collected.value == Ordered(lines=SECOND, terms_notice=(TERMS,))

    def test_terms_lines_may_be_cited_alone(self):
        with collecting() as collected:
            cite(terms=[TERMS])

        assert collected.value == Attribution(terms_notice=(TERMS,))


class TestNesting:
    """Blocks nest; threads do not see each other's lines."""

    def test_an_inner_block_collects_for_itself_and_adds_to_the_outer_one(self):
        with collecting() as outer:
            cite([FIRST[0]])
            with collecting() as inner:
                cite([SECOND[0]])
                assert current().lines == (SECOND[0],)
            assert inner.value == Attribution(lines=(SECOND[0],))
            assert current().lines == (FIRST[0], SECOND[0])

        assert outer.value == Attribution(lines=(FIRST[0], SECOND[0]))

    def test_every_call_of_a_batch_has_its_own_lines_and_the_batch_all(self):
        calls: list[AttributionLike | None] = []
        with collecting(Ordered.from_lines) as batch:
            for lines in ([SECOND[0]], [], [FIRST[0]]):
                with collecting(Ordered.from_lines) as call:
                    cite(lines)
                calls.append(call.value)

        assert [None if value is None else value.lines for value in calls] == [
            SECOND,
            None,
            FIRST,
        ]
        assert batch.value == Ordered(lines=TABLE)

    def test_threads_do_not_see_each_others_lines(self):
        """The MCP server runs calls in worker threads of one process."""
        inside = threading.Barrier(2, timeout=30)
        seen: dict[str, tuple[str, ...]] = {}
        errors: list[BaseException] = []

        def run(line: str) -> None:
            try:
                with collecting() as collected:
                    cite([line])
                    inside.wait()
                    seen[line] = current().lines
                assert collected.value is not None
                seen[f"{line} after"] = collected.value.lines
            except BaseException as exc:  # reported by the assertion
                errors.append(exc)

        threads = [threading.Thread(target=run, args=(line,)) for line in FIRST]
        with collecting() as outer:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        assert errors == []
        assert seen == {
            FIRST[0]: (FIRST[0],),
            f"{FIRST[0]} after": (FIRST[0],),
            FIRST[1]: (FIRST[1],),
            f"{FIRST[1]} after": (FIRST[1],),
        }
        assert outer.value is None


class TestRun:
    """A run collects with the type that the tool declares (``Tool.attribution``)."""

    def test_an_operation_cites_and_writes_the_lines_of_the_tools_type(self, tmp_path):
        tool = dataclasses.replace(TOOL, attribution=Ordered.from_lines)
        target = tmp_path / "text.txt"

        envelope = tool.run_command(
            "files write",
            {"text": "x", "output": str(target), "attribution": [SECOND[0], FIRST[0]]},
        ).to_dict()

        assert envelope["attribution"] == list(TABLE)
        assert target.read_text(encoding="utf-8") == "\n".join(["x", *TABLE])
