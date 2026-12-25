"""Tests of the years of an option (``szkarpawa._years``, Nogat AGI-3.13)."""

import pytest

from szkarpawa import InvalidParameterError, parse_years, year_bounds, year_range
from szkarpawa._years import YearsError, format_years
from tests.toy import TOOL


@pytest.mark.parametrize(
    ("text", "form"),
    [
        ("2024", "2024"),
        ("1991-2020", "1991-2020"),
        ("1991-", "1991-"),
        ("-1990", "-1990"),
        ("2001, 2010-2012", "2001,2010-2012"),
        ("2010-2012,2001", "2001,2010-2012"),
        ("2001,2002,2003-2005", "2001-2005"),
        ("1991-2020,2000-2005", "1991-2020"),
        ("1991-,2000-2005", "1991-"),
        ("2000-,-1990", "-1990,2000-"),
    ],
)
def test_a_text_has_one_form(text, form):
    assert format_years(parse_years(text)) == form
    assert format_years(parse_years(form)) == form


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("", "wrong_type"),
        ("-", "wrong_type"),
        ("1991-2020-2021", "wrong_type"),
        ("1991,", "wrong_type"),
        ("nineties", "wrong_type"),
        ("2020-1991", "out_of_range"),
        ("0-10", "out_of_range"),
        ("91-", "out_of_range"),
        ("91-2020", "out_of_range"),
        ("-2000,1990-", "out_of_range"),
    ],
)
def test_a_text_that_is_no_years_is_refused(text, reason):
    with pytest.raises(YearsError) as caught:
        parse_years(text)
    assert caught.value.reason == reason


def test_a_range_holds_its_ends():
    (before, after) = parse_years("-1990,2000-2002")
    assert 1990 in before and 1 in before and 1991 not in before
    assert 2000 in after and 2002 in after and 2003 not in after


def test_one_period_has_no_gap():
    assert year_bounds("2001,2002-2005") == (2001, 2005)
    with pytest.raises(InvalidParameterError) as caught:
        year_bounds("2001,2010", option="reference_years")
    assert caught.value.details["option"] == "reference_years"
    assert caught.value.details["reason"] == "not_allowed"


def test_the_bounds_of_two_options_come_back():
    for bounds in ((1991, 2020), (1991, None), (None, 2020), (2024, 2024)):
        assert year_bounds(year_range(*bounds)) == bounds


@pytest.mark.parametrize(
    ("former", "bounds"),
    [
        ({"first_year": 1991, "last_year": 2020}, (1991, 2020)),
        ({"first_year": 1991}, (1991, None)),
        ({"last_year": 2020}, (None, 2020)),
        ({"first_year": 1991, "last_year": None}, (1991, None)),
    ],
)
def test_former_options_make_the_one_that_replaces_them(former, bounds):
    envelope = TOOL.run_command("calc period", former).to_dict()
    result = envelope["result"]
    assert (result["first_year"], result["last_year"]) == bounds
    assert [(n["code"], n["details"]["name"]) for n in envelope["notices"]] == [
        ("deprecated", name) for name, value in former.items() if value is not None
    ]
    assert set(envelope["inputs"]) == {"years"}


def test_former_options_are_checked_as_they_were():
    for former, option, reason in (
        ({"first_year": "1991"}, "first_year", "wrong_type"),
        ({"first_year": 0}, "first_year", "out_of_range"),
        ({"first_year": 2020, "last_year": 1991}, "years", "out_of_range"),
        ({"years": "1991-", "first_year": 1990}, "first_year", "conflict"),
    ):
        with pytest.raises(InvalidParameterError) as caught:
            TOOL.run_command("calc period", former)
        assert caught.value.details["option"] == option
        assert caught.value.details["reason"] == reason


def test_the_catalog_publishes_the_pattern():
    (command,) = TOOL.command_schema("calc period").to_dict()["commands"]
    (years,) = command["options"]
    assert (years["name"], years["type"]) == ("years", "string")
    assert years["pattern"].startswith("^")
