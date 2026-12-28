"""The answers of the server: how much of them it holds at one time.

A few numbers in a query can ask for a hydrograph of a million ordinates, so an answer
can be thousands of times larger than its request. The outcome of a run stays the text
its worker wrote; one larger than
:data:`~szkarpawa.server._worker.RESULT_MAX_BYTES` never leaves the worker, and
the answers above :data:`LARGE_BYTES` that the server is sending take at most
:data:`SENDING_BYTES` together, however slowly their clients read. An answer that does
not fit is refused with ``Retry-After``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Final

from starlette.responses import Response

if TYPE_CHECKING:
    from starlette.types import Receive, Scope, Send

__all__ = ["SENDING_BYTES", "Answers", "LargeAnswer"]

SENDING_BYTES: Final = 64 << 20
"""How much the large answers being sent take together [B]."""
LARGE_BYTES: Final = 1 << 20
"""A larger answer is counted [B]."""
_CHUNK: Final = 256 << 10


class Answers:
    """The large answers one server is sending."""

    def __init__(self) -> None:
        self.sending = 0

    def fits(self, size: int) -> bool:
        """Tell whether an answer of ``size`` bytes may be sent now."""
        return size <= LARGE_BYTES or self.sending + size <= SENDING_BYTES

    def response(self, text: bytes, headers: Mapping[str, str]) -> Response:
        """Return the JSON answer of ``text``, counted while it is sent if large."""
        if len(text) <= LARGE_BYTES:
            return Response(text, media_type="application/json", headers=headers)
        return LargeAnswer(self, text, headers)


class LargeAnswer(Response):
    """An answer sent in parts, each once the client has taken the one before."""

    def __init__(
        self, answers: Answers, text: bytes, headers: Mapping[str, str]
    ) -> None:
        super().__init__(text, media_type="application/json", headers=headers)
        self._answers = answers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Send the answer; its bytes count until it is sent or its client is gone."""
        size = len(self.body)
        self._answers.sending += size
        try:
            await send(
                {
                    "type": "http.response.start",
                    "status": self.status_code,
                    "headers": self.raw_headers,
                }
            )
            for start in range(0, size, _CHUNK):
                part = self.body[start : start + _CHUNK]
                more = start + _CHUNK < size
                await send(
                    {"type": "http.response.body", "body": part, "more_body": more}
                )
        finally:
            self._answers.sending -= size
