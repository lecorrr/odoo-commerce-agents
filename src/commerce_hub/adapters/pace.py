"""Keeps to a limit of requests per minute, so that a service never has to refuse one of ours."""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable

from commerce_hub.errors import Unavailable


class Pace:
    def __init__(
        self,
        service: str,
        per_minute: int,
        *,
        clock: Callable[[], float],
        patience: float = 5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._service = service
        self._limit = per_minute
        self._clock = clock
        self._patience = patience
        self._sleep = sleep
        self._taken: deque[float] = deque()

    async def turn(self, *, background: bool = False) -> None:
        """Wait a little for a free place, or say when to come again.

        Work in the background gets half of the places. The rest are for customers who wait.
        """
        limit = self._limit // 2 if background else self._limit
        while (wait := self._seconds_until_free(limit)) > 0:
            if background or wait > self._patience:
                raise Unavailable(f"{self._service}: the limit of requests per minute", wait)
            await self._sleep(wait)
        self._taken.append(self._clock())

    def _seconds_until_free(self, limit: int) -> float:
        now = self._clock()
        while self._taken and now - self._taken[0] >= 60:
            self._taken.popleft()
        if len(self._taken) < limit:
            return 0
        return 60 - (now - self._taken[-limit])
