"""The runner of jobs, with real workers and a real queue."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest

from commerce_hub.errors import Refused, Unavailable
from commerce_hub.services.queue import Crew, Queue, Routine, Work
from commerce_hub.store.database import Database
from commerce_hub.store.jobs import Job
from commerce_hub.store.signals import Signals

KINDS = frozenset({"a"})


def make_queue(database: Database, work: Work, **more: Work) -> Queue:
    return Queue(
        database, Signals(database.url), {"a": work, "notify": Work(nothing, 1), **more}, {}
    )


async def nothing(job: Job) -> None:
    return


def failing(error: Exception) -> Callable[[Job], Awaitable[None]]:
    async def run(job: Job) -> None:
        raise error

    return run


async def add(database: Database, kind: str = "a", lane: str = "x") -> None:
    async with database.transaction() as tx:
        await tx.jobs.add(kind, lane)


async def jobs(database: Database) -> list[dict[str, Any]]:
    async with database.transaction() as tx:
        cursor = await tx.connection.execute(
            "SELECT kind, state, attempts, error, payload, run_at - now() AS wait"
            " FROM jobs ORDER BY id"
        )
        return await cursor.fetchall()


async def hurry(database: Database) -> None:
    async with database.transaction() as tx:
        await tx.connection.execute("UPDATE jobs SET run_at = now() WHERE state = 'queued'")


async def test_what_is_done_is_gone(database: Database) -> None:
    await add(database)
    queue = make_queue(database, Work(nothing, 1))
    assert await queue.run_next(KINDS)
    assert not await queue.run_next(KINDS)
    assert await jobs(database) == []


async def test_an_outage_is_waited_out(database: Database) -> None:
    await add(database)
    queue = make_queue(database, Work(failing(Unavailable("503", retry_after=120)), 3))
    await queue.run_next(KINDS)
    (job,) = await jobs(database)
    assert (job["state"], job["attempts"], job["error"]) == ("queued", 1, "503")
    assert timedelta(seconds=119) < job["wait"] <= timedelta(seconds=150)


@pytest.mark.parametrize(
    ("error", "attempts"),
    [(Unavailable("503"), 3), (ZeroDivisionError("oops"), 3), (Refused("422"), 1)],
)
async def test_giving_up(database: Database, error: Exception, attempts: int) -> None:
    given_up: list[str] = []

    async def give_up(job: Job, reason: str) -> None:
        given_up.append(reason)

    await add(database)
    queue = make_queue(database, Work(failing(error), 3, give_up=give_up))
    runs = 0
    while await queue.run_next(KINDS):
        runs += 1
        await hurry(database)
    assert runs == attempts
    assert len(given_up) == 1
    assert str(error) in given_up[0]
    assert await jobs(database) == [], "whoever takes over also tells the team"


async def test_a_job_that_nobody_can_finish_stays_for_a_person(database: Database) -> None:
    async def give_up(job: Job, reason: str) -> None:
        raise RuntimeError("this is broken too")

    for work in (
        Work(failing(Refused("422")), 3),
        Work(failing(Refused("422")), 3, give_up=give_up),
    ):
        await add(database)
        await make_queue(database, work).run_next(KINDS)
    states = [(job["kind"], job["state"]) for job in await jobs(database)]
    # One notice for both: a hundred failures of one kind are one problem.
    assert sorted(states) == [("a", "failed"), ("a", "failed"), ("notify", "queued")]


async def test_every_lost_order_is_told(database: Database) -> None:
    work = Work(failing(Refused("422")), 3, title="замовлення з маркетплейсу", tell_each=True)
    for _ in range(2):
        await add(database)
        await make_queue(database, work).run_next(KINDS)
    failed_1, notice_1, failed_2, notice_2 = await jobs(database)
    assert [job["state"] for job in (failed_1, failed_2)] == ["failed", "failed"]
    titles = {notice["payload"]["title"] for notice in (notice_1, notice_2)}
    assert titles == {"Не вдалося: замовлення з маркетплейсу"}
    details = [notice["payload"]["details"] for notice in (notice_1, notice_2)]
    assert details[0]["job"] != details[1]["job"]
    assert (details[0]["error"], details[0]["attempts"]) == ("422", 1)


async def test_a_notice_that_fails_makes_no_other_notice(database: Database) -> None:
    await add(database, "notify", "notify")
    queue = Queue(database, Signals(database.url), {"notify": Work(failing(Refused("404")), 3)}, {})
    await queue.run_next(frozenset({"notify"}))
    assert [(job["kind"], job["state"]) for job in await jobs(database)] == [("notify", "failed")]


async def test_a_job_that_hangs_is_stopped(database: Database) -> None:
    async def hang(job: Job) -> None:
        await asyncio.sleep(60)

    await add(database)
    queue = make_queue(database, Work(hang, 2, timeout=timedelta(seconds=0.05)))
    await queue.run_next(KINDS)
    (job,) = await jobs(database)
    assert (job["state"], job["error"]) == ("queued", "ran out of time")


async def test_the_job_of_a_dead_worker_is_done_by_another(database: Database) -> None:
    await add(database)
    async with database.transaction() as tx:
        # and its worker is never seen again
        await tx.jobs.claim(dict.fromkeys(KINDS, timedelta(seconds=-1)))
    queue = make_queue(database, Work(nothing, 3))
    await queue.rescue_abandoned()
    await hurry(database)
    assert await queue.run_next(KINDS)
    assert await jobs(database) == []


async def test_a_routine_comes_back(database: Database) -> None:
    more = [True, False]

    async def look() -> bool:
        return more.pop(0)

    queue = Queue(database, Signals(database.url), {}, {"r": Routine(look, timedelta(minutes=5))})
    await queue.plan_routines()
    await queue.plan_routines()
    waits = []
    for _ in range(2):
        await queue.run_next(frozenset({"r"}))
        (job,) = await jobs(database)
        waits.append(round(job["wait"].total_seconds()))
    assert waits == [0, 300]


async def test_a_routine_that_comes_more_often_now_does_not_sit_out_its_old_pause(
    database: Database,
) -> None:
    async def look() -> bool:
        return False

    for minutes in (30, 1):
        routine = Routine(look, timedelta(minutes=minutes))
        queue = Queue(database, Signals(database.url), {}, {"r": routine})
        await queue.plan_routines()
        await queue.run_next(frozenset({"r"}))
    (job,) = await jobs(database)
    assert timedelta(seconds=55) < job["wait"] <= timedelta(minutes=1)


async def test_the_team_hears_of_a_routine_that_does_not_get_going(database: Database) -> None:
    async def look() -> bool:
        raise Unavailable("Prom: 401 Not authenticated")

    routine = Routine(look, timedelta(minutes=1), title="замовлення з Prom")
    works = {"notify": Work(nothing, 1)}
    queue = Queue(database, Signals(database.url), works, {"r": routine})
    await queue.plan_routines()
    told = []
    for _ in range(9):
        await hurry(database)
        await queue.run_next(frozenset({"r"}))
        told.append([job["payload"] for job in await jobs(database) if job["kind"] == "notify"])
    # Five failures take six minutes, and after the sixth it is more than twenty.
    assert [len(notices) for notices in told] == [0, 0, 0, 0, 0, 1, 1, 1, 1]
    (notice,) = told[-1]
    assert notice["title"] == "Уже понад чверть години не працює: замовлення з Prom"
    assert notice["details"]["error"] == "Prom: 401 Not authenticated"


async def test_once_a_service_is_back_nothing_sits_out_its_pause(database: Database) -> None:
    """After a day without Odoo a chat would otherwise wait three hours more for an operator."""
    is_down = True

    async def look() -> bool:
        if is_down:
            raise Unavailable("Odoo: ConnectError")
        return False

    routine = Routine(look, timedelta(minutes=5), longest_pause=timedelta(minutes=1))
    works = {
        "long": Work(failing(Unavailable("Odoo: ConnectError", retry_after=3600)), 40),
        "short": Work(failing(Unavailable("429")), 40),
    }
    queue = Queue(database, Signals(database.url), works, {"r": routine})
    await add(database, "long", "x")
    await add(database, "short", "y")
    await queue.plan_routines()
    async with database.transaction() as tx:
        await tx.connection.execute("UPDATE jobs SET attempts = 9 WHERE kind IN ('long', 'r')")
        await tx.connection.execute("UPDATE jobs SET attempts = 1 WHERE kind = 'short'")
    while await queue.run_next(queue.kinds):
        pass
    waits = {job["kind"]: job["wait"] for job in await jobs(database)}
    assert waits["long"] > timedelta(minutes=50)
    assert timedelta(seconds=50) < waits["r"] <= timedelta(minutes=1)
    is_down = False
    async with database.transaction() as tx:
        await tx.connection.execute("UPDATE jobs SET run_at = now() WHERE kind = 'r'")
    await queue.run_next(frozenset({"r"}))
    waits = {job["kind"]: job["wait"] for job in await jobs(database)}
    assert waits["long"] <= timedelta(0)
    assert waits["short"] > timedelta(seconds=5), "a service may have asked for this pause"


async def test_workers_do_everything_and_stop_cleanly(database: Database) -> None:
    done: list[str] = []
    at_once = most_at_once = 0

    async def work(job: Job) -> None:
        nonlocal at_once, most_at_once
        at_once += 1
        most_at_once = max(most_at_once, at_once)
        await asyncio.sleep(0.01)
        at_once -= 1
        done.append(job.lane)
        if len(done) == 20:
            all_done.set()

    all_done = asyncio.Event()
    signals = Signals(database.url)
    queue = Queue(database, signals, {"a": Work(work, 1), "b": Work(work, 1)}, {})
    stop = asyncio.Event()
    async with asyncio.timeout(20), asyncio.TaskGroup() as group:
        listener = group.create_task(signals.run())
        served = group.create_task(queue.serve([Crew(3, KINDS), Crew(1, frozenset({"b"}))], stop))
        for number in range(20):
            await add(database, "ab"[number % 2], f"lane-{number}")
        await all_done.wait()
        stop.set()
        await served
        listener.cancel()
    assert sorted(done) == sorted(f"lane-{number}" for number in range(20))
    assert 2 <= most_at_once <= 4
    assert await jobs(database) == []


async def test_a_worker_that_is_stopped_gives_its_job_back(database: Database) -> None:
    started = asyncio.Event()

    async def long(job: Job) -> None:
        started.set()
        await asyncio.sleep(60)

    await add(database)
    worker = asyncio.create_task(make_queue(database, Work(long, 3)).run_next(KINDS))
    await started.wait()
    worker.cancel()
    with pytest.raises(asyncio.CancelledError):
        await worker
    (job,) = await jobs(database)
    assert (job["state"], job["error"]) == ("queued", "the worker was stopped")
    assert job["wait"] <= timedelta(0)


async def test_no_job_is_left_without_a_crew(database: Database) -> None:
    queue = make_queue(database, Work(nothing, 1))
    with pytest.raises(ValueError, match=r"no crew does these jobs: \['notify'\]"):
        await queue.serve([Crew(1, KINDS)], asyncio.Event())
    with pytest.raises(ValueError, match="a work and a routine at once"):
        Queue(
            database, Signals(database.url), {"a": Work(nothing, 1)},
            {"a": Routine(lambda: asyncio.sleep(0, False), timedelta(1))},
        )  # fmt: skip
