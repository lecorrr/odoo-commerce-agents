"""Runs the jobs: who does what, how long it may take, and what happens when it does not work."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from commerce_hub.core import backoff
from commerce_hub.errors import HubError, Unavailable
from commerce_hub.services.notices import ONE_NOTICE_PER, tell_again_next_time, tell_team
from commerce_hub.store.database import Database
from commerce_hub.store.jobs import Job
from commerce_hub.store.signals import Signals, wait_for

log = logging.getLogger(__name__)
_LOOK_AGAIN_AFTER = 0.5
# Time for the worker to write down the end of a job after the job itself ran out of time.
_MARGIN = timedelta(seconds=30)
_LONGEST_ERROR = 1000
# A routine gets over a restart of a service by itself. Beyond this the team hears of it.
_TROUBLE_AFTER = timedelta(minutes=15)
_REMIND_AFTER = timedelta(hours=12)
_ABOUT = ("conversation", "marketplace", "id", "order", "action", "tracking")


def about(payload: Mapping[str, Any]) -> dict[str, Any]:
    """What a job is about, for whoever has to look into it.

    The rest may hold what a customer wrote, and that belongs neither in a notice nor in a terminal.
    """
    return {name: payload[name] for name in _ABOUT if name in payload}


@dataclass(frozen=True, slots=True)
class Work:
    """Something that is asked for and done once."""

    run: Callable[[Job], Awaitable[None]]
    attempts: int
    timeout: timedelta = timedelta(seconds=60)
    # Takes over what the job was meant to do, and tells the team. Without it a failed job stays in
    # the table, where a person finds it and can run it again.
    give_up: Callable[[Job, str], Awaitable[None]] | None = None
    # For the notice about such a job: what it was, and whether every one of them matters or many
    # together are one problem.
    title: str = ""
    tell_each: bool = False


@dataclass(frozen=True, slots=True)
class Routine:
    """Something that comes back for ever. It returns True when there is more to do at once."""

    run: Callable[[], Awaitable[bool]]
    every: timedelta
    timeout: timedelta = timedelta(seconds=120)
    # Between failures. A quarter of an hour is kind to a marketplace that refuses our password.
    longest_pause: timedelta = timedelta(minutes=15)
    title: str = ""  # for the notice that it does not work


@dataclass(frozen=True, slots=True)
class Crew:
    """Workers for some kinds of jobs, so that slow ones never keep quick ones waiting."""

    size: int
    kinds: frozenset[str]


class Queue:
    def __init__(
        self,
        database: Database,
        signals: Signals,
        works: Mapping[str, Work],
        routines: Mapping[str, Routine],
    ) -> None:
        if both := works.keys() & routines.keys():
            raise ValueError(f"these are a work and a routine at once: {sorted(both)}")
        self._database = database
        self._signals = signals
        self._works = works
        self._routines = routines

    @property
    def kinds(self) -> frozenset[str]:
        return frozenset(self._works) | frozenset(self._routines)

    async def plan_routines(self) -> None:
        async with self._database.transaction() as tx:
            for name, routine in self._routines.items():
                await tx.jobs.add_if_absent(name, key=name)
                # It may wait since the pause was longer: the settings have changed.
                await tx.jobs.wait_at_most(name, routine.every)

    async def serve(self, crews: Iterable[Crew], stop: asyncio.Event) -> None:
        """Work until told to stop. Then finish what has begun, and take nothing new."""
        crews = list(crews)
        if forgotten := self.kinds - frozenset().union(*(crew.kinds for crew in crews)):
            raise ValueError(f"no crew does these jobs: {sorted(forgotten)}")
        await self.plan_routines()
        async with asyncio.TaskGroup() as group:
            for crew in crews:
                group.create_task(self._serve_crew(crew, stop))
            group.create_task(self._rescue(stop))

    async def run_next(self, kinds: frozenset[str]) -> bool:
        """Do the job that is due the longest. False when none is."""
        job = await self._claim(kinds)
        if job is None:
            return False
        await self._do(job)
        return True

    async def rescue_abandoned(self) -> None:
        """Jobs of a worker that died. Their time is over, so they count as failed attempts."""
        async with self._database.transaction() as tx:
            abandoned = await tx.jobs.take_back_abandoned(_MARGIN)
        for job in abandoned:
            log.error("job %s (%s) was abandoned by its worker", job.id, job.kind)
            await self._after_failure(job, Unavailable("the worker stopped in the middle"))

    async def _serve_crew(self, crew: Crew, stop: asyncio.Event) -> None:
        places = asyncio.Semaphore(crew.size)

        async def do(job: Job) -> None:
            try:
                await self._do(job)
            finally:
                places.release()

        async with asyncio.TaskGroup() as group, self._signals.expect("job") as news:
            while not stop.is_set():
                await places.acquire()
                job = await self._claim(crew.kinds)
                if job:
                    group.create_task(do(job), name=f"{job.kind} {job.id}")
                    continue
                places.release()
                await wait_for(news, _LOOK_AGAIN_AFTER)

    async def _rescue(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.rescue_abandoned()
            with suppress(TimeoutError):
                async with asyncio.timeout(30):
                    await stop.wait()

    async def _claim(self, kinds: frozenset[str]) -> Job | None:
        leases = {kind: self._timeout(kind) + _MARGIN for kind in kinds}
        async with self._database.transaction() as tx:
            return await tx.jobs.claim(leases)

    def _timeout(self, kind: str) -> timedelta:
        return (self._works.get(kind) or self._routines[kind]).timeout

    async def _do(self, job: Job) -> None:
        try:
            async with asyncio.timeout(self._timeout(job.kind).total_seconds()):
                if job.kind in self._routines:
                    pause = await self._run_routine(job)
                else:
                    await self._works[job.kind].run(job)
                    pause = None
        except asyncio.CancelledError:
            # This worker is being stopped. Another one can have the job at once.
            await self._retry(job, 0, "the worker was stopped")
            raise
        except TimeoutError:
            await self._after_failure(job, Unavailable("ran out of time"))
        except HubError as error:
            await self._after_failure(job, error)
        except Exception as error:  # a bug in one job must not stop the others
            log.exception("job %s (%s) crashed", job.id, job.kind)
            await self._after_failure(job, Unavailable(f"{type(error).__name__}: {error}"))
        else:
            async with self._database.transaction() as tx:
                if await tx.jobs.finish(job) and pause is not None:
                    await tx.jobs.add_if_absent(job.kind, key=job.kind, delay=pause)
                    if job.attempts > 1:
                        log.info("%s works again", job.kind)
                        await tx.jobs.wait_no_longer()
                        await tell_again_next_time(tx, f"routine_failed:{job.kind}")

    async def _run_routine(self, job: Job) -> timedelta:
        routine = self._routines[job.kind]
        return timedelta(0) if await routine.run() else routine.every

    async def _after_failure(self, job: Job, error: HubError) -> None:
        text = str(error)[:_LONGEST_ERROR] or type(error).__name__
        retry_after = error.retry_after if isinstance(error, Unavailable) else None
        pause = backoff.delay(job.attempts, retry_after)
        log.warning("job %s (%s), attempt %s: %s", job.id, job.kind, job.attempts, text)
        if job.kind in self._routines:
            await self._try_routine_again(job, pause, retry_after or 0, text)
        elif isinstance(error, Unavailable) and job.attempts < self._works[job.kind].attempts:
            await self._retry(job, pause, text)
        else:
            await self._give_up(job, text)

    async def _retry(self, job: Job, pause: float, error: str) -> None:
        async with self._database.transaction() as tx:
            await tx.jobs.retry(job, timedelta(seconds=pause), error)

    async def _try_routine_again(
        self, job: Job, pause: float, asked_for: float, error: str
    ) -> None:
        """It is never given up: the shop would stop getting orders and nobody would notice."""
        routine = self._routines[job.kind]
        longest = routine.longest_pause.total_seconds()
        async with self._database.transaction() as tx:
            wait = timedelta(seconds=min(pause, max(asked_for, longest)))
            await tx.jobs.retry(job, wait, error)
            if backoff.trouble_lasts(job.attempts, longest) >= _TROUBLE_AFTER.total_seconds():
                await tell_team(
                    tx,
                    f"routine_failed:{job.kind}",
                    f"Уже понад чверть години не працює: {routine.title or job.kind}",
                    {"error": error},
                    at_most_every=_REMIND_AFTER,
                )

    async def _give_up(self, job: Job, error: str) -> None:
        work = self._works[job.kind]
        if work.give_up:
            try:
                await work.give_up(job, error)
            except Exception:  # the job stays in the table then, for a person
                log.exception("giving up job %s (%s) crashed", job.id, job.kind)
            else:
                async with self._database.transaction() as tx:
                    await tx.jobs.finish(job)
                return
        async with self._database.transaction() as tx:
            # A notice about a notice would follow for ever.
            if await tx.jobs.fail(job, error) and job.kind != "notify":
                await tell_team(
                    tx,
                    f"job_failed:{job.kind}",
                    f"Не вдалося: {work.title or job.kind}",
                    {
                        **about(job.payload),
                        "job": job.id,
                        "error": error,
                        "attempts": job.attempts,
                    },
                    at_most_every=None if work.tell_each else ONE_NOTICE_PER,
                )
