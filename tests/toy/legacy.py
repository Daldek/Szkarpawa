"""Group ``legacy`` of the toy tool: a group whose every command another program took.

Its one command runs by its name, its MCP tool and its route, with the notice
``deprecated``, while no listing names the command or the group (Nogat ECO-108).
"""

from __future__ import annotations

from szkarpawa import Command, Option

COMMANDS: tuple[Command, ...] = (
    Command(
        name="legacy mean",
        operation_id="toy_legacy_mean",
        summary="Average a list; the program abacus took it over.",
        summary_pl="Uśrednij listę; przejął to program abacus.",
        description=(
            "Averages `values` as `calc mean` does. Replaced by `abacus series mean`: "
            "it runs with the notice deprecated and no listing names it."
        ),
        description_pl=(
            "Uśrednia `values` jak `calc mean`. Zastąpione przez `abacus series "
            "mean`: działa z uwagą deprecated i żadna lista go nie wymienia."
        ),
        function="tests.toy.operations.calc_mean",
        options=(
            Option("values", "number_list", "The values.", "Wartości.", required=True),
        ),
        examples=({"values": [1, 2, 3, 6]},),
        example_results=({"mean": 3.0, "count": 4},),
        result_schema="toy-legacy-mean/1",
        errors=("validation_error", "calculation_error"),
        replaced_by="abacus series mean",
    ),
)
