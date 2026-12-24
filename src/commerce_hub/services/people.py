"""How the shop's people learn about conversations: a copy in Odoo, or a request to call."""

from uuid import UUID

from commerce_hub.contracts import Handler
from commerce_hub.core.desk import DeskEvent, reply_until
from commerce_hub.ports import Callbacks, Inbox
from commerce_hub.services.desk import Desk
from commerce_hub.store.database import Database
from commerce_hub.store.jobs import Job

_MESSAGES_AT_ONCE = 200  # the limit of Odoo's method
_MESSAGES_FOR_A_CALL = 30


class Mirror:
    def __init__(self, database: Database, inbox: Inbox) -> None:
        self._database = database
        self._inbox = inbox

    async def run(self, job: Job) -> None:
        conversation_id = UUID(job.payload["conversation"])
        while True:
            async with self._database.transaction() as tx:
                news = await tx.conversations.unmirrored(conversation_id, _MESSAGES_AT_ONCE)
            if news is None:
                return
            chat = news.conversation
            until = reply_until(chat.channel, chat.last_customer_at, by_person=True)
            await self._inbox.mirror(chat, [message for message, _ in news.messages], until)
            async with self._database.transaction() as tx:
                await tx.conversations.mark_mirrored(news)


class Contact:
    """For a back office without an inbox. A person finds the request there and calls."""

    def __init__(self, database: Database, desk: Desk, callbacks: Callbacks) -> None:
        self._database = database
        self._desk = desk
        self._callbacks = callbacks

    async def run(self, job: Job) -> None:
        conversation_id = UUID(job.payload["conversation"])
        async with self._database.transaction() as tx:
            chat = await tx.conversations.get(conversation_id)
            if chat is None:
                return
            messages = await tx.messages.since(
                chat.id, chat.episode_started_at, _MESSAGES_FOR_A_CALL
            )
        await self._callbacks.ask_to_contact(chat, messages)
        async with self._database.transaction() as tx:
            # Nobody will answer in the chat itself, so the assistant goes on, and first with what
            # was asked meanwhile.
            if locked := await tx.conversations.lock(conversation_id):
                chat = await self._desk.move(tx, locked, DeskEvent.GIVEN_BACK)
                if chat.handler is Handler.ASSISTANT and chat.has_unanswered:
                    await self._desk.ask_assistant(tx, chat)
