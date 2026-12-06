"""The cache of the commands that use the network (AGI-6.8).

A command whose catalog entry has ``network`` fetches its data from a provider. A
public server must never send one provider request per client request, so the server
keeps each successful envelope of such a command a day (:data:`TTL_S`) under its
normalized options, at most :data:`SIZE` of them (the least recently used goes first),
and concurrent requests of one key wait for one run (single flight). An error or an
envelope that is not ``ok`` is never kept. Nothing here imports Starlette.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final

from nogat_core.server._runner import Outcome

__all__ = ["SIZE", "TTL_S", "ProviderCache", "cache_key"]

TTL_S: Final = 86_400.0
"""How long a provider's answer is kept [s] (a day)."""
SIZE: Final = 4096
"""The most answers kept."""


def cache_key(command: str, options: Mapping[str, Any]) -> str:
    """Return the key of a run: the command and its normalized options as JSON.

    Parameters
    ----------
    command : str
        The catalog name of the command.
    options : Mapping
        Its normalized options.

    Returns
    -------
    str
        The key.
    """
    return json.dumps(
        [command, options], sort_keys=True, ensure_ascii=False, allow_nan=False
    )


class ProviderCache:
    """Successful envelopes of the network commands, per key, for :data:`TTL_S`.

    Parameters
    ----------
    ttl_s : float, optional
        How long an answer is kept [s].
    size : int, optional
        The most answers kept.
    clock : callable, optional
        The monotonic clock [s]; tests pass their own.
    """

    def __init__(
        self,
        *,
        ttl_s: float = TTL_S,
        size: int = SIZE,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl_s = ttl_s
        self.size = size
        self._clock = clock
        self._kept: OrderedDict[str, tuple[float, Outcome]] = OrderedDict()
        self._flying: dict[str, asyncio.Future[Outcome]] = {}

    def lookup(self, key: str) -> tuple[Outcome, float] | None:
        """Return a kept answer and its age [s], or ``None``."""
        found = self._kept.get(key)
        if found is None:
            return None
        stored, outcome = found
        age = self._clock() - stored
        if age >= self.ttl_s:
            del self._kept[key]
            return None
        self._kept.move_to_end(key)
        return outcome, age

    async def get(
        self, key: str, run: Callable[[], Awaitable[Outcome]]
    ) -> tuple[Outcome, float]:
        """Return the answer of ``key`` and its age [s], running ``run`` when needed.

        ``run`` runs to its end whether or not its client still waits, so every
        client of the key gets the one answer.
        """
        found = self.lookup(key)
        if found is not None:
            return found
        flying = self._flying.get(key)
        if flying is not None:
            outcome = await asyncio.shield(flying)
            return outcome, 0.0
        future: asyncio.Future[Outcome] = asyncio.get_running_loop().create_future()
        self._flying[key] = future
        try:
            outcome = await run()
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
                future.exception()  # retrieved: no warning when nobody waits
            raise
        finally:
            self._flying.pop(key, None)
        if not outcome.error and outcome.document.get("status") == "ok":
            self._kept[key] = (self._clock(), outcome)
            self._kept.move_to_end(key)
            while len(self._kept) > self.size:
                self._kept.popitem(last=False)
        future.set_result(outcome)
        return outcome, 0.0

    def remaining_s(self, age_s: float) -> int:
        """Return the remaining life [s] of an answer of age ``age_s``, at least 0."""
        return max(0, int(self.ttl_s - age_s))
