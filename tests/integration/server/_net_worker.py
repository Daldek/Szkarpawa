"""The server's worker with a ``net fetch`` that tells its fetches apart.

The toy's provider answers a key with the same value every time, so an answer of the
server's cache of a day would look like a new fetch. This module gives each fetch a
random ``fetch`` id of its own beside the provider's value, then serves as
``nogat_core.server._worker`` does; the tests of the cache start it as the app's
``worker_module``.
"""

import secrets

import tests.toy.operations
from nogat_core import OperationOutput
from nogat_core.server import _worker

_fetch = tests.toy.operations.net_fetch


def _told_apart(*, key: str) -> OperationOutput:
    fetched = _fetch(key=key)
    result = {**fetched.result, "fetch": secrets.token_hex(16)}
    return OperationOutput(result, fetched.notices, attribution=fetched.attribution)


tests.toy.operations.net_fetch = _told_apart

if __name__ == "__main__":
    _worker.main()
