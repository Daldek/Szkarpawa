"""The server's worker with operations that fail as a defect of a tool would.

``calc add`` raises an exception whose text has a path and a secret, ``slow count`` (a
job) an ``OSError`` with its path, ``calc mean`` an error a caller can act on that names
a key file of the server. The tests start it as the app's ``worker_module``.
"""

import os

import tests.toy.operations
from szkarpawa.exceptions import SzkarpawaError
from szkarpawa.server import _worker

MODEL = "/srv/toy/models/add.bin"
SECRET = "secret-of-the-provider"
KEY_FILE = os.path.normpath(os.path.expanduser("~/.config/nogat/keys/toy-provider.key"))


def _defect(**options):
    try:
        raise ValueError(f"token={SECRET}")
    except ValueError as exc:
        raise RuntimeError(f"cannot map {MODEL}") from exc


def _missing(**options):
    raise FileNotFoundError(2, "No such file or directory", MODEL)


def _open_key(**options):
    raise SzkarpawaError(
        f"the key file {KEY_FILE} is open to others: set its mode to 0600",
        code="io_error",
        details={"reason": "key_file_open", "path": KEY_FILE},
        hint=f"Run chmod 600 {KEY_FILE}.",
    )


if __name__ == "__main__":  # not where a test imports the texts
    tests.toy.operations.calc_add = _defect
    tests.toy.operations.slow_count = _missing
    tests.toy.operations.calc_mean = _open_key
    _worker.main()
