# Szkarpawa

Szkarpawa is a Python framework for developers of Nogat computation tools. A tool
declares commands once; Szkarpawa supplies its Python API, CLI, MCP and REST
interfaces. Szkarpawa itself has no CLI, MCP or REST server.

## Install

1. Install Python 3.12 or newer, Git and [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. In your project's directory, install the tagged release in a virtual environment:

   ```sh
   uv venv .venv
   uv pip install "szkarpawa @ git+https://github.com/Daldek/Szkarpawa.git@v0.4.0"
   ```

3. Check the installed version (there is no `szkarpawa --version` command):

   ```sh
   .venv/bin/python -c "import szkarpawa; print(szkarpawa.__version__)"
   ```

For the optional MCP and REST dependencies, see the [usage guide](docs/USAGE.md).

## First use

1. Create the four-file `demo` tool in the [usage guide](docs/USAGE.md#a-tool-on-szkarpawa).
2. Add the `demo` CLI entry point shown there to the tool's package.
3. Run `demo series mean --values 1,2,4.5 --json` to get its result envelope.

## More

- [Usage guide](docs/USAGE.md) · [Changelog](CHANGELOG.md) · [MIT licence](LICENSE)
- [Computation tools](https://github.com/Daldek/Nogat/blob/main/docs/plans/2026-12-06-computation-tools.md)

Author: Piotr de Bever ([Daldek](https://github.com/Daldek)).
