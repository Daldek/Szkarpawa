"""Command line of a tool, generated from its command catalog.

``<tool> <group> <command> --option VALUE ...`` runs one catalog command of the tool
(:meth:`~nogat_core.Tool.commands`); ``<tool> mcp`` starts its MCP server and
``<tool> server`` its REST server. A tool's console script is one line::

    def main() -> None:
        raise SystemExit(nogat_core.cli.main(TOOL))

The modules are:

* :mod:`nogat_core.cli.main` -- the entry point :func:`main`;
* :mod:`nogat_core.cli.args` -- general flags, group and command words, language;
* :mod:`nogat_core.cli.parser` -- the argparse parsers and help generated from the
  catalog;
* :mod:`nogat_core.cli.values` -- command-line text to JSON-native option values;
* :mod:`nogat_core.cli.render` -- the text summary of a result and of an error;
* :mod:`nogat_core.cli.texts` -- the Polish and English words the CLI adds to the
  catalog.

Nothing here is specific to a tool or a command: a command added to a catalog is
available on its tool's command line, with help, ``--json`` and ``--schema``, without
changes to this package.
"""

from nogat_core.cli.main import main

__all__ = ["main"]
