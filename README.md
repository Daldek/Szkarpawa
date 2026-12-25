# Szkarpawa: the framework of the Nogat computation tools

## What it is

Szkarpawa is a Python framework for developers of Nogat computation tools. A tool
declares its commands once in a catalog; Szkarpawa turns it into the tool's Python
API, CLI, MCP server and REST server, with one result envelope, error registry,
notices, formula specifications and computation versions. Szkarpawa itself has no
CLI, MCP or REST server.

## Installation

Prerequisites: Git and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
uv venv .venv
uv pip install "szkarpawa @ git+https://github.com/Daldek/Szkarpawa.git@fa76ffa14e5f19eeb498f7acde8191e2740a7c0c"
.venv/bin/python -c "import szkarpawa; print(szkarpawa.__version__)"
```

## First use

1. Create the four-file `demo` tool in the [usage guide](https://github.com/Daldek/Szkarpawa/blob/main/docs/USAGE.md#a-tool-on-szkarpawa).
2. Add the `demo` CLI entry point shown there to the tool's package.
3. Run `demo series mean --values 1,2,4.5 --json` to get its result envelope.

## More

- [Usage guide](https://github.com/Daldek/Szkarpawa/blob/main/docs/USAGE.md)
- [Changelog](https://github.com/Daldek/Szkarpawa/blob/main/CHANGELOG.md)
- [Licence](https://github.com/Daldek/Szkarpawa/blob/main/LICENSE)

MIT licence · Author: Piotr de Bever ([Daldek](https://github.com/Daldek))
