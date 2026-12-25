"""What happens in a conversation, whoever makes it happen: the customer, the assistant, a person.

Every method works inside a transaction that already holds the lock of the conversation, so what a
person decides and what the assistant wants to say at the same moment come one after the other.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from commerce_hub.contracts import (
    Author,
    Button,
    Conversation,
    Greeting,
    Handler,
    HandoffReason,
)
from commerce_hub.core import desk as rules
from commerce_hub.core import letters, phone
from commerce_hub.core.desk import DeskEvent
from commerce_hub.core.plaintext import split_for
from commerce_hub.core.prompt import Shop
from commerce_hub.store.database import Transaction

type Now = Callable[[], datetime]

# People send one thought in several messages. The answer waits a little for the next one.
_PAUSE = timedelta(seconds=1.5)
_LONGEST_PAUSE = timedelta(seconds=6)
_WAIT_FOR_PHONE = timedelta(minutes=10)
# While the assistant answers, nobody waits for the copy in the back office. One call for a question
# and its answer spares Odoo 40% of its work for each customer.
_COPY_WAITS = timedelta(seconds=10)
_LONGEST_SUMMARY = 2000  # what Odoo takes
_LOOK_BACK_FOR_PHONE = 40  # messages, as many as the assistant sees


class Desk:
    def __init__(
        self, shop: Shop, now: Now, *, answer_minutes: int, people_answer_here: bool
    ) -> None:
        """people_answer_here is False when the back office has no inbox, only a list of customers
        to contact. A person then calls, and the chat stays with the assistant.
        """
        self._shop = shop
        self._now = now
        self._answer_minutes = answer_minutes
        self._people_answer_here = people_answer_here

    async def customer_writes(
        self, tx: Transaction, chat: Conversation, text: str, sent_at: datetime
    ) -> Conversation:
        chat = await self._take_back(tx, chat)
        chat = await self.move(tx, chat, DeskEvent.CUSTOMER_WROTE)
        now = self._now()
        message = await tx.messages.add(chat.id, Author.CUSTOMER, text, at=now)
        chat = await tx.conversations.customer_wrote(chat, message, min(sent_at, now))
        await self.mirror(tx, chat)
        return chat

    async def say(
        self,
        tx: Transaction,
        chat: Conversation,
        text: str,
        *,
        author: Author = Author.ASSISTANT,
        buttons: tuple[Button, ...] = (),
        message_id: UUID | None = None,
    ) -> bool:
        """Queue a message to the customer, in as many parts as the channel needs. False when the
        messenger does not take it any more: it is marked as failed then.
        """
        now = self._now()
        parts = split_for(chat.channel, text)
        until = rules.reply_until(
            chat.channel, chat.last_customer_at, by_person=author is Author.OPERATOR
        )
        is_too_late = until is not None and until < now
        for place, part in enumerate(parts):
            message = await tx.messages.add(
                chat.id,
                author,
                part,
                at=now,
                buttons=buttons if place == len(parts) - 1 else (),
                message_id=message_id if place == 0 else None,
            )
            if is_too_late:
                await tx.messages.mark_failed(message, "the messenger closed the time for replies")
        await tx.jobs.add("send", f"send:{chat.id}", _about(chat), key=f"send:{chat.id}")
        await self.mirror(tx, chat)
        return not is_too_late

    async def greet(self, tx: Transaction, chat: Conversation) -> bool:
        """Tell the customer that a program answers, if they do not know it yet."""
        if chat.greeting is None:
            return False
        text = (
            letters.introduction(self._shop.name)
            if chat.greeting is Greeting.INTRODUCTION
            else letters.back_from_a_person()
        )
        await self.say(tx, chat, text)
        await tx.conversations.mark_greeted(chat)
        return True

    async def ask_assistant(self, tx: Transaction, chat: Conversation) -> None:
        await self.greet(tx, chat)
        await tx.jobs.add(
            "turn",
            f"turn:{chat.id}",
            _about(chat),
            key=f"turn:{chat.id}",
            delay=_PAUSE,
            no_later_than=_LONGEST_PAUSE,
        )

    async def move(
        self,
        tx: Transaction,
        chat: Conversation,
        event: DeskEvent,
        handoff: tuple[HandoffReason, str | None, datetime] | None = None,
    ) -> Conversation:
        """Another one answers from now on, if the event means that."""
        handler = rules.after(event, chat.handler)
        greeting = rules.greeting_after(event, chat.handler, chat.greeting)
        if (handler, greeting) == (chat.handler, chat.greeting):
            return chat
        new_episode_at = self._now() if rules.ends_the_episode(event, chat.handler) else None
        moved = await tx.conversations.move(
            chat, handler, greeting, handoff=handoff, new_episode_at=new_episode_at
        )
        if handler is not Handler.ASSISTANT:
            # Whatever was offered is now a matter between the customer and a person.
            await tx.proposals.withdraw(chat.id)
        await self.mirror(tx, moved)
        return moved

    async def _take_back(self, tx: Transaction, chat: Conversation) -> Conversation:
        """Without an inbox nobody gives a chat back to the assistant, and a customer would write
        into silence once no call is on its way or the person has left.
        """
        if self._people_answer_here:
            return chat
        if chat.handler is Handler.WAITING:
            is_theirs = await tx.jobs.is_asked_for(_contact(chat))
        elif chat.handler is Handler.OPERATOR:
            last_word_at = await tx.messages.last_word_of_a_person(chat.id)
            is_theirs = not rules.person_has_left(chat.channel, last_word_at, self._now())
        else:
            return chat
        return chat if is_theirs else await self.move(tx, chat, DeskEvent.GIVEN_BACK)

    async def hand_over(
        self,
        tx: Transaction,
        chat: Conversation,
        reason: HandoffReason,
        summary: str | None,
        *,
        silently: bool = False,
    ) -> None:
        """silently: the customer was told already, in words that fit better."""
        if rules.after(DeskEvent.HANDED_OVER, chat.handler) is chat.handler:
            return  # a person has it already
        summary = summary[:_LONGEST_SUMMARY] if summary else None
        if not self._people_answer_here:
            chat = await self._with_phone(tx, chat)
        await tx.conversations.mark_answered(chat, chat.last_customer_seq or 0)
        chat = await self.move(tx, chat, DeskEvent.HANDED_OVER, (reason, summary, self._now()))
        known = chat.customer_phone is not None
        if not silently:
            await self.say(
                tx,
                chat,
                letters.handed_over(reason, self._answer_minutes)
                if self._people_answer_here
                else letters.will_be_contacted(phone_known=known),
            )
        if self._people_answer_here:
            return
        await self._ask_to_contact(tx, chat, timedelta(0) if known else _WAIT_FOR_PHONE)

    async def note_phone(self, tx: Transaction, chat: Conversation, text: str) -> bool:
        """The customer was asked for a number, because a person will call. False when there is none
        in the text.
        """
        if self._people_answer_here or not (numbers := phone.find_all(text)):
            return False
        await tx.conversations.remember_phone(chat, numbers[0])
        await self.say(tx, chat, letters.will_be_contacted(phone_known=True))
        await self._ask_to_contact(tx, chat, timedelta(0))
        return True

    @staticmethod
    async def _with_phone(tx: Transaction, chat: Conversation) -> Conversation:
        """Nobody likes to be asked for a number that they have written already."""
        if chat.customer_phone:
            return chat
        said = await tx.messages.since(chat.id, chat.episode_started_at, _LOOK_BACK_FOR_PHONE)
        for message in reversed(said):
            if message.author is Author.CUSTOMER and (numbers := phone.find_all(message.text)):
                return await tx.conversations.remember_phone(chat, numbers[0])
        return chat

    async def mirror(self, tx: Transaction, chat: Conversation) -> None:
        """Have the copy in the back office brought up to date."""
        if self._people_answer_here:
            key = f"mirror:{chat.id}"
            delay = _COPY_WAITS if chat.handler is Handler.ASSISTANT else timedelta(0)
            await tx.jobs.add("mirror", key, _about(chat), key=key, delay=delay)

    @staticmethod
    async def _ask_to_contact(tx: Transaction, chat: Conversation, delay: timedelta) -> None:
        key = _contact(chat)
        await tx.jobs.add("contact", key, _about(chat), key=key, delay=delay)


def _about(chat: Conversation) -> dict[str, str]:
    return {"conversation": str(chat.id)}


def _contact(chat: Conversation) -> str:
    """The key of the job that asks a person to call."""
    return f"contact:{chat.id}"
