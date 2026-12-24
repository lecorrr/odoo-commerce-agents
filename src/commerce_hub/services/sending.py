"""Messages on their way to the customer."""

import logging
from collections.abc import Mapping
from uuid import UUID

from commerce_hub.contracts import Channel, Conversation, Message
from commerce_hub.core.desk import reply_until
from commerce_hub.errors import Refused
from commerce_hub.ports import ChannelSender
from commerce_hub.services.desk import Desk, Now
from commerce_hub.services.notices import ONE_NOTICE_PER, tell_team
from commerce_hub.store.database import Database
from commerce_hub.store.jobs import Job

log = logging.getLogger(__name__)
_AT_ONCE = 20
_LONGEST_REASON = 200  # what Odoo shows beside the message


class Sending:
    def __init__(
        self, database: Database, desk: Desk, senders: Mapping[Channel, ChannelSender], now: Now
    ) -> None:
        self._database = database
        self._desk = desk
        self._senders = senders
        self._now = now

    async def run(self, job: Job) -> None:
        """Send what waits, in the order in which it was written.

        A message is marked after it has left. When the answer of the messenger gets lost, the
        customer may see it twice. The other order would lose messages instead.
        """
        conversation_id = UUID(job.payload["conversation"])
        for _ in range(_AT_ONCE):
            waiting = await self._next(conversation_id)
            if waiting is None:
                return
            chat, message = waiting
            sender = self._senders.get(chat.channel)
            if sender is None:
                await self._settle(chat, message, f"the channel {chat.channel} is not connected")
                continue
            try:
                await sender.send(chat.chat_id, message, is_late=self._is_late(chat))
            except Refused as error:
                log.info("message %s was refused: %s", message.id, error)
                await self._settle(chat, message, str(error))
            else:
                await self._settle(chat, message, None)
        await self._queue_again(conversation_id)

    async def give_up(self, job: Job, error: str) -> None:
        """The message is marked, so that a person sees it did not arrive. Later ones may."""
        conversation_id = UUID(job.payload["conversation"])
        waiting = await self._next(conversation_id)
        if waiting is None:
            return
        chat, message = waiting
        await self._settle(chat, message, error)
        await self._queue_again(conversation_id)
        async with self._database.transaction() as tx:
            await tell_team(
                tx,
                f"not_sent:{chat.channel}",
                "Повідомлення не доходять до клієнтів",
                {"channel": chat.channel.value, "error": error},
                at_most_every=ONE_NOTICE_PER,
            )

    def _is_late(self, chat: Conversation) -> bool:
        until = reply_until(chat.channel, chat.last_customer_at, by_person=False)
        return until is not None and until < self._now()

    async def _next(self, conversation_id: UUID) -> tuple[Conversation, Message] | None:
        async with self._database.transaction() as tx:
            chat = await tx.conversations.get(conversation_id)
            message = await tx.messages.next_to_send(conversation_id)
        return (chat, message) if chat and message else None

    async def _settle(self, chat: Conversation, message: Message, problem: str | None) -> None:
        async with self._database.transaction() as tx:
            if problem is None:
                await tx.messages.mark_sent(message)
            else:
                await tx.messages.mark_failed(message, problem[:_LONGEST_REASON])
            await self._desk.mirror(tx, chat)

    async def _queue_again(self, conversation_id: UUID) -> None:
        async with self._database.transaction() as tx:
            key = f"send:{conversation_id}"
            await tx.jobs.add("send", key, {"conversation": str(conversation_id)}, key=key)
