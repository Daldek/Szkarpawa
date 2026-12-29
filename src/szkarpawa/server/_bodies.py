"""The bodies of requests: what the server reads and how much of it at one time.

A body of :data:`BODY_MAX_BYTES` can hold millions of small JSON values, each many
times larger in memory than in the text, and a server gets several bodies at once. So

* a body with more than :data:`ELEMENTS_MAX` values is refused before it is parsed
  (:func:`~szkarpawa._inputs.json_elements`): at 14 bytes a value, less than a time
  and its reading take, that is a body of the largest size;
* bodies above :data:`TURN_BYTES` are parsed and checked one after another
  (:meth:`Bodies.turn`); a queued run keeps its text alone;
* :data:`LARGE_AT_ONCE` bodies above :data:`LARGE_BYTES` are held at one time, from
  their first byte to the end of their run (:meth:`Bodies.place`); another waits
  :data:`PLACE_WAIT_S` for a place, then is refused with ``Retry-After``;
* a body has :data:`READ_S` to arrive, so a slow sender does not keep a place.
"""

from __future__ import annotations

import asyncio
import contextlib
import traceback
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Any, Final

from szkarpawa._inputs import json_elements, parse_json
from szkarpawa.exceptions import InvalidParameterError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from starlette.requests import Request

__all__ = [
    "BODY_MAX_BYTES",
    "ELEMENTS_MAX",
    "Bodies",
    "BodiesBusy",
    "options_of",
    "release",
]

BODY_MAX_BYTES: Final = 20 << 20
"""The largest body of a request [B]: a long series inline, a network, a batch."""
ELEMENTS_MAX: Final = 1_500_000
"""The most values a body may hold."""
TURN_BYTES: Final = 64 << 10
"""A larger body waits for its turn to be parsed [B]."""
LARGE_BYTES: Final = 1 << 20
"""A larger body, or one of an unknown size, needs a place [B]."""
LARGE_AT_ONCE: Final = 2
"""How many large bodies the server holds at one time."""
PLACE_WAIT_S: Final = 30.0
"""How long a large body waits for a place [s]."""
READ_S: Final = 120.0
"""How long a body may take to arrive [s]."""


class BodiesBusy(Exception):
    """No place for a large body came free within :data:`PLACE_WAIT_S`."""


def options_of(data: bytes) -> dict[str, Any]:
    """Return the JSON object of a body (an empty body: no options).

    Parameters
    ----------
    data : bytes
        The body.

    Returns
    -------
    dict
        The options.

    Raises
    ------
    InvalidParameterError
        More values than :data:`ELEMENTS_MAX` (``too_many_elements``), no JSON
        (``invalid_json``) or JSON that is no object (``wrong_type``).
    """
    if json_elements(data) > ELEMENTS_MAX:
        raise InvalidParameterError(
            f"The body holds more than {ELEMENTS_MAX} values",
            details={"reason": "too_many_elements", "limit": ELEMENTS_MAX},
            hint="Send a shorter series, or run the command on your computer.",
        )
    if not data.strip():
        return {}
    try:
        value = parse_json(data)
    except (ValueError, RecursionError) as exc:
        raise InvalidParameterError(
            f"The body is not valid JSON: {exc}", details={"reason": "invalid_json"}
        ) from exc
    if not isinstance(value, dict):
        raise InvalidParameterError(
            "The body must be a JSON object of the options",
            details={"reason": "wrong_type", "expected": "object"},
        )
    return value


def release(error: BaseException) -> None:
    """Drop the variables of the frames an error came through, the options among them.

    The frames may outlive the answer in a reference cycle until the next garbage
    collection, which a few large lists of numbers do not bring about.

    Parameters
    ----------
    error : BaseException
        The error, once it needs no traceback any more.
    """
    cause: BaseException | None = error
    while cause is not None:
        traceback.clear_frames(cause.__traceback__)
        cause = cause.__context__


class Bodies:
    """The bodies of one server.

    Parameters
    ----------
    max_bytes : int
        The largest body of a request [B].
    """

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max_bytes
        self._places = asyncio.Semaphore(LARGE_AT_ONCE)
        self._turn = asyncio.Lock()

    @contextlib.asynccontextmanager
    async def place(self, request: Request) -> AsyncIterator[None]:
        """Hold a place for the body of a request while the context runs.

        Raises
        ------
        BodiesBusy
            If a large body gets none in time.
        InvalidParameterError
            If the request declares a body larger than the limit (``too_large``).
        """
        declared = request.headers.get("content-length", "")
        size = int(declared) if declared.isdigit() else 0
        if size > self.max_bytes:
            raise self._too_large()
        if size <= LARGE_BYTES and "transfer-encoding" not in request.headers:
            yield
            return
        try:
            async with asyncio.timeout(PLACE_WAIT_S):
                await self._places.acquire()
        except TimeoutError:
            raise BodiesBusy from None
        try:
            yield
        finally:
            self._places.release()

    async def read(self, request: Request) -> bytes:
        """Return the body of a request.

        Raises
        ------
        InvalidParameterError
            A body larger than the limit (``too_large``) or one that takes longer
            than :data:`READ_S` to arrive (``body_timeout``).
        """
        chunks: list[bytes] = []
        size = 0
        try:
            async with asyncio.timeout(READ_S):
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise self._too_large()
                    chunks.append(chunk)
        except TimeoutError as exc:
            raise InvalidParameterError(
                f"The body did not arrive within {READ_S:g} s",
                details={"reason": "body_timeout", "timeout_s": READ_S},
            ) from exc
        return b"".join(chunks)

    def _too_large(self) -> InvalidParameterError:
        limit = self.max_bytes
        return InvalidParameterError(
            f"The request is larger than {limit} bytes",
            details={"reason": "too_large", "limit_bytes": limit},
        )

    def turn(self, data: bytes) -> AbstractAsyncContextManager[Any]:
        """Return the context in which a body is parsed and checked: one at a time."""
        if len(data) > TURN_BYTES:
            return self._turn
        return contextlib.nullcontext()
