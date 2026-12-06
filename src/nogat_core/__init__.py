"""nogat-core: the framework of the Nogat computation tools.

A computation tool (Hydrolog, Statystyk, Meteorolog, Oceanolog) declares its command
catalog and its operations once, in a :class:`Tool`; nogat-core turns that
declaration into every interface of the tool (Nogat AGI-1.1): the Python functions of
AGI-2.1 (:meth:`Tool.run_command` and the others), the command line
(:func:`nogat_core.cli.main`), the MCP server (:mod:`nogat_core.mcp`), the REST server
with ``nogat-server/1`` and ``nogat-job/1`` (:mod:`nogat_core.server`) and the agent
guides (:mod:`nogat_core.guide`). Every tool on it answers with one result envelope
(``<tool>-result/1``) carrying the command's ``computation_version`` (Nogat CMP-2.9)
beside the ``formula_versions`` of its formulas (CMP-2.8), one error registry (ERR),
one registry of notices, the formula specs of Nogat's computation standard
(:mod:`nogat_core.nogat_formulas`) and the test helpers of a reference corpus
(:mod:`nogat_core.testing.corpus`). The tool keeps its own prefix in every name it
publishes.

The public API is ``__all__``. Importing the package loads nothing heavy (AGI-7.3):
every name is imported when it is first used.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "0.1.0.dev0"

_EXPORTS: dict[str, tuple[str, str]] = {
    # the tool
    "Tool": ("nogat_core.tool", "Tool"),
    "Renderer": ("nogat_core.tool", "Renderer"),
    "current_tool": ("nogat_core.tool", "current_tool"),
    "load_tool": ("nogat_core.tool", "load_tool"),
    # declarations
    "API_BASE": ("nogat_core.catalog.spec", "API_BASE"),
    "Command": ("nogat_core.catalog.spec", "Command"),
    "Effects": ("nogat_core.catalog.spec", "Effects"),
    "Option": ("nogat_core.catalog.spec", "Option"),
    "RangeCheck": ("nogat_core.catalog.spec", "RangeCheck"),
    "RestRoute": ("nogat_core.catalog.spec", "RestRoute"),
    "operation_id_of": ("nogat_core.catalog.spec", "operation_id_of"),
    # envelope and documents
    "CommandResult": ("nogat_core.catalog.envelope", "CommandResult"),
    "FileRecord": ("nogat_core.catalog.envelope", "FileRecord"),
    "Item": ("nogat_core.catalog.envelope", "Item"),
    "Notice": ("nogat_core.catalog.envelope", "Notice"),
    "OperationOutput": ("nogat_core.catalog.envelope", "OperationOutput"),
    "capture_warnings": ("nogat_core.catalog.envelope", "capture_warnings"),
    "result_schema": ("nogat_core.catalog.envelope", "result_schema"),
    "Document": ("nogat_core.catalog.document", "Document"),
    "input_schema": ("nogat_core.catalog.document", "input_schema"),
    "ParsedCommand": ("nogat_core.catalog.lines", "ParsedCommand"),
    "call_allowed_dirs": ("nogat_core.catalog.dispatch", "call_allowed_dirs"),
    # notices
    "FRAMEWORK_NOTICES": ("nogat_core.catalog.notices", "FRAMEWORK_NOTICES"),
    "NoticeRegistry": ("nogat_core.catalog.notices", "NoticeRegistry"),
    "NoticeSpec": ("nogat_core.catalog.notices", "NoticeSpec"),
    "own_text_spec": ("nogat_core.catalog.notices", "own_text_spec"),
    "warning_spec": ("nogat_core.catalog.notices", "warning_spec"),
    # errors
    "ERROR_CODES": ("nogat_core.exceptions", "ERROR_CODES"),
    "COMMAND_ERRORS": ("nogat_core.exceptions", "COMMAND_ERRORS"),
    "ErrorSpec": ("nogat_core.exceptions", "ErrorSpec"),
    "NogatCoreError": ("nogat_core.exceptions", "NogatCoreError"),
    "CalculationError": ("nogat_core.exceptions", "CalculationError"),
    "ConflictError": ("nogat_core.exceptions", "ConflictError"),
    "ForbiddenPathError": ("nogat_core.exceptions", "ForbiddenPathError"),
    "InputDataError": ("nogat_core.exceptions", "InputDataError"),
    "InvalidParameterError": ("nogat_core.exceptions", "InvalidParameterError"),
    "MissingDependencyError": ("nogat_core.exceptions", "MissingDependencyError"),
    "NotFoundError": ("nogat_core.exceptions", "NotFoundError"),
    "OutputError": ("nogat_core.exceptions", "OutputError"),
    "error_document": ("nogat_core.exceptions", "error_document"),
    "error_schema": ("nogat_core.exceptions", "error_schema"),
    # warnings
    "Deprecated": ("nogat_core._warnings", "Deprecated"),
    "NogatCoreWarning": ("nogat_core._warnings", "NogatCoreWarning"),
    "OutsideApplicability": ("nogat_core._warnings", "OutsideApplicability"),
    "OutsideUnverifiedRange": ("nogat_core._warnings", "OutsideUnverifiedRange"),
    "UnreferencedFormula": ("nogat_core._warnings", "UnreferencedFormula"),
    "render": ("nogat_core._warnings", "render"),
    "typical_range_fields": ("nogat_core._warnings", "typical_range_fields"),
    "warn_outside_applicability": (
        "nogat_core._warnings",
        "warn_outside_applicability",
    ),
    "warning_code": ("nogat_core._warnings", "warning_code"),
    # ranges and formulas
    "RangeTable": ("nogat_core._ranges", "RangeTable"),
    "TypicalRange": ("nogat_core._ranges", "TypicalRange"),
    "ConstraintRange": ("nogat_core._formulas", "ConstraintRange"),
    "checked_inputs": ("nogat_core._formulas", "checked_inputs"),
    "checked_outputs": ("nogat_core._formulas", "checked_outputs"),
    "constraint_option": ("nogat_core._formulas", "constraint_option"),
    "constraint_range": ("nogat_core._formulas", "constraint_range"),
    "record_formula": ("nogat_core._formula_versions", "record"),
    "recording_formulas": ("nogat_core._formula_versions", "recording"),
    # attribution
    "Attribution": ("nogat_core._attribution", "Attribution"),
    "AttributionLike": ("nogat_core._attribution", "AttributionLike"),
    "cite": ("nogat_core._attribution", "cite"),
    "current_attribution": ("nogat_core._attribution", "current"),
    # results, files and progress
    "JsonResultMixin": ("nogat_core._serialization", "JsonResultMixin"),
    "to_jsonable": ("nogat_core._serialization", "to_jsonable"),
    "atomic_output": ("nogat_core._atomic", "atomic_output"),
    "is_same_file": ("nogat_core._atomic", "is_same_file"),
    "staging_directory": ("nogat_core._atomic", "staging_directory"),
    "OutputPlan": ("nogat_core._outputs", "OutputPlan"),
    "PlannedOutput": ("nogat_core._outputs", "PlannedOutput"),
    "conflict_error": ("nogat_core._outputs", "conflict_error"),
    "join_plans": ("nogat_core._outputs", "join_plans"),
    "plan_directory": ("nogat_core._outputs", "plan_directory"),
    "plan_json_schema": ("nogat_core._outputs", "plan_json_schema"),
    "plan_output": ("nogat_core._outputs", "plan_output"),
    "plan_outputs": ("nogat_core._outputs", "plan_outputs"),
    "refuse_input_as_output": ("nogat_core._outputs", "refuse_input_as_output"),
    "report_progress": ("nogat_core._progress", "report"),
    "read_json": ("nogat_core._inputs", "read_json"),
    "read_json_lines": ("nogat_core._inputs", "read_json_lines"),
    # settings
    "Setting": ("nogat_core._settings", "Setting"),
    "api_key": ("nogat_core._settings", "api_key"),
    "config_path": ("nogat_core._settings", "config_path"),
    "gui_addresses": ("nogat_core._settings", "gui_addresses"),
    "operator_table": ("nogat_core._settings", "operator_table"),
    "resolve_setting": ("nogat_core._settings", "resolve_setting"),
    "secret": ("nogat_core._settings", "secret"),
    # guides
    "Flow": ("nogat_core.guide", "Flow"),
    "Guide": ("nogat_core.guide", "Guide"),
    "Step": ("nogat_core.guide", "Step"),
}

__all__ = [
    "__version__",
    "API_BASE",
    "Attribution",
    "AttributionLike",
    "COMMAND_ERRORS",
    "CalculationError",
    "Command",
    "CommandResult",
    "ConflictError",
    "ConstraintRange",
    "Deprecated",
    "Document",
    "ERROR_CODES",
    "Effects",
    "ErrorSpec",
    "FRAMEWORK_NOTICES",
    "FileRecord",
    "Flow",
    "ForbiddenPathError",
    "Guide",
    "InputDataError",
    "InvalidParameterError",
    "Item",
    "JsonResultMixin",
    "MissingDependencyError",
    "NogatCoreError",
    "NogatCoreWarning",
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
    "Renderer",
    "RestRoute",
    "Setting",
    "Step",
    "Tool",
    "TypicalRange",
    "UnreferencedFormula",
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
    "current_attribution",
    "current_tool",
    "error_document",
    "error_schema",
    "gui_addresses",
    "input_schema",
    "is_same_file",
    "join_plans",
    "load_tool",
    "operation_id_of",
    "operator_table",
    "own_text_spec",
    "plan_directory",
    "plan_json_schema",
    "plan_output",
    "plan_outputs",
    "read_json",
    "read_json_lines",
    "record_formula",
    "recording_formulas",
    "refuse_input_as_output",
    "render",
    "report_progress",
    "resolve_setting",
    "result_schema",
    "secret",
    "staging_directory",
    "to_jsonable",
    "typical_range_fields",
    "warn_outside_applicability",
    "warning_code",
    "warning_spec",
]


def __getattr__(name: str) -> Any:
    """Import a public name when it is first used (AGI-7.3)."""
    try:
        module, attribute = _EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module 'nogat_core' has no attribute {name!r}") from None
    value = getattr(importlib.import_module(module), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """List the public names with the module's own."""
    return sorted({*globals(), *_EXPORTS})


if TYPE_CHECKING:
    from nogat_core._atomic import atomic_output, is_same_file, staging_directory
    from nogat_core._attribution import Attribution, AttributionLike, cite
    from nogat_core._attribution import current as current_attribution
    from nogat_core._formula_versions import record as record_formula
    from nogat_core._formula_versions import recording as recording_formulas
    from nogat_core._formulas import (
        ConstraintRange,
        checked_inputs,
        checked_outputs,
        constraint_option,
        constraint_range,
    )
    from nogat_core._inputs import read_json, read_json_lines
    from nogat_core._outputs import (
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
    from nogat_core._progress import report as report_progress
    from nogat_core._ranges import RangeTable, TypicalRange
    from nogat_core._serialization import JsonResultMixin, to_jsonable
    from nogat_core._settings import (
        Setting,
        api_key,
        config_path,
        gui_addresses,
        operator_table,
        resolve_setting,
        secret,
    )
    from nogat_core._warnings import (
        Deprecated,
        NogatCoreWarning,
        OutsideApplicability,
        OutsideUnverifiedRange,
        UnreferencedFormula,
        render,
        typical_range_fields,
        warn_outside_applicability,
        warning_code,
    )
    from nogat_core.catalog.dispatch import call_allowed_dirs
    from nogat_core.catalog.document import Document, input_schema
    from nogat_core.catalog.envelope import (
        CommandResult,
        FileRecord,
        Item,
        Notice,
        OperationOutput,
        capture_warnings,
        result_schema,
    )
    from nogat_core.catalog.lines import ParsedCommand
    from nogat_core.catalog.notices import (
        FRAMEWORK_NOTICES,
        NoticeRegistry,
        NoticeSpec,
        own_text_spec,
        warning_spec,
    )
    from nogat_core.catalog.spec import (
        API_BASE,
        Command,
        Effects,
        Option,
        RangeCheck,
        RestRoute,
        operation_id_of,
    )
    from nogat_core.exceptions import (
        COMMAND_ERRORS,
        ERROR_CODES,
        CalculationError,
        ConflictError,
        ErrorSpec,
        ForbiddenPathError,
        InputDataError,
        InvalidParameterError,
        MissingDependencyError,
        NogatCoreError,
        NotFoundError,
        OutputError,
        error_document,
        error_schema,
    )
    from nogat_core.guide import Flow, Guide, Step
    from nogat_core.tool import Renderer, Tool, current_tool, load_tool
