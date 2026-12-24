import asyncio
from datetime import timedelta

from commerce_hub.store.database import Database
from commerce_hub.store.signals import Signals, wait_for
from tests.clock import Clock


async def test_a_file_is_put_together_from_its_pieces(database: Database, clock: Clock) -> None:
    async with database.transaction() as tx:
        assert await tx.exchange.append("s", "import.xml", b"<a>") == 3
        assert await tx.exchange.append("s", "import.xml", "ї".encode()) == 5
        assert await tx.exchange.append("other", "import.xml", b"x") == 1
        file = await tx.exchange.find("s", "import.xml")
        assert file is not None
        assert await tx.exchange.content(file) == "<a>ї".encode()
        assert await tx.exchange.mark_queued(file)
        assert not await tx.exchange.mark_queued(file)
        await tx.exchange.close(file, "no price type")
        closed = await tx.exchange.get(file.id)
        assert closed is not None
        assert (closed.state, closed.error) == ("failed", "no price type")
        assert await tx.exchange.content(closed) == b""
        # 1C tries again with the same name.
        assert await tx.exchange.append("s", "import.xml", b"<b>") == 3
        assert await tx.exchange.forget_older_than(clock() + timedelta(days=1)) == 2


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
