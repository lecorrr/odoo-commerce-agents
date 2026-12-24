"""Nothing is kept longer than it is needed."""

import logging
from dataclasses import dataclass
from datetime import timedelta

from commerce_hub.services.desk import Now
from commerce_hub.services.onec import ORDERS_GIVEN
from commerce_hub.store.database import Database

log = logging.getLogger(__name__)
_AT_ONCE = 500


@dataclass(frozen=True, slots=True)
class Retention:
    conversations: timedelta = timedelta(days=365)
    traces: timedelta = timedelta(days=90)
    failed_jobs: timedelta = timedelta(days=30)
    events: timedelta = timedelta(days=7)
    exchange_files: timedelta = timedelta(days=7)


class Housekeeping:
    def __init__(self, database: Database, now: Now, retention: Retention) -> None:
        self._database = database
        self._now = now
        self._retention = retention

    async def run(self) -> bool:
        """True when old conversations are left over: they go in portions, not in one long lock."""
        now, keep = self._now(), self._retention
        async with self._database.transaction() as tx:
            forgotten = {
                "conversations": await tx.conversations.forget_older_than(
                    now - keep.conversations, _AT_ONCE
                ),
                "traces": await tx.traces.forget_older_than(now - keep.traces),
                "failed jobs": await tx.jobs.forget_failed_before(now - keep.failed_jobs),
                "events": await tx.messages.forget_events_older_than(now - keep.events),
                "files of 1C": await tx.exchange.forget_older_than(now - keep.exchange_files),
                # Left behind when 1C took the orders and never said that it has them.
                "exchanges of 1C": await tx.cursors.forget_older_than(
                    ORDERS_GIVEN, now - keep.exchange_files
                ),
            }
        if any(forgotten.values()):
            log.info("forgot %s", ", ".join(f"{n} {what}" for what, n in forgotten.items() if n))
        return forgotten["conversations"] == _AT_ONCE
