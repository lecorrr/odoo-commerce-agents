"""What n8n may ask the hub for. It chooses the moment, the words are always ours."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from commerce_hub.contracts import Frozen, Parcel
from commerce_hub.core import letters
from commerce_hub.core.desk import reply_until
from commerce_hub.core.prompt import Shop
from commerce_hub.services.desk import Desk, Now
from commerce_hub.store.database import Database

_SOURCE = "automation"


class Reminder(Frozen):
    kind: Literal["parcel_waits"]
    conversation: UUID
    order: str = Field(min_length=1, max_length=64)
    parcel: Parcel


class ReviewRequest(Frozen):
    kind: Literal["review"]
    conversation: UUID
    order: str = Field(min_length=1, max_length=64)


class Automation:
    def __init__(self, database: Database, desk: Desk, shop: Shop, now: Now) -> None:
        self._database = database
        self._desk = desk
        self._shop = shop
        self._now = now

    async def notify(self, notice: Reminder | ReviewRequest) -> bool:
        """False when the customer cannot be written to, so that a person can call instead."""
        async with self._database.transaction() as tx:
            chat = await tx.conversations.lock(notice.conversation)
            if chat is None:
                return False
            until = reply_until(chat.channel, chat.last_customer_at, by_person=False)
            if until and until < self._now():
                return False
            # A workflow that is run again does not write to the customer again.
            if await tx.messages.is_new_event(_SOURCE, f"{notice.kind}:{notice.order}"):
                text = (
                    letters.reminder(notice.order, notice.parcel)
                    if isinstance(notice, Reminder)
                    else letters.review_request(
                        notice.order, self._shop.reviews_url or self._shop.url
                    )
                )
                await self._desk.say(tx, chat, text)
        return True

    async def digest(self, since: datetime, until: datetime) -> dict[str, Any]:
        async with self._database.transaction() as tx:
            conversations = await tx.statistics.new_conversations(since, until)
            outcomes, cost_usd = await tx.statistics.outcomes(since, until)
            snapshot = await tx.statistics.snapshot(since)
        return {
            "conversations": conversations,
            "answers": outcomes,
            "cost_usd": round(cost_usd, 2),
            "waiting_now": snapshot.conversations.get("waiting", 0),
            "failed_jobs": snapshot.jobs_failed,
        }
