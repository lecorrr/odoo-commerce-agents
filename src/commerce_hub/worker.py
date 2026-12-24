"""The process that does the jobs. As many of them as needed may run side by side."""

import asyncio
import logging
import signal
from contextlib import suppress
from pathlib import Path

from commerce_hub.config import Settings
from commerce_hub.heartbeat import beat
from commerce_hub.wiring import VERSION, App, open_app

log = logging.getLogger(__name__)
_BEAT_SECONDS = 10
# Docker sends SIGKILL after the stop_grace_period of the service, 30 seconds.
_TIME_TO_FINISH = 20


async def run(settings: Settings, heartbeat: Path) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(name, stop.set)
    async with open_app(settings, "worker") as app:
        log.info("the worker of commerce hub %s is ready", VERSION)
        await serve(app, stop, heartbeat)
    log.info("the worker has stopped")


async def serve(app: App, stop: asyncio.Event, heartbeat: Path) -> None:
    async with asyncio.TaskGroup() as group:
        others = [
            group.create_task(app.signals.run()),
            group.create_task(_beat(app, heartbeat)),
        ]
        jobs = asyncio.create_task(app.hub.queue.serve(app.hub.crews, stop))
        stopping = asyncio.create_task(stop.wait())
        # Whichever ends first: a call to stop, or the queue itself with an error.
        await asyncio.wait({jobs, stopping}, return_when=asyncio.FIRST_COMPLETED)
        stopping.cancel()
        await asyncio.wait({jobs}, timeout=_TIME_TO_FINISH)
        jobs.cancel()
        with suppress(asyncio.CancelledError):
            await jobs
        for task in others:
            task.cancel()


async def _beat(app: App, heartbeat: Path) -> None:
    """A sign of life for the health check. It stops when the loop or the database does."""
    while True:
        try:
            await app.database.check()
            await asyncio.to_thread(beat, heartbeat)
        except Exception as error:  # noqa: BLE001  # it is a worker that has to go on
            log.warning("no heartbeat: %s", type(error).__name__)
        await asyncio.sleep(_BEAT_SECONDS)
