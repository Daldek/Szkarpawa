"""Group ``files`` of the toy tool: a command that writes a file and one that reads."""

from __future__ import annotations

from szkarpawa import Command, Option
from szkarpawa.catalog.options import CHECK, FORCE

COMMANDS: tuple[Command, ...] = (
    Command(
        name="files write",
        operation_id="toy_files_write",
        summary="Write a text to a file.",
        summary_pl="Zapisz tekst do pliku.",
        description=(
            "Writes `text`, and the providers' lines of `attribution`, to `output`; "
            "an existing file is replaced only with `force`."
        ),
        description_pl=(
            "Zapisuje `text` i wiersze dostawców z `attribution` do `output`; "
            "istniejący plik zastępuje tylko z `force`."
        ),
        function="tests.toy.operations.files_write",
        options=(
            Option("text", "string", "The text.", "Tekst.", required=True),
            Option(
                "output",
                "path",
                "The file to write.",
                "Plik do zapisania.",
                required=True,
                path_role="output",
            ),
            Option(
                "attribution",
                "string_list",
                "Attribution lines of the providers of the text.",
                "Wiersze przypisania dostawców tekstu.",
                split=False,
            ),
            FORCE,
            CHECK,
        ),
        examples=({"text": "hello", "output": "hello.txt", "check": True},),
        example_results=({"targets": [{"option": "output", "action": "write"}]},),
        result_schema="toy-files-write/1",
        errors=("validation_error", "conflict", "io_error", "forbidden"),
    ),
    Command(
        name="files read",
        operation_id="toy_files_read",
        summary="Read the keys of a JSON object of a file.",
        summary_pl="Odczytaj klucze obiektu JSON z pliku.",
        description=(
            "Reads the JSON object of `input_file` and lists its keys; its fields "
            "`attribution` and `terms_notice` are the providers' lines."
        ),
        description_pl=(
            "Czyta obiekt JSON z `input_file` i wylicza jego klucze; pola "
            "`attribution` i `terms_notice` to wiersze dostawców."
        ),
        function="tests.toy.operations.files_read",
        options=(
            Option(
                "input_file",
                "path",
                "A JSON object.",
                "Obiekt JSON.",
                required=True,
                path_role="input",
            ),
        ),
        examples=({"input_file": "tests/toy/data/record.json"},),
        example_results=({"keys": ["attribution", "label", "terms_notice", "value"]},),
        result_schema="toy-files-read/1",
        errors=("validation_error", "not_found", "data_error", "forbidden"),
        served=False,
    ),
)
