"""Command catalog: the single source of truth for every interface of a tool.

A tool declares each command once (:class:`Command`, :class:`Option`) in its group
modules; its :class:`~nogat_core.Tool` collects them, and the CLI, the MCP server, the
REST server and the generated agent guides are built from them, while Python callers
reach the same operations through :meth:`~nogat_core.Tool.run_command`.

Submodules: :mod:`~nogat_core.catalog.spec` (declarations),
:mod:`~nogat_core.catalog.envelope` (envelope, notices, operation return protocol),
:mod:`~nogat_core.catalog.notices` (notice registries),
:mod:`~nogat_core.catalog.dispatch` (lookup, validation, running),
:mod:`~nogat_core.catalog.document` (catalog documents and input schemas),
:mod:`~nogat_core.catalog.lines` (command lines), :mod:`~nogat_core.catalog.groups`
(collecting a tool's groups), and the framework's own groups
:mod:`~nogat_core.catalog.config` and :mod:`~nogat_core.catalog.meta`.

How a tool adds a command
-------------------------
1. **Operation.** A public, documented (NumPy docstring), fully type-hinted,
   keyword-only function of the tool. Its parameters are named exactly like the
   options, take JSON-friendly values (numbers, strings, lists, paths as ``str``) and
   have a Python default wherever the option has no ``required=True``. It returns a
   ``JsonResultMixin`` result, or an :class:`OperationOutput` when it has notices
   (for the tool's warnings use :func:`capture_warnings`) or writes files; it raises
   the errors of :mod:`nogat_core.exceptions`.
2. **Declaration.** A group module of the tool exporting ``COMMANDS``, a tuple of
   :class:`Command` whose ``operation_id`` and ``result_schema`` carry the tool's
   prefix::

       COMMANDS = (
           Command(
               name="tc kirpich",
               operation_id="hydrolog_tc_kirpich",
               summary="...",               # English, <= 100 characters
               summary_pl="...",            # its Polish translation
               description="...",           # English: method, literature, limits
               description_pl="...",
               function="hydrolog.operations.tc_kirpich",
               options=(
                   Option("length_km", "number", "Channel length [km]",
                          "Długość cieku [km]", required=True,
                          exclusive_minimum=0, unit="km"),
               ),
               examples=({"length_km": 8.2, "slope_m_per_m": 0.023},),
               example_results=({"tc_min": 76.1},),
               result_schema="hydrolog-tc-kirpich/1",
               computation_version=1,
           ),
       )

   Declarations are checked when the module is imported (unique names, choices only
   for ``choice``, ``operation_id`` = ``<tool>_`` and the snake_case of ``name``,
   function path format, ``computation_version`` an integer from 1...).
3. **Registration.** The module's name in ``Tool.groups`` (its position is the group
   order in the help and the agent guide).
4. **Tests.** Every command needs at least one ``examples`` entry; a tool's catalog
   tests run each example through :meth:`~nogat_core.Tool.run_command`, and its
   reference corpus (:mod:`nogat_core.testing.corpus`) guards its
   ``computation_version``.
"""

from nogat_core.catalog.document import Document, catalog_document, input_schema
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

__all__ = [
    "API_BASE",
    "FRAMEWORK_NOTICES",
    "Command",
    "CommandResult",
    "Document",
    "Effects",
    "FileRecord",
    "Item",
    "Notice",
    "NoticeRegistry",
    "NoticeSpec",
    "OperationOutput",
    "Option",
    "ParsedCommand",
    "RangeCheck",
    "RestRoute",
    "capture_warnings",
    "catalog_document",
    "input_schema",
    "operation_id_of",
    "own_text_spec",
    "result_schema",
    "warning_spec",
]
