"""A reader knows a field by its present and its old names (Nogat DAT-1.1, DAT-10.1)."""

from __future__ import annotations

import warnings

import pytest
from jsonschema import Draft202012Validator

from szkarpawa import (
    AssumedUtc,
    Command,
    InputDataError,
    UnknownField,
    notify,
    read_field,
    unknown_fields,
    vertical_crs,
)
from szkarpawa.schemas import validator
from szkarpawa.testing.schemas import with_both_names
from tests.toy import TOOL


class TestReadField:
    @pytest.mark.parametrize(
        ("document", "name", "value"),
        [
            ({"station_code": "0201"}, "station_code", "0201"),
            ({"station": "0201"}, "station_code", "0201"),
            ({"latitude_deg": 54.5}, "latitude", 54.5),
            ({"lat": 54.5}, "latitude", 54.5),
            ({"datum": "KRON86"}, "vertical_crs", "KRON86"),
        ],
    )
    def test_the_present_and_every_old_name_are_read(self, document, name, value):
        assert read_field(document, name) == value

    @pytest.mark.parametrize(
        ("document", "name", "value"),
        [
            ({"station": "a", "station_code": "a"}, "station_code", "a"),
            ({"station": "a", "station_code": None}, "station_code", "a"),
            ({"station": None, "station_code": None}, "station_code", None),
            (
                {"datum": "Kronsztad86", "vertical_crs": "EPSG:9650"},
                "vertical_crs",
                "EPSG:9650",
            ),
            (
                {"vertical_epoch": 2000.0, "datum_epoch": "2000.0"},
                "vertical_epoch",
                2000.0,
            ),
            (
                {"computed_with": {"tool": "x"}, "hydrolog_version": "0.22.0"},
                "computed_with",
                {"tool": "x"},
            ),
        ],
    )
    def test_the_present_name_counts_and_a_null_hides_nothing(
        self, document, name, value
    ):
        assert read_field(document, name, "absent") == value

    @pytest.mark.parametrize(
        ("document", "name", "former"),
        [
            ({"station": "0201", "station_code": "201"}, "station_code", "station"),
            (
                {"datum": "PL-KRON86-NH", "vertical_crs": "EPSG:9651"},
                "vertical_crs",
                "datum",
            ),
        ],
    )
    def test_two_names_with_different_values_are_refused(self, document, name, former):
        with pytest.raises(InputDataError) as caught:
            read_field(document, name)

        assert caught.value.details == {
            "reason": "names_disagree",
            "field": name,
            "former": former,
        }

    def test_an_absent_field_gives_the_default(self):
        assert read_field({}, "station_code") is None
        assert read_field({"values": []}, "unit", "") == ""

    def test_a_renamed_unit_is_read_for_the_project_that_wrote_it(self):
        document = {"peak_discharge_m3s": 57.9}
        name = "peak_discharge_m3_per_s"

        assert read_field(document, name, project="Hydrolog") == 57.9
        assert read_field(document, name) is None


def test_an_old_name_of_a_known_field_is_not_unknown():
    document = {"schema": "x/1", "station": "a", "perido": 1, "values": []}

    unknown = unknown_fields(document, ("schema", "station_code", "values"))

    assert unknown == ["perido"]


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("EPSG:9651", "EPSG:9651"),
        ("PL-EVRF2007-NH", "EPSG:9651"),
        ("EVRF2007", "EPSG:9651"),
        ("PL-KRON86-NH", "EPSG:9650"),
        ("BSCD2000(PL-EVRF2007-NH)", "BSCD2000"),
        ("a local zero", "a local zero"),
    ],
)
def test_a_system_of_heights_is_known_by_its_key_and_its_old_names(name, key):
    assert vertical_crs(name) == key


def _reading_operation() -> dict[str, object]:
    """An operation whose reader notes two things, one of them twice."""
    for _ in range(2):
        notify(UnknownField(fields=["perido"]))
    notify(AssumedUtc(column="time", count=3))
    return {"schema": "toy-read/1", "values": 0}


class TestNotify:
    def test_a_reader_puts_its_notice_into_the_result_of_the_run(self):
        command = Command(
            name="calc read",
            operation_id="toy_calc_read",
            summary="Read.",
            summary_pl="Czytaj.",
            description="Read.",
            description_pl="Czytaj.",
            options=(),
            function=f"{__name__}._reading_operation",
            result_schema="toy-read/1",
            examples=({},),
            example_results=({},),
        )

        envelope = TOOL.run_command(command).to_dict()

        validator("result-1").validate(envelope)
        assert [(n["code"], n["details"]) for n in envelope["notices"]] == [
            ("unknown_field", {"fields": ["perido"]}),
            ("assumed_utc", {"column": "time", "count": 3}),
        ]

    def test_outside_a_run_it_is_a_python_warning(self):
        with pytest.warns(UnknownField, match="perido"):
            notify(UnknownField(fields=["perido"]))

    def test_a_run_leaves_nothing_for_the_next_one(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert TOOL.run_command("calc add", {"a": 1, "b": 2}).notices == ()


class TestWithBothNames:
    SCHEMA = {
        "type": "object",
        "required": ["schema", "exceedance_percents"],
        "properties": {
            "schema": {"const": "statystyk-series-duration-curve/1"},
            "exceedance_percents": {"type": "array"},
        },
    }

    @pytest.mark.parametrize(
        ("fields", "valid"),
        [
            ({"exceedance_percents": [1.0]}, True),
            ({"exceedances_percent": [1.0]}, True),
            ({"exceedance_percents": [1.0], "exceedances_percent": [1.0]}, True),
            ({}, False),
            ({"exceedances_percent": "1"}, False),
        ],
    )
    def test_a_document_has_one_of_the_names(self, fields, valid):
        schema = with_both_names(self.SCHEMA, "Statystyk")
        Draft202012Validator.check_schema(schema)
        document = {"schema": "statystyk-series-duration-curve/1", **fields}

        assert Draft202012Validator(schema).is_valid(document) is valid

    def test_the_old_name_is_marked_and_the_schema_given_is_left(self):
        before = repr(self.SCHEMA)

        properties = with_both_names(self.SCHEMA, "Statystyk")["properties"]

        assert properties["exceedance_percents"]["deprecated"] is True
        assert "deprecated" not in properties["exceedances_percent"]
        assert repr(self.SCHEMA) == before

    def test_a_schema_without_an_old_name_stays_as_it_is(self):
        schema = {"required": ["values"], "properties": {"values": {"type": "array"}}}

        assert with_both_names(schema, "Statystyk") == schema
