import asyncio

from commerce_hub.store.database import Database
from commerce_hub.store.signals import Signals, wait_for


async def test_a_signal_wakes_whoever_waits_for_its_topic(
    database: Database, database_url: str
) -> None:
    signals = Signals(database_url)
    listening = asyncio.create_task(signals.run())
    try:
        async with signals.expect("job") as job, signals.expect("message:7") as message:
            async with asyncio.timeout(5):
                await job.wait()  # everybody is woken when the listening starts
            job.clear()
            message.clear()
            async with database.transaction() as tx:
                await tx.jobs.add("send", "a")
                assert not job.is_set(), "nobody may look before the transaction is over"
            async with asyncio.timeout(5):
                await job.wait()
            assert not message.is_set()
    finally:
        listening.cancel()
    assert signals._waiting == {}


async def test_waiting_ends_without_a_signal_too() -> None:
    event = asyncio.Event()
    await wait_for(event, 0.01)
    event.set()
    await wait_for(event, 60)
    assert not event.is_set()
