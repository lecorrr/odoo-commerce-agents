"""What a customer sent becomes a message, and at most one job to answer it.

All of it is one transaction. A messenger that gets no 200 sends the event again, and an event that
was stored is never stored twice, so nothing is lost and nothing is answered twice.
"""

from datetime import timedelta
from uuid import UUID

from commerce_hub.contracts import (
    AnsweredElsewhere,
    Author,
    Conversation,
    Delivery,
    Handler,
    HandoffReason,
    Incoming,
)
from commerce_hub.core import consent, letters
from commerce_hub.core.desk import DeskEvent
from commerce_hub.core.plaintext import cleaned
from commerce_hub.services.desk import Desk, Now
from commerce_hub.store.database import Database, Transaction
from commerce_hub.store.orders import StoredProposal

LONGEST_MESSAGE = 4096  # what Odoo and the table of messages take
_LONGEST_NAME = 120
_OFFER_LASTS = timedelta(hours=24)
_MINUTE = timedelta(minutes=1)
_LOOK_BACK_FOR_ECHO = 20  # messages
_MARKS = {
    "photo": "[фото]",
    "voice": "[голосове повідомлення]",
    "video": "[відео]",
    "file": "[файл]",
    "other": "[вкладення]",
}


class Intake:
    def __init__(
        self, database: Database, desk: Desk, now: Now, *, messages_per_minute: int = 20
    ) -> None:
        self._database = database
        self._desk = desk
        self._now = now
        self._messages_per_minute = messages_per_minute

    async def receive(self, incoming: Incoming) -> None:
        async with self._database.transaction() as tx:
            if not await tx.messages.is_new_event(incoming.channel, incoming.event_id):
                return
            chat = await tx.conversations.open_for(
                incoming.channel,
                incoming.chat_id,
                cleaned(incoming.customer_name or "", _LONGEST_NAME) or None,
                self._now(),
            )
            before = await tx.messages.from_customer_since(chat.id, self._now() - _MINUTE)
            if before > self._messages_per_minute:
                return
            text = _words(incoming)
            earlier = chat
            if text:
                chat = await self._desk.customer_writes(tx, chat, text, incoming.sent_at)
            if before == self._messages_per_minute:
                await self._desk.say(tx, chat, letters.too_many_messages())
            elif chat.handler is Handler.ASSISTANT:
                action = incoming.action or await self._plain_yes(tx, earlier, text)
                if await self._act(tx, chat, action):
                    await tx.conversations.wants_no_answer(earlier)
                elif text:
                    await self._desk.ask_assistant(tx, chat)
            elif chat.handler is Handler.WAITING and await self._desk.note_phone(tx, chat, text):
                await tx.conversations.wants_no_answer(earlier)

    async def answered_elsewhere(self, answer: AnsweredElsewhere) -> None:
        """A person wrote from the messenger's own inbox, so the assistant steps back."""
        async with self._database.transaction() as tx:
            if not await tx.messages.is_new_event(answer.channel, answer.event_id):
                return
            chat = await tx.conversations.open_for(
                answer.channel, answer.chat_id, None, self._now()
            )
            text = cleaned(answer.text, LONGEST_MESSAGE)
            if await self._is_our_own(tx, chat, text):
                return
            chat = await self._desk.move(tx, chat, DeskEvent.TAKEN_OVER)
            await tx.conversations.mark_answered(chat, chat.last_customer_seq or 0)
            if text:
                await tx.messages.add(
                    chat.id, Author.OPERATOR, text, at=self._now(), already_sent=True
                )
            await self._desk.mirror(tx, chat)

    @staticmethod
    async def _is_our_own(tx: Transaction, chat: Conversation, text: str) -> bool:
        """Instagram repeats to us every message of the shop, and does not say which program wrote
        it. What the hub has just said itself is nobody's answer.
        """
        words = text.split()
        said = await tx.messages.last_of_the_shop(chat.id, _LOOK_BACK_FOR_ECHO)
        return any(message.text.split() == words for message in said)

    async def _plain_yes(self, tx: Transaction, chat: Conversation, text: str) -> str:
        """A yes in words means the order only when nothing else can be meant: its summary is the
        last thing that the shop has said, it has arrived, and no question is open.
        """
        if not consent.is_yes(text) or chat.has_unanswered:
            return ""
        last = await tx.messages.last_of_the_shop(chat.id, 1)
        if not last or last[0].delivery is not Delivery.SENT:
            return ""
        return next((b.action for b in last[0].buttons if b.action.startswith("confirm:")), "")

    async def _act(self, tx: Transaction, chat: Conversation, action: str) -> bool:
        """What a button means is decided here, and no model has to be asked. False: no button."""
        name, _, value = action.partition(":")
        match name:
            case "start":
                await self._desk.greet(tx, chat)
            case "confirm":
                await self._confirm(tx, chat, _uuid(value))
            case "change":
                await self._change(tx, chat, _uuid(value))
            case _:
                return False
        return True

    async def _confirm(self, tx: Transaction, chat: Conversation, offer_id: UUID | None) -> None:
        now = self._now()
        if offer_id and await tx.proposals.confirm(
            offer_id, chat.id, since=now - _OFFER_LASTS, at=now
        ):
            await tx.jobs.add("place_order", f"order:{offer_id}", {"proposal": str(offer_id)})
            return
        # A second press of the same button is not a question. Any other old button is.
        if await self._confirmed_order(tx, chat, offer_id) is None:
            await self._desk.say(tx, chat, letters.proposal_outdated())

    async def _change(self, tx: Transaction, chat: Conversation, offer_id: UUID | None) -> None:
        if order := await self._confirmed_order(tx, chat, offer_id):
            # The shop has it already, and a new summary would end in a second parcel.
            number = order.order_number or "яке саме записується"
            summary = f"Клієнт підтвердив замовлення {number}, а потім натиснув «Змінити»."
            await self._desk.hand_over(tx, chat, HandoffReason.ORDER_CHANGE, summary)
            return
        await tx.proposals.withdraw(chat.id)
        await self._desk.say(tx, chat, letters.what_to_change())

    async def _confirmed_order(
        self, tx: Transaction, chat: Conversation, offer_id: UUID | None
    ) -> StoredProposal | None:
        stored = await tx.proposals.get(offer_id) if offer_id else None
        is_theirs = stored is not None and stored.proposal.conversation_id == chat.id
        return stored if stored and is_theirs and stored.is_confirmed else None


def _words(incoming: Incoming) -> str:
    mark = _MARKS[incoming.attachment] if incoming.attachment else ""
    return cleaned(f"{mark} {incoming.text}", LONGEST_MESSAGE)


def _uuid(text: str) -> UUID | None:
    try:
        return UUID(text)
    except ValueError:
        return None
