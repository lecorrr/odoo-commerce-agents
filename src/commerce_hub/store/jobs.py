"""The queue: work that is asked for in one transaction and done after it."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from psycopg import errors
from psycopg.types.json import Jsonb

from commerce_hub.store.connection import Connection

NOW = timedelta(0)
# A customer waits for these. One who keeps writing while the model is down has to come to the last
# attempt as well, because only after it a person is called.
_ATTEMPTS_ADD_UP = frozenset({"turn"})


@dataclass(frozen=True, slots=True)
class Job:
    id: int
    kind: str
    lane: str
    key: str | None
    payload: dict[str, Any]
    attempts: int  # this one included
    created_at: datetime
    locked_until: datetime  # tells this run from an earlier one, whose worker was too slow


class Jobs:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def add(
        self,
        kind: str,
        lane: str,
        payload: dict[str, Any] | None = None,
        *,
        key: str | None = None,
        delay: timedelta = NOW,
        no_later_than: timedelta | None = None,
    ) -> None:
        """Queue a job. When one with this key waits already, it is put off instead, but not beyond
        no_later_than from the moment it was first asked for. If it waits after a failure, it is
        tried now, and most kinds get all their attempts again: each request brings something new.
        """
        await self._connection.execute(
            """
            INSERT INTO jobs (kind, lane, key, payload, run_at)
            VALUES (%(kind)s, %(lane)s, %(key)s, %(payload)s, now() + %(delay)s)
            ON CONFLICT (key) WHERE state = 'queued' DO UPDATE SET
                payload = excluded.payload,
                attempts = CASE WHEN %(add_up)s THEN jobs.attempts ELSE 0 END,
                run_at = least(excluded.run_at, jobs.created_at + %(limit)s)
            """,
            {
                "kind": kind,
                "lane": lane,
                "key": key,
                "payload": Jsonb(payload or {}),
                "delay": delay,
                "limit": no_later_than or delay,
                "add_up": kind in _ATTEMPTS_ADD_UP,
            },
        )
        await self._connection.execute("SELECT pg_notify('hub', 'job')")

    async def add_if_absent(self, kind: str, *, key: str, delay: timedelta = NOW) -> None:
        """For work that repeats: nothing happens when it is queued or running."""
        await self._connection.execute(
            """
            INSERT INTO jobs (kind, lane, key, run_at)
            SELECT %(kind)s, %(key)s, %(key)s, now() + %(delay)s
            WHERE NOT EXISTS (SELECT 1 FROM jobs WHERE key = %(key)s AND state = 'running')
            ON CONFLICT (key) WHERE state = 'queued' DO NOTHING
            """,
            {"kind": kind, "key": key, "delay": delay},
        )

    async def wait_at_most(self, key: str, longest: timedelta) -> None:
        await self._connection.execute(
            "UPDATE jobs SET run_at = least(run_at, now() + %s)"
            " WHERE key = %s AND state = 'queued'",
            (longest, key),
        )

    async def is_queued(self, key: str) -> bool:
        cursor = await self._connection.execute(
            "SELECT 1 FROM jobs WHERE key = %s AND state = 'queued'", (key,)
        )
        return await cursor.fetchone() is not None

    async def is_asked_for(self, key: str) -> bool:
        """It is queued or running, and has not failed for good."""
        cursor = await self._connection.execute(
            "SELECT 1 FROM jobs WHERE key = %s AND state <> 'failed'", (key,)
        )
        return await cursor.fetchone() is not None

    async def claim(self, leases: Mapping[str, timedelta]) -> Job | None:
        """Take the job that is due the longest and is the first in its lane, of the kinds that are
        named here. Each kind has its own lease: after it another worker may have the job.
        """
        try:
            async with self._connection.transaction():
                cursor = await self._connection.execute(
                    """
                    UPDATE jobs SET
                        state = 'running', attempts = attempts + 1,
                        locked_until = now()
                            + (%(leases)s::interval[])[array_position(%(kinds)s::text[], kind)]
                    WHERE id = (
                        SELECT id FROM jobs AS candidate
                        WHERE state = 'queued' AND run_at <= now() AND kind = ANY(%(kinds)s)
                            AND NOT EXISTS (
                                SELECT 1 FROM jobs AS other
                                WHERE other.lane = candidate.lane AND (
                                    other.state = 'running'
                                    OR (other.state = 'queued' AND other.id < candidate.id)
                                )
                            )
                        ORDER BY run_at, id
                        LIMIT 1
                        FOR UPDATE SKIP LOCKED
                    )
                    RETURNING id, kind, lane, key, payload, attempts, created_at, locked_until
                    """,
                    {"kinds": list(leases), "leases": list(leases.values())},
                )
                row = await cursor.fetchone()
        except errors.UniqueViolation:
            # Another worker started a job of the same lane at the same moment.
            return None
        return Job(**row) if row else None

    async def finish(self, job: Job) -> bool:
        """False when the lease ran out and somebody else has the job now."""
        cursor = await self._connection.execute(
            "DELETE FROM jobs WHERE id = %s AND state = 'running' AND locked_until = %s",
            (job.id, job.locked_until),
        )
        return cursor.rowcount == 1

    async def retry(self, job: Job, delay: timedelta, error: str) -> None:
        """Put the job back. If the same work was asked for again meanwhile, that request stays."""
        try:
            async with self._connection.transaction():
                await self._connection.execute(
                    "UPDATE jobs SET state = 'queued', locked_until = NULL, run_at = now() + %s,"
                    " error = %s WHERE id = %s AND state = 'running' AND locked_until = %s",
                    (delay, error, job.id, job.locked_until),
                )
        except errors.UniqueViolation:
            await self.finish(job)
            if job.kind in _ATTEMPTS_ADD_UP:
                await self._connection.execute(
                    "UPDATE jobs SET attempts = greatest(attempts, %s)"
                    " WHERE key = %s AND state = 'queued'",
                    (job.attempts, job.key),
                )

    async def wait_no_longer(self) -> None:
        """Something works again, so what waits after a failure is tried now. Waits of less than a
        minute are left alone: a service may have asked for them.
        """
        await self._connection.execute(
            """
            UPDATE jobs SET run_at = now() WHERE id IN (
                SELECT id FROM jobs
                WHERE state = 'queued' AND attempts > 0 AND run_at > now() + interval '1 minute'
                FOR UPDATE SKIP LOCKED
            )
            """
        )
        await self._connection.execute("SELECT pg_notify('hub', 'job')")

    async def fail(self, job: Job, error: str) -> bool:
        """False when somebody else has the job now."""
        cursor = await self._connection.execute(
            "UPDATE jobs SET state = 'failed', locked_until = NULL, error = %s"
            " WHERE id = %s AND state = 'running' AND locked_until = %s",
            (error, job.id, job.locked_until),
        )
        return cursor.rowcount == 1

    async def take_back_abandoned(self, lease: timedelta) -> list[Job]:
        """Jobs whose worker died. They count as an attempt that failed. The one who asks has them
        for as long as the lease says, so two workers never rescue the same job.
        """
        cursor = await self._connection.execute(
            """
            UPDATE jobs SET locked_until = now() + %s WHERE id IN (
                SELECT id FROM jobs WHERE state = 'running' AND locked_until < now()
                FOR UPDATE SKIP LOCKED
            )
            RETURNING id, kind, lane, key, payload, attempts, created_at, locked_until
            """,
            (lease,),
        )
        return [Job(**row) for row in await cursor.fetchall()]

    async def failed(self, limit: int = 100) -> list[dict[str, Any]]:
        cursor = await self._connection.execute(
            "SELECT id, kind, payload, attempts, error, created_at FROM jobs"
            " WHERE state = 'failed' ORDER BY id DESC LIMIT %s",
            (limit,),
        )
        return await cursor.fetchall()

    async def run_again(self, job_id: int) -> bool:
        """False when there is no such failed job."""
        try:
            async with self._connection.transaction():
                cursor = await self._connection.execute(
                    "UPDATE jobs SET state = 'queued', attempts = 0, run_at = now()"
                    " WHERE id = %s AND state = 'failed'",
                    (job_id,),
                )
        except errors.UniqueViolation:
            # The same work was asked for again meanwhile and waits already.
            cursor = await self._connection.execute("DELETE FROM jobs WHERE id = %s", (job_id,))
        await self._connection.execute("SELECT pg_notify('hub', 'job')")
        return cursor.rowcount == 1

    async def forget_failed_before(self, moment: datetime) -> int:
        cursor = await self._connection.execute(
            "DELETE FROM jobs WHERE state = 'failed' AND created_at < %s", (moment,)
        )
        return cursor.rowcount
