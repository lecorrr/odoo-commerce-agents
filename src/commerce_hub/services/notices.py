"""Word to the shop's people, through n8n, when something needs them."""

from datetime import timedelta
from typing import Any

from commerce_hub.ports import TeamNotifier
from commerce_hub.store.database import Transaction
from commerce_hub.store.jobs import Job

# A hundred jobs that fail for one reason are one problem, and it is told once in this time.
ONE_NOTICE_PER = timedelta(minutes=30)


async def tell_team(
    tx: Transaction,
    kind: str,
    title: str,
    details: dict[str, Any],
    *,
    at_most_every: timedelta | None = None,
) -> None:
    """Queue a notice. With at_most_every, the same kind of news is told once in that time."""
    payload = {"kind": kind, "title": title, "details": details}
    if at_most_every is None:
        await tx.jobs.add("notify", "notify", payload)
    elif await tx.cursors.pass_once(_key(kind), at_most_every):
        await tx.jobs.add("notify", "notify", payload, key=_key(kind))


async def tell_again_next_time(tx: Transaction, kind: str) -> None:
    """The trouble is over. When it comes back, that is news."""
    await tx.cursors.forget(_key(kind))


def _key(kind: str) -> str:
    return f"notify:{kind}"


class Notices:
    def __init__(self, notifier: TeamNotifier) -> None:
        self._notifier = notifier

    async def run(self, job: Job) -> None:
        notice = job.payload
        await self._notifier.notify(notice["kind"], notice["title"], notice["details"])
