"""The labels of a tool's options in its catalog (Nogat AGI-2.3)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from szkarpawa import Tool
from tests.toy import TOOL


def labelled(**labels: tuple[str, str]) -> Tool:
    return replace(TOOL, option_labels=labels)


def label_of(tool: Tool, command: str, option: str) -> tuple[str | None, str | None]:
    (entry,) = tool.command_schema(command).to_dict()["commands"]
    found = next(item for item in entry["options"] if item["name"] == option)
    return found.get("label"), found["i18n"]["pl"].get("label")


def test_an_option_has_the_label_of_its_name_in_both_languages():
    tool = labelled(a=("First number", "Pierwsza liczba"))

    assert label_of(tool, "calc add", "a") == ("First number", "Pierwsza liczba")
    assert label_of(tool, "calc add", "b") == (None, None)


def test_the_label_for_a_command_goes_before_that_of_the_name():
    tool = labelled(
        **{"a": ("Number", "Liczba"), "calc add a": ("Addend", "Składnik")},
    )

    assert label_of(tool, "calc add", "a") == ("Addend", "Składnik")


def test_the_options_of_the_framework_are_labelled():
    unlabelled = [
        (command.name, option.name)
        for command in TOOL.commands()
        if command.name.startswith("commands ")
        for option in command.options
        if None in label_of(TOOL, command.name, option.name)
    ]

    assert unlabelled == []


def test_the_framework_keeps_its_label_of_an_option_that_means_another_thing_there():
    tool = labelled(input_file=("Series", "Szereg"))

    assert label_of(tool, "commands batch", "input_file")[1] == "Plik z wywołaniami"


@pytest.mark.parametrize("label", [("Only English",), ("English", ""), ("", "Polski")])
def test_a_label_is_two_texts(label):
    with pytest.raises(ValueError, match="two texts"):
        labelled(a=label)


def test_a_label_of_no_option_of_the_catalog_is_refused():
    with pytest.raises(ValueError, match="calc add c"):
        labelled(**{"calc add c": ("Third", "Trzecia")}).commands()
