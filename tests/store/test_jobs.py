import asyncio
import random
from datetime import timedelta

from commerce_hub.store.database import Database
from commerce_hub.store.jobs import Job

LEASE = timedelta(seconds=60)
SOON = timedelta(seconds=30)
KINDS = ("turn", "send", "poll")


async def claim(database: Database) -> Job | None:
    async with database.transaction() as tx:
        return await tx.jobs.claim(dict.fromkeys(KINDS, LEASE))


async def test_jobs_of_a_lane_wait_for_each_other_and_other_lanes_do_not(
    database: Database,
) -> None:
    async with database.transaction() as tx:
        await tx.jobs.add("send", "send:a", {"n": 1})
        await tx.jobs.add("send", "send:a", {"n": 2})
        await tx.jobs.add("send", "send:b", {"n": 3})
    first, second = await claim(database), await claim(database)
    assert first is not None
    assert second is not None
    assert [first.payload["n"], second.payload["n"]] == [1, 3]
    assert await claim(database) is None
    async with database.transaction() as tx:
        assert await tx.jobs.finish(first)
    third = await claim(database)
    assert third is not None
    assert third.payload == {"n": 2}


async def test_a_job_that_waits_for_its_retry_holds_its_lane(database: Database) -> None:
    async with database.transaction() as tx:
        await tx.jobs.add("send", "send:a", {"n": 1})
        await tx.jobs.add("send", "send:a", {"n": 2})
    first = await claim(database)
    assert first is not None
    async with database.transaction() as tx:
        await tx.jobs.retry(first, SOON, "429")
    assert await claim(database) is None, "the second message would overtake the first"


async def test_a_burst_becomes_one_job_that_cannot_be_put_off_for_ever(
    database: Database,
) -> None:
    async with database.transaction() as tx:
        for number in range(3):
            await tx.jobs.add(
                "turn", "turn:a", {"n": number}, key="turn:a", delay=timedelta(seconds=2),
                no_later_than=timedelta(seconds=6),
            )  # fmt: skip
        cursor = await tx.connection.execute(
            "SELECT payload, run_at - created_at AS wait FROM jobs"
        )
        assert await cursor.fetchall() == [{"payload": {"n": 2}, "wait": timedelta(seconds=2)}]
        await tx.jobs.add(
            "turn", "turn:a", key="turn:a", delay=timedelta(minutes=5),
            no_later_than=timedelta(seconds=6),
        )  # fmt: skip
        cursor = await tx.connection.execute("SELECT run_at - created_at AS wait FROM jobs")
        assert await cursor.fetchall() == [{"wait": timedelta(seconds=6)}]


async def test_a_request_made_while_the_job_runs_is_not_lost(database: Database) -> None:
    async with database.transaction() as tx:
        await tx.jobs.add("turn", "turn:a", {"n": 1}, key="turn:a")
    running = await claim(database)
    assert running is not None
    async with database.transaction() as tx:
        await tx.jobs.add("turn", "turn:a", {"n": 2}, key="turn:a")
        await tx.jobs.retry(running, SOON, "timeout")
    following = await claim(database)
    assert following is not None
    assert following.payload == {"n": 2}


async def test_work_that_repeats_is_planned_once(database: Database) -> None:
    async with database.transaction() as tx:
        await tx.jobs.add_if_absent("poll", key="poll:prom")
        await tx.jobs.add_if_absent("poll", key="poll:prom")
    job = await claim(database)
    assert job is not None
    async with database.transaction() as tx:
        await tx.jobs.add_if_absent("poll", key="poll:prom")
    assert await claim(database) is None


async def test_a_worker_that_lost_its_lease_cannot_finish_the_job(database: Database) -> None:
    async with database.transaction() as tx:
        await tx.jobs.add("send", "send:a")
        lost = await tx.jobs.claim(dict.fromkeys(KINDS, timedelta(seconds=-1)))
    assert lost is not None
    async with database.transaction() as tx:
        (found,) = await tx.jobs.take_back_abandoned(LEASE)
        assert await tx.jobs.take_back_abandoned(LEASE) == [], "another worker looks as well"
        assert not await tx.jobs.finish(lost)
        await tx.jobs.retry(found, timedelta(0), "the worker died")
    again = await claim(database)
    assert again is not None
    assert again.attempts == 2
    async with database.transaction() as tx:
        assert not await tx.jobs.finish(lost)
        assert await tx.jobs.finish(again)


async def test_news_give_a_waiting_job_all_its_attempts_again(database: Database) -> None:
    """Or a customer who goes on writing while Odoo is down would use them all up."""
    async with database.transaction() as tx:
        await tx.jobs.add("send", "send:a", key="send:a")
    late = await claim(database)
    assert late is not None
    async with database.transaction() as tx:
        await tx.jobs.retry(late, SOON, "no answer")
        assert await tx.jobs.is_queued("send:a")
    assert await claim(database) is None
    async with database.transaction() as tx:
        await tx.jobs.add("send", "send:a", key="send:a")
    again = await claim(database)
    assert again is not None
    assert (again.id, again.attempts) == (late.id, 1)
    async with database.transaction() as tx:
        assert not await tx.jobs.finish(late), "it was an earlier run, with the same number"
        assert await tx.jobs.finish(again)


async def test_answers_to_a_customer_run_out_of_attempts(database: Database) -> None:
    """Who keeps writing while the model is down would never be handed over to a person."""
    async with database.transaction() as tx:
        await tx.jobs.add("turn", "turn:a", key="turn:a")
    first = await claim(database)
    assert first is not None
    async with database.transaction() as tx:
        await tx.jobs.retry(first, SOON, "no answer")
        await tx.jobs.add("turn", "turn:a", key="turn:a")  # the customer wrote after the failure
    second = await claim(database)
    assert second is not None
    async with database.transaction() as tx:
        await tx.jobs.add("turn", "turn:a", key="turn:a")  # and during the next attempt
        await tx.jobs.retry(second, SOON, "no answer")
    third = await claim(database)
    assert third is not None
    assert (second.attempts, third.attempts) == (2, 3)


async def test_each_kind_of_job_has_its_own_lease(database: Database) -> None:
    leases = {"turn": timedelta(seconds=90), "poll": timedelta(minutes=15)}
    async with database.transaction() as tx:
        await tx.jobs.add("turn", "turn:a")
        await tx.jobs.add("poll", "poll")
        for _ in leases:
            job = await tx.jobs.claim(leases)
            assert job is not None
            assert timedelta(0) <= job.locked_until - job.created_at - leases[job.kind] < SOON


async def test_a_failed_job_stays_and_can_be_run_again(database: Database) -> None:
    async with database.transaction() as tx:
        await tx.jobs.add("send", "send:a", {"n": 1})
        await tx.jobs.add("send", "send:a", {"n": 2})
    job = await claim(database)
    assert job is not None
    async with database.transaction() as tx:
        await tx.jobs.fail(job, "refused")
        assert [row["error"] for row in await tx.jobs.failed()] == ["refused"]
        assert not await tx.jobs.run_again(job.id + 1000)
    following = await claim(database)
    assert following is not None
    assert following.payload == {"n": 2}, "a failed job does not block its lane"
    async with database.transaction() as tx:
        await tx.jobs.finish(following)
        assert await tx.jobs.run_again(job.id)
    again = await claim(database)
    assert again is not None
    assert (again.id, again.attempts) == (job.id, 1)


async def test_a_failed_job_whose_work_waits_already_is_done_once(database: Database) -> None:
    async with database.transaction() as tx:
        await tx.jobs.add("turn", "chat", {}, key="turn:chat")
    failed = await claim(database)
    assert failed
    async with database.transaction() as tx:
        await tx.jobs.fail(failed, "broken")
        await tx.jobs.add("turn", "chat", {}, key="turn:chat")
    async with database.transaction() as tx:
        assert await tx.jobs.run_again(failed.id)
        assert await tx.jobs.failed() == []
    again = await claim(database)
    assert again
    async with database.transaction() as tx:
        assert await tx.jobs.finish(again)
    assert await claim(database) is None


async def test_many_workers_do_every_job_once_and_in_the_order_of_its_lane(
    database: Database,
) -> None:
    lanes, per_lane = 12, 12
    async with database.transaction() as tx:
        for number in range(per_lane):
            for lane in range(lanes):
                await tx.jobs.add("send", f"send:{lane}", {"n": number})
    done: list[tuple[str, int]] = []
    running: set[str] = set()

    async def worker(seed: int) -> None:
        chance = random.Random(seed)  # not a secret  # noqa: S311
        idle = 0
        while idle < 20:
            job = await claim(database)
            if job is None:
                idle += 1
                await asyncio.sleep(0.005)
                continue
            idle = 0
            assert job.lane not in running
            running.add(job.lane)
            await asyncio.sleep(chance.random() / 500)
            done.append((job.lane, job.payload["n"]))
            running.discard(job.lane)
            async with database.transaction() as tx:
                assert await tx.jobs.finish(job)

    async with asyncio.TaskGroup() as group:
        for seed in range(8):
            group.create_task(worker(seed))
    assert len(done) == lanes * per_lane
    for lane in range(lanes):
        assert [n for name, n in done if name == f"send:{lane}"] == list(range(per_lane))
