"""szkarpawa: the framework of the Nogat computation tools.

A computation tool (Hydrolog, Statystyk, Meteorolog, Oceanolog) declares its command
catalog and its operations once, in a :class:`Tool`; Szkarpawa turns that
declaration into every interface of the tool (Nogat AGI-1.1): the Python functions of
AGI-2.1 (:meth:`Tool.run_command` and the others), the command line
(:func:`szkarpawa.cli.main`), the MCP server (:mod:`szkarpawa.mcp`), the REST server
with ``nogat-server/1`` and ``nogat-job/1`` (:mod:`szkarpawa.server`) and the agent
guides (:mod:`szkarpawa.guide`). Every tool on it answers with one result envelope
(``<tool>-result/1``) carrying the command's ``computation_version`` (Nogat CMP-2.9)
beside the ``formula_versions`` of its formulas (CMP-2.8), one error registry (ERR),
one registry of notices, the formula specs of Nogat's computation standard
(:mod:`szkarpawa.nogat_formulas`) and the test helpers of a reference corpus
(:mod:`szkarpawa.testing.corpus`). The tool keeps its own prefix in every name it
publishes.

The public API is ``__all__`` and that of each module Szkarpawa names public
(:data:`szkarpawa.testing.interface.PUBLIC_MODULES`, Nogat AGI-7.1); every other module
is private and changes without notice. Importing the package loads nothing heavy
(AGI-7.3) and none of those modules: every name is imported when it is first used.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "0.9.0"

_EXPORTS: dict[str, tuple[str, str]] = {
    # the tool
    "CONFIG_GROUP": ("szkarpawa.tool", "CONFIG_GROUP"),
    "META_GROUP": ("szkarpawa.tool", "META_GROUP"),
    "Tool": ("szkarpawa.tool", "Tool"),
    "Rendered": ("szkarpawa.tool", "Rendered"),
    "Renderer": ("szkarpawa.tool", "Renderer"),
    "ResultView": ("szkarpawa.tool", "ResultView"),
    "Store": ("szkarpawa.tool", "Store"),
    "current_tool": ("szkarpawa.tool", "current_tool"),
    "load_tool": ("szkarpawa.tool", "load_tool"),
    # declarations
    "API_BASE": ("szkarpawa.catalog.spec", "API_BASE"),
    "CHECK": ("szkarpawa.catalog.options", "CHECK"),
    "FORCE": ("szkarpawa.catalog.options", "FORCE"),
    "Lang": ("szkarpawa.catalog.spec", "Lang"),
    "Command": ("szkarpawa.catalog.spec", "Command"),
    "Effects": ("szkarpawa.catalog.spec", "Effects"),
    "MergedOptions": ("szkarpawa.catalog.spec", "MergedOptions"),
    "Option": ("szkarpawa.catalog.spec", "Option"),
    "RangeCheck": ("szkarpawa.catalog.spec", "RangeCheck"),
    "RestRoute": ("szkarpawa.catalog.spec", "RestRoute"),
    "operation_id_of": ("szkarpawa.catalog.spec", "operation_id_of"),
    # envelope and documents
    "CommandResult": ("szkarpawa.catalog.envelope", "CommandResult"),
    "FileRecord": ("szkarpawa.catalog.envelope", "FileRecord"),
    "Item": ("szkarpawa.catalog.envelope", "Item"),
    "Notice": ("szkarpawa.catalog.envelope", "Notice"),
    "OperationOutput": ("szkarpawa.catalog.envelope", "OperationOutput"),
    "capture_warnings": ("szkarpawa.catalog.envelope", "capture_warnings"),
    "result_schema": ("szkarpawa.catalog.envelope", "result_schema"),
    "Document": ("szkarpawa.catalog.document", "Document"),
    "input_schema": ("szkarpawa.catalog.document", "input_schema"),
    "ParsedCommand": ("szkarpawa.catalog.lines", "ParsedCommand"),
    "call_allowed_dirs": ("szkarpawa.catalog.dispatch", "call_allowed_dirs"),
    # notices
    "FRAMEWORK_NOTICES": ("szkarpawa.catalog.notices", "FRAMEWORK_NOTICES"),
    "NoticeRegistry": ("szkarpawa.catalog.notices", "NoticeRegistry"),
    "NoticeSpec": ("szkarpawa.catalog.notices", "NoticeSpec"),
    "own_text_spec": ("szkarpawa.catalog.notices", "own_text_spec"),
    "warning_spec": ("szkarpawa.catalog.notices", "warning_spec"),
    # errors
    "ERROR_CODES": ("szkarpawa.exceptions", "ERROR_CODES"),
    "COMMAND_ERRORS": ("szkarpawa.exceptions", "COMMAND_ERRORS"),
    "ErrorCode": ("szkarpawa.exceptions", "ErrorCode"),
    "ErrorSpec": ("szkarpawa.exceptions", "ErrorSpec"),
    "SzkarpawaError": ("szkarpawa.exceptions", "SzkarpawaError"),
    "CalculationError": ("szkarpawa.exceptions", "CalculationError"),
    "ConflictError": ("szkarpawa.exceptions", "ConflictError"),
    "ForbiddenPathError": ("szkarpawa.exceptions", "ForbiddenPathError"),
    "InputDataError": ("szkarpawa.exceptions", "InputDataError"),
    "InvalidParameterError": ("szkarpawa.exceptions", "InvalidParameterError"),
    "MissingDependencyError": ("szkarpawa.exceptions", "MissingDependencyError"),
    "NotFoundError": ("szkarpawa.exceptions", "NotFoundError"),
    "OutputError": ("szkarpawa.exceptions", "OutputError"),
    "check_work": ("szkarpawa.exceptions", "check_work"),
    "error_document": ("szkarpawa.exceptions", "error_document"),
    "error_schema": ("szkarpawa.exceptions", "error_schema"),
    # warnings
    "AssumedUtc": ("szkarpawa._warnings", "AssumedUtc"),
    "Deprecated": ("szkarpawa._warnings", "Deprecated"),
    "SzkarpawaWarning": ("szkarpawa._warnings", "SzkarpawaWarning"),
    "OutsideApplicability": ("szkarpawa._warnings", "OutsideApplicability"),
    "OutsideUnverifiedRange": ("szkarpawa._warnings", "OutsideUnverifiedRange"),
    "UnknownField": ("szkarpawa._warnings", "UnknownField"),
    "UnreferencedFormula": ("szkarpawa._warnings", "UnreferencedFormula"),
    "notify": ("szkarpawa._warnings", "notify"),
    "render": ("szkarpawa._warnings", "render"),
    "typical_range_fields": ("szkarpawa._warnings", "typical_range_fields"),
    "warn_outside_applicability": (
        "szkarpawa._warnings",
        "warn_outside_applicability",
    ),
    "warning_code": ("szkarpawa._warnings", "warning_code"),
    # the names of the data
    "read_field": ("szkarpawa._data_model", "read_field"),
    "unknown_fields": ("szkarpawa._data_model", "unknown_fields"),
    "vertical_crs": ("szkarpawa._data_model", "vertical_crs"),
    # ranges and formulas
    "RangeTable": ("szkarpawa._ranges", "RangeTable"),
    "TypicalRange": ("szkarpawa._ranges", "TypicalRange"),
    "ConstraintRange": ("szkarpawa._formulas", "ConstraintRange"),
    "FORMULA_ERRORS": ("szkarpawa._formulas", "ERRORS"),
    "checked_inputs": ("szkarpawa._formulas", "checked_inputs"),
    "checked_outputs": ("szkarpawa._formulas", "checked_outputs"),
    "constraint_option": ("szkarpawa._formulas", "constraint_option"),
    "constraint_range": ("szkarpawa._formulas", "constraint_range"),
    "constraint_ranges": ("szkarpawa._formulas", "constraint_ranges"),
    "record_formula": ("szkarpawa._formula_versions", "record"),
    "recording_formulas": ("szkarpawa._formula_versions", "recording"),
    # attribution
    "Attribution": ("szkarpawa._attribution", "Attribution"),
    "AttributionLike": ("szkarpawa._attribution", "AttributionLike"),
    "cite": ("szkarpawa._attribution", "cite"),
    "current_attribution": ("szkarpawa._attribution", "current"),
    "describe_input": ("szkarpawa._provenance", "describe_input"),
    # years
    "YearRange": ("szkarpawa._years", "YearRange"),
    "parse_years": ("szkarpawa._years", "parse_years"),
    "year_bounds": ("szkarpawa._years", "year_bounds"),
    "year_range": ("szkarpawa._years", "year_range"),
    # results, files and progress
    "JsonResultMixin": ("szkarpawa._serialization", "JsonResultMixin"),
    "to_jsonable": ("szkarpawa._serialization", "to_jsonable"),
    "atomic_output": ("szkarpawa._atomic", "atomic_output"),
    "is_same_file": ("szkarpawa._atomic", "is_same_file"),
    "staging_directory": ("szkarpawa._atomic", "staging_directory"),
    "OutputPlan": ("szkarpawa._outputs", "OutputPlan"),
    "PlannedOutput": ("szkarpawa._outputs", "PlannedOutput"),
    "conflict_error": ("szkarpawa._outputs", "conflict_error"),
    "join_plans": ("szkarpawa._outputs", "join_plans"),
    "plan_directory": ("szkarpawa._outputs", "plan_directory"),
    "plan_json_schema": ("szkarpawa._outputs", "plan_json_schema"),
    "plan_output": ("szkarpawa._outputs", "plan_output"),
    "plan_outputs": ("szkarpawa._outputs", "plan_outputs"),
    "refuse_input_as_output": ("szkarpawa._outputs", "refuse_input_as_output"),
    "report_progress": ("szkarpawa._progress", "report"),
    "read_json": ("szkarpawa._inputs", "read_json"),
    "read_json_lines": ("szkarpawa._inputs", "read_json_lines"),
    # settings
    "Setting": ("szkarpawa._settings", "Setting"),
    "api_key": ("szkarpawa._settings", "api_key"),
    "config_path": ("szkarpawa._settings", "config_path"),
    "credential": ("szkarpawa._settings", "credential"),
    "gui_addresses": ("szkarpawa._settings", "gui_addresses"),
    "load_config": ("szkarpawa._settings", "load_file"),
    "operator_table": ("szkarpawa._settings", "operator_table"),
    "resolve_setting": ("szkarpawa._settings", "resolve_setting"),
    # guides
    "Flow": ("szkarpawa.guide", "Flow"),
    "Guide": ("szkarpawa.guide", "Guide"),
    "Step": ("szkarpawa.guide", "Step"),
}

__all__ = [
    "__version__",
    "API_BASE",
    "AssumedUtc",
    "Attribution",
    "AttributionLike",
    "CHECK",
    "COMMAND_ERRORS",
    "CONFIG_GROUP",
    "CalculationError",
    "Command",
    "CommandResult",
    "ConflictError",
    "ConstraintRange",
    "Deprecated",
    "Document",
    "ERROR_CODES",
    "Effects",
    "ErrorCode",
    "ErrorSpec",
    "FORCE",
    "FORMULA_ERRORS",
    "FRAMEWORK_NOTICES",
    "FileRecord",
    "Flow",
    "ForbiddenPathError",
    "Guide",
    "InputDataError",
    "InvalidParameterError",
    "Item",
    "JsonResultMixin",
    "Lang",
    "META_GROUP",
    "MergedOptions",
    "MissingDependencyError",
    "SzkarpawaError",
    "SzkarpawaWarning",
    "NotFoundError",
    "Notice",
    "NoticeRegistry",
    "NoticeSpec",
    "OperationOutput",
    "Option",
    "OutputError",
    "OutputPlan",
    "OutsideApplicability",
    "OutsideUnverifiedRange",
    "ParsedCommand",
    "PlannedOutput",
    "RangeCheck",
    "RangeTable",
    "Rendered",
    "Renderer",
    "RestRoute",
    "ResultView",
    "Setting",
    "Step",
    "Store",
    "Tool",
    "TypicalRange",
    "UnknownField",
    "UnreferencedFormula",
    "YearRange",
    "api_key",
    "atomic_output",
    "call_allowed_dirs",
    "capture_warnings",
    "checked_inputs",
    "checked_outputs",
    "cite",
    "config_path",
    "conflict_error",
    "constraint_option",
    "constraint_range",
    "constraint_ranges",
    "credential",
    "current_attribution",
    "current_tool",
    "describe_input",
    "check_work",
    "error_document",
    "error_schema",
    "gui_addresses",
    "input_schema",
    "is_same_file",
    "join_plans",
    "load_config",
    "load_tool",
    "notify",
    "operation_id_of",
    "operator_table",
    "own_text_spec",
    "parse_years",
    "plan_directory",
    "plan_json_schema",
    "plan_output",
    "plan_outputs",
    "read_field",
    "read_json",
    "read_json_lines",
    "record_formula",
    "recording_formulas",
    "refuse_input_as_output",
    "render",
    "report_progress",
    "resolve_setting",
    "result_schema",
    "staging_directory",
    "to_jsonable",
    "typical_range_fields",
    "unknown_fields",
    "vertical_crs",
    "warn_outside_applicability",
    "warning_code",
    "warning_spec",
    "year_bounds",
    "year_range",
]


def __getattr__(name: str) -> Any:
    """Import a public name when it is first used (AGI-7.3)."""
    try:
        module, attribute = _EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module 'szkarpawa' has no attribute {name!r}") from None
    value = getattr(importlib.import_module(module), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """List the public names with the module's own."""
    return sorted({*globals(), *_EXPORTS})


if TYPE_CHECKING:
    from szkarpawa._atomic import atomic_output, is_same_file, staging_directory
    from szkarpawa._attribution import Attribution, AttributionLike, cite
    from szkarpawa._attribution import current as current_attribution
    from szkarpawa._data_model import read_field, unknown_fields, vertical_crs
    from szkarpawa._formula_versions import record as record_formula
    from szkarpawa._formula_versions import recording as recording_formulas
    from szkarpawa._formulas import ERRORS as FORMULA_ERRORS
    from szkarpawa._formulas import (
        ConstraintRange,
        checked_inputs,
        checked_outputs,
        constraint_option,
        constraint_range,
        constraint_ranges,
    )
    from szkarpawa._inputs import read_json, read_json_lines
    from szkarpawa._outputs import (
        OutputPlan,
        PlannedOutput,
        conflict_error,
        join_plans,
        plan_directory,
        plan_json_schema,
        plan_output,
        plan_outputs,
        refuse_input_as_output,
    )
    from szkarpawa._progress import report as report_progress
    from szkarpawa._provenance import describe_input
    from szkarpawa._ranges import RangeTable, TypicalRange
    from szkarpawa._serialization import JsonResultMixin, to_jsonable
    from szkarpawa._settings import (
        Setting,
        api_key,
        config_path,
        credential,
        gui_addresses,
        operator_table,
        resolve_setting,
    )
    from szkarpawa._settings import load_file as load_config
    from szkarpawa._warnings import (
        AssumedUtc,
        Deprecated,
        OutsideApplicability,
        OutsideUnverifiedRange,
        SzkarpawaWarning,
        UnknownField,
        UnreferencedFormula,
        notify,
        render,
        typical_range_fields,
        warn_outside_applicability,
        warning_code,
    )
    from szkarpawa._years import YearRange, parse_years, year_bounds, year_range
    from szkarpawa.catalog.dispatch import call_allowed_dirs
    from szkarpawa.catalog.document import Document, input_schema
    from szkarpawa.catalog.envelope import (
        CommandResult,
        FileRecord,
        Item,
        Notice,
        OperationOutput,
        capture_warnings,
        result_schema,
    )
    from szkarpawa.catalog.lines import ParsedCommand
    from szkarpawa.catalog.notices import (
        FRAMEWORK_NOTICES,
        NoticeRegistry,
        NoticeSpec,
        own_text_spec,
        warning_spec,
    )
    from szkarpawa.catalog.options import CHECK, FORCE
    from szkarpawa.catalog.spec import (
        API_BASE,
        Command,
        Effects,
        Lang,
        MergedOptions,
        Option,
        RangeCheck,
        RestRoute,
        operation_id_of,
    )
    from szkarpawa.exceptions import (
        COMMAND_ERRORS,
        ERROR_CODES,
        CalculationError,
        ConflictError,
        ErrorCode,
        ErrorSpec,
        ForbiddenPathError,
        InputDataError,
        InvalidParameterError,
        MissingDependencyError,
        NotFoundError,
        OutputError,
        SzkarpawaError,
        check_work,
        error_document,
        error_schema,
    )
    from szkarpawa.guide import Flow, Guide, Step
    from szkarpawa.tool import (
        CONFIG_GROUP,
        META_GROUP,
        Rendered,
        Renderer,
        ResultView,
        Store,
        Tool,
        current_tool,
        load_tool,
    )
