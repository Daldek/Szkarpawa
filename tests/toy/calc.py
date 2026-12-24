"""Group ``calc`` of the toy tool: arithmetic with every kind of option."""

from __future__ import annotations

from szkarpawa import Command, MergedOptions, Option, RangeCheck, year_range

FIRST_YEAR = Option(
    "first_year", "integer", "The first year.", "Pierwszy rok.", minimum=1
)
LAST_YEAR = Option("last_year", "integer", "The last year.", "Ostatni rok.", minimum=1)

COMMANDS: tuple[Command, ...] = (
    Command(
        name="calc add",
        operation_id="toy_calc_add",
        summary="Add two numbers.",
        summary_pl="Dodaj dwie liczby.",
        description="Adds `a` and `b`. Use it for a sum; not for a mean: `calc mean`.",
        description_pl="Dodaje `a` i `b`. Do sumy; do średniej służy `calc mean`.",
        function="tests.toy.operations.calc_add",
        options=(
            Option(
                "a", "number", "The first number.", "Pierwsza liczba.", required=True
            ),
            Option(
                "b",
                "number",
                "The second number.",
                "Druga liczba.",
                required=True,
                deprecated_names=("addend",),
            ),
        ),
        examples=({"a": 1.5, "b": 2},),
        example_results=({"sum": 3.5},),
        result_schema="toy-calc-add/1",
        rules=("Give both numbers.",),
        rules_pl=("Podaj obie liczby.",),
        errors=("validation_error",),
        core=True,
        deprecated_names=("calc plus",),
        deprecated_result_fields=(("total", "sum"),),
    ),
    Command(
        name="calc divide",
        operation_id="toy_calc_divide",
        summary="Divide two numbers with the toy formula toy_ratio.",
        summary_pl="Podziel dwie liczby wzorem toy_ratio.",
        description=(
            "Divides `numerator` by `denominator` with the formula `toy_ratio`; a "
            "denominator outside 0.5 to 100 gives a notice, a zero one an error."
        ),
        description_pl=(
            "Dzieli `numerator` przez `denominator` wzorem `toy_ratio`; mianownik "
            "spoza 0,5–100 daje uwagę, zerowy błąd."
        ),
        function="tests.toy.operations.calc_divide",
        options=(
            Option(
                "numerator",
                "number",
                "The numerator.",
                "Licznik.",
                required=True,
                minimum=0,
            ),
            Option(
                "denominator",
                "number",
                "The denominator.",
                "Mianownik.",
                required=True,
                minimum=0,
            ),
        ),
        examples=({"numerator": 3, "denominator": 1.5},),
        example_results=({"ratio": 2.0},),
        result_schema="toy-calc-divide/1",
        errors=("validation_error", "calculation_error"),
        typical_ranges=(
            RangeCheck("toy_ratio", "denominator", inputs=("denominator",)),
        ),
        computation_version=2,
    ),
    Command(
        name="calc mean",
        operation_id="toy_calc_mean",
        summary="Average the non-negative values of a list.",
        summary_pl="Uśrednij nieujemne wartości listy.",
        description=(
            "Averages `values` after removing the negative ones (a notice), "
            "arithmetically or geometrically; fewer than 3 values give a notice."
        ),
        description_pl=(
            "Uśrednia `values` po usunięciu ujemnych (uwaga), arytmetycznie albo "
            "geometrycznie; mniej niż 3 wartości dają uwagę."
        ),
        function="tests.toy.operations.calc_mean",
        options=(
            Option(
                "values",
                "number_list",
                "The values.",
                "Wartości.",
                required=True,
            ),
            Option(
                "mode",
                "choice",
                "The mean.",
                "Rodzaj średniej.",
                default="arithmetic",
                choices=("arithmetic", "geometric"),
                meanings={
                    "arithmetic": "The sum divided by the count.",
                    "geometric": "The count-th root of the product.",
                },
                meanings_pl={
                    "arithmetic": "Suma podzielona przez liczbę wartości.",
                    "geometric": "Pierwiastek z iloczynu.",
                },
            ),
        ),
        examples=({"values": [1, 2, 3, 6]}, {"values": [4, -1], "mode": "geometric"}),
        example_results=({"mean": 3.0, "count": 4}, {"mean": 4.0, "count": 1}),
        result_schema="toy-calc-mean/1",
        cardinality="single",
        errors=("validation_error", "calculation_error"),
    ),
    Command(
        name="calc scale",
        operation_id="toy_calc_scale",
        summary="Scale a number or a list by a factor or a percentage.",
        summary_pl="Przeskaluj liczbę albo listę mnożnikiem albo procentem.",
        description=(
            "Multiplies `value` by `factor`, or by `percent` / 100; one of the two "
            "is given. A factor above 10 gives a notice."
        ),
        description_pl=(
            "Mnoży `value` przez `factor` albo przez `percent` / 100; podaje się "
            "jedno z nich. Mnożnik ponad 10 daje uwagę."
        ),
        function="tests.toy.operations.calc_scale",
        options=(
            Option(
                "value",
                "number_or_list",
                "What to scale.",
                "Co przeskalować.",
                required=True,
            ),
            Option(
                "factor",
                "number",
                "The factor.",
                "Mnożnik.",
                minimum=0,
                unit="-",
            ),
            Option(
                "percent",
                "number",
                "The percentage.",
                "Procent.",
                minimum=0,
                unit="%",
            ),
            Option(
                "record",
                "object",
                "A record whose `label` the result carries.",
                "Rekord, którego `label` niesie wynik.",
            ),
        ),
        one_of=(("factor",), ("percent",)),
        examples=({"value": 2, "factor": 3}, {"value": [1, 2], "percent": 50}),
        example_results=({"scaled": 6.0}, {"scaled": [0.5, 1.0]}),
        result_schema="toy-calc-scale/1",
        errors=("validation_error",),
        typical_ranges=(RangeCheck("scale", "factor", inputs=("factor", "limit")),),
    ),
    Command(
        name="calc sum",
        operation_id="toy_calc_sum",
        summary="Add two numbers; the program abacus took it over.",
        summary_pl="Dodaj dwie liczby; przejął to program abacus.",
        description=(
            "Adds `a` and `b` as `calc add` does. Replaced by `abacus calc add`: it "
            "runs with the notice deprecated and no listing names it."
        ),
        description_pl=(
            "Dodaje `a` i `b` jak `calc add`. Zastąpione przez `abacus calc add`: "
            "działa z uwagą deprecated i żadna lista go nie wymienia."
        ),
        function="tests.toy.operations.calc_add",
        options=(
            Option(
                "a", "number", "The first number.", "Pierwsza liczba.", required=True
            ),
            Option("b", "number", "The second number.", "Druga liczba.", required=True),
        ),
        examples=({"a": 1, "b": 2},),
        example_results=({"sum": 3.0},),
        result_schema="toy-calc-sum/1",
        errors=("validation_error",),
        replaced_by="abacus calc add",
    ),
    Command(
        name="calc period",
        operation_id="toy_calc_period",
        summary="Return the bounds of a period of years.",
        summary_pl="Podaj granice okresu lat.",
        description="Returns the first and the last year of `years`, one period.",
        description_pl="Podaje pierwszy i ostatni rok z `years`, jednego okresu.",
        function="tests.toy.operations.calc_period",
        options=(
            Option(
                "years",
                "years",
                "The years; without it every year.",
                "Lata; bez nich każdy rok.",
                merges=MergedOptions((FIRST_YEAR, LAST_YEAR), year_range),
            ),
        ),
        examples=({"years": "1991-2020"},),
        example_results=({"first_year": 1991, "last_year": 2020},),
        result_schema="toy-calc-period/1",
        errors=("validation_error",),
    ),
)
