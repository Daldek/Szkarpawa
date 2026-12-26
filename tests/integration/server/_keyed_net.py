"""The toy tool with one command: a ``net fetch`` its operator runs (``rest.key``)."""

import dataclasses

from szkarpawa import CONFIG_GROUP, META_GROUP, Tool
from tests.toy.runs import NET

COMMANDS = tuple(dataclasses.replace(command, rest_key=True) for command in NET)
TOOL = Tool(
    name="toy",
    title="Toy",
    version="1.2.3",
    package="tests.toy",
    ref=f"{__name__}:TOOL",
    summary="A toy tool of one keyed command of the network.",
    summary_pl="Zabawka z jednym poleceniem sieciowym, które wymaga klucza.",
    groups=(__name__, CONFIG_GROUP, META_GROUP),
)
