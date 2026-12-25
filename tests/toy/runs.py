"""Groups ``slow``, ``net`` and ``view`` of the toy tool, one module each."""

from __future__ import annotations

from szkarpawa import Command, Option

SLOW: tuple[Command, ...] = (
    Command(
        name="slow count",
        operation_id="toy_slow_count",
        summary="Count to a number, pausing at each step.",
        summary_pl="Policz do liczby, z przerwą w każdym kroku.",
        description=(
            "Counts to `steps`, pausing `delay_s` at each and reporting its progress; "
            "a long command that the server also runs as a job."
        ),
        description_pl=(
            "Liczy do `steps`, z przerwą `delay_s` w każdym kroku, podając postęp; "
            "długie polecenie, które serwer uruchamia też jako zadanie."
        ),
        function="tests.toy.operations.slow_count",
        options=(
            Option(
                "steps",
                "integer",
                "How far to count.",
                "Do ilu liczyć.",
                default=3,
                minimum=1,
                maximum=1000,
            ),
            Option(
                "delay_s",
                "number",
                "The pause of each step [s].",
                "Przerwa w każdym kroku [s].",
                default=0.0,
                minimum=0,
                maximum=5,
                unit="s",
            ),
        ),
        examples=({"steps": 2},),
        example_results=({"counted": 2},),
        result_schema="toy-slow-count/1",
        errors=("validation_error",),
        long=True,
    ),
)

NET: tuple[Command, ...] = (
    Command(
        name="net fetch",
        operation_id="toy_net_fetch",
        summary="Fetch a value of the toy provider.",
        summary_pl="Pobierz wartość od dostawcy zabawki.",
        description=(
            "Fetches the value of `key` from the toy provider, whose lines the "
            "result carries; the only command that goes online."
        ),
        description_pl=(
            "Pobiera wartość `key` od dostawcy zabawki, którego wiersze niesie "
            "wynik; jedyne polecenie korzystające z sieci."
        ),
        function="tests.toy.operations.net_fetch",
        options=(
            Option("key", "string", "What to fetch.", "Co pobrać.", required=True),
        ),
        examples=({"key": "abc"},),
        example_results=({"value": 3},),
        result_schema="toy-net-fetch/1",
        errors=("validation_error", "source_unavailable"),
        network=True,
    ),
)

VIEW: tuple[Command, ...] = (
    Command(
        name="view serve",
        operation_id="toy_view_serve",
        summary="Say where a viewer of the toy would serve.",
        summary_pl="Powiedz, gdzie podgląd zabawki byłby serwowany.",
        description=(
            "Returns the address a viewer would serve on; a command a person starts, "
            "not a tool for agents, and not served by the REST server."
        ),
        description_pl=(
            "Zwraca adres, pod którym działałby podgląd; polecenie, które uruchamia "
            "człowiek, nie narzędzie dla agentów, i którego serwer REST nie udostępnia."
        ),
        function="tests.toy.operations.view_serve",
        options=(
            Option(
                "port",
                "integer",
                "The port.",
                "Port.",
                default=8000,
                minimum=1,
                maximum=65535,
            ),
        ),
        examples=({},),
        example_results=({"url": "http://127.0.0.1:8000/"},),
        result_schema="toy-view-serve/1",
        errors=("validation_error",),
        agent_tool=False,
        served=False,
    ),
)
