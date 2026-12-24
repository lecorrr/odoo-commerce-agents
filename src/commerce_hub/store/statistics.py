"""Numbers for monitoring, all from the tables, so that any process can report them."""

from dataclasses import dataclass
from datetime import datetime

from commerce_hub.store.connection import Connection


@dataclass(frozen=True, slots=True)
class Snapshot:
    jobs_queued: int
    jobs_running: int
    jobs_failed: int
    oldest_due_job_seconds: float
    conversations: dict[str, int]  # by who answers
    messages_failed: int
    longest_wait_seconds: float  # of a customer who was promised a person
    turns: dict[str, int]  # since the moment asked for, by outcome
    turn_seconds_median: float
    turn_seconds_p95: float
    cost_usd: float


class Statistics:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def new_conversations(self, since: datetime, until: datetime) -> dict[str, int]:
        """Of these times, by channel. A conversation counts when its episode began then."""
        cursor = await self._connection.execute(
            "SELECT channel, count(*) AS number FROM conversations"
            " WHERE episode_started_at >= %s AND episode_started_at < %s"
            " AND last_customer_seq IS NOT NULL GROUP BY channel",
            (since, until),
        )
        return {row["channel"]: row["number"] for row in await cursor.fetchall()}

    async def outcomes(self, since: datetime, until: datetime) -> tuple[dict[str, int], float]:
        """Answers of the assistant by what became of them, and what they cost in USD."""
        cursor = await self._connection.execute(
            "SELECT outcome, count(*) AS number, sum(cost_usd) AS cost FROM turns"
            " WHERE created_at >= %s AND created_at < %s GROUP BY outcome",
            (since, until),
        )
        rows = await cursor.fetchall()
        return (
            {row["outcome"]: row["number"] for row in rows},
            float(sum(row["cost"] for row in rows)),
        )

    async def snapshot(self, since: datetime) -> Snapshot:
        cursor = await self._connection.execute(
            """
            SELECT
                count(*) FILTER (WHERE state = 'queued') AS jobs_queued,
                count(*) FILTER (WHERE state = 'running') AS jobs_running,
                count(*) FILTER (WHERE state = 'failed') AS jobs_failed,
                coalesce(extract(epoch FROM now() - min(run_at)
                    FILTER (WHERE state = 'queued' AND run_at <= now())), 0) AS oldest_due,
                (SELECT count(*) FROM messages
                    WHERE delivery = 'failed' AND created_at >= %(since)s) AS messages_failed,
                (SELECT coalesce(extract(epoch FROM now() - min(handoff_at)), 0)
                    FROM conversations WHERE handler = 'waiting') AS longest_wait
            FROM jobs
            """,
            {"since": since},
        )
        counts = await cursor.fetchone() or {}
        cursor = await self._connection.execute(
            "SELECT handler, count(*) AS number FROM conversations GROUP BY handler"
        )
        handlers = {row["handler"]: row["number"] for row in await cursor.fetchall()}
        cursor = await self._connection.execute(
            "SELECT outcome, count(*) AS number FROM turns WHERE created_at >= %s GROUP BY outcome",
            (since,),
        )
        outcomes = {row["outcome"]: row["number"] for row in await cursor.fetchall()}
        cursor = await self._connection.execute(
            """
            SELECT
                coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms), 0) AS half,
                coalesce(percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms), 0) AS p95,
                coalesce(sum(cost_usd), 0) AS cost
            FROM turns WHERE created_at >= %s
            """,
            (since,),
        )
        turns = await cursor.fetchone() or {}
        return Snapshot(
            jobs_queued=counts["jobs_queued"],
            jobs_running=counts["jobs_running"],
            jobs_failed=counts["jobs_failed"],
            oldest_due_job_seconds=float(counts["oldest_due"]),
            conversations=handlers,
            messages_failed=counts["messages_failed"],
            longest_wait_seconds=float(counts["longest_wait"]),
            turns=outcomes,
            turn_seconds_median=float(turns["half"]) / 1000,
            turn_seconds_p95=float(turns["p95"]) / 1000,
            cost_usd=float(turns["cost"]),
        )
