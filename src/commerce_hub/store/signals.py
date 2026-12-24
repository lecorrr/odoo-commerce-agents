"""News from other processes, over LISTEN and NOTIFY.

A signal only says "look now". It can get lost, for example while the connection is being made
again, so everybody who waits for one also looks from time to time without it.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import psycopg

log = logging.getLogger(__name__)
_CHANNEL = "hub"


class Signals:
    def __init__(self, url: str) -> None:
        self._url = url
        self._waiting: dict[str, set[asyncio.Event]] = {}

    @asynccontextmanager
    async def expect(self, topic: str) -> AsyncIterator[asyncio.Event]:
        """An event that is set at each signal on the topic. Whoever waits clears it."""
        event = asyncio.Event()
        events = self._waiting.setdefault(topic, set())
        events.add(event)
        try:
            yield event
        finally:
            events.discard(event)
            if not events and self._waiting.get(topic) is events:
                del self._waiting[topic]

    async def run(self) -> None:
        """Listen for ever. Without the database it keeps trying."""
        while True:
            try:
                await self._listen()
            except psycopg.OperationalError as error:
                log.warning("lost the connection for signals: %s", type(error).__name__)
            await asyncio.sleep(2)

    async def _listen(self) -> None:
        connection = await psycopg.AsyncConnection.connect(
            self._url, autocommit=True, connect_timeout=10, application_name="commerce-hub-signals"
        )
        async with connection:
            await connection.execute(f"LISTEN {_CHANNEL}")
            self._wake_everybody()  # something may have happened while nobody listened
            async for notification in connection.notifies():
                for event in self._waiting.get(notification.payload, ()):
                    event.set()

    def _wake_everybody(self) -> None:
        for events in self._waiting.values():
            for event in events:
                event.set()


async def wait_for(event: asyncio.Event, seconds: float) -> None:
    """Until the signal or until the time is up, whichever comes first."""
    try:
        async with asyncio.timeout(seconds):
            await event.wait()
    except TimeoutError:
        pass
    event.clear()
