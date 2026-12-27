"""When the assistant answers, and what becomes of its answer."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from commerce_hub.contracts import (
    Author,
    Channel,
    Conversation,
    Handler,
    HandoffReason,
    Proposal,
)
from commerce_hub.core import letters
from commerce_hub.core.masking import mask
from commerce_hub.errors import HubError, Unavailable
from commerce_hub.ports import ChannelSender
from commerce_hub.services.assistant import Assistant, Outcome, Question, Record, Reply
from commerce_hub.services.desk import Desk, Now
from commerce_hub.services.notices import ONE_NOTICE_PER, tell_team
from commerce_hub.store.database import Database, Transaction
from commerce_hub.store.jobs import Job
from commerce_hub.store.orders import Trace

log = logging.getLogger(__name__)
_HISTORY = 40
_TYPING_LASTS = 4.0  # Telegram shows it for five seconds
# A customer who keeps writing gets an answer to everything at once, but not after this long.
_LONGEST_WAIT = timedelta(seconds=45)


class Turns:
    def __init__(  # each of them is one thing an answer depends on
        self,
        database: Database,
        desk: Desk,
        assistant: Assistant,
        senders: Mapping[Channel, ChannelSender],
        now: Now,
        *,
        time_zone: ZoneInfo,
        daily_budget_usd: Decimal,
        longest_answer: timedelta,
    ) -> None:
        self._database = database
        self._desk = desk
        self._assistant = assistant
        self._senders = senders
        self._now = now
        self._time_zone = time_zone
        self._daily_budget_usd = daily_budget_usd
        self._longest_answer = longest_answer

    async def run(self, job: Job) -> None:
        asked = await self._question(UUID(job.payload["conversation"]))
        if asked is None:
            return
        chat, question = asked
        record = Record()
        started = time.monotonic()
        try:
            async with self._typing(chat), asyncio.timeout(self._longest_answer.total_seconds()):
                outcome = await self._assistant.answer(question, record)
        except (HubError, TimeoutError) as error:
            late = isinstance(error, TimeoutError)
            why = f"no answer within {self._longest_answer}" if late else str(error)
            record.steps.append({"failed": type(error).__name__, "why": mask(why)})
            async with self._database.transaction() as tx:
                await self._trace(tx, chat, "failed", record, started)
            if late:
                raise Unavailable(why) from error
            raise
        async with self._database.transaction() as tx:
            result = await self._settle(tx, question, outcome)
            await self._trace(tx, chat, result, record, started)

    async def give_up(self, job: Job, error: str) -> None:
        """A customer never waits for a program that is broken."""
        async with self._database.transaction() as tx:
            chat = await tx.conversations.lock(UUID(job.payload["conversation"]))
            if not chat or chat.handler is not Handler.ASSISTANT or not chat.has_unanswered:
                return
            summary = "Помічник не відповів через технічну помилку."
            await self._desk.hand_over(tx, chat, HandoffReason.ASSISTANT_FAILED, summary)
            await tell_team(
                tx,
                "assistant_silent",
                "Помічник не зміг відповісти, клієнта передано менеджеру",
                {"error": error},
                at_most_every=ONE_NOTICE_PER,
            )

    async def _question(self, conversation_id: UUID) -> tuple[Conversation, Question] | None:
        now = self._now().astimezone(self._time_zone)
        async with self._database.transaction() as tx:
            chat = await tx.conversations.lock(conversation_id)
            if chat is None or chat.handler is not Handler.ASSISTANT or not chat.has_unanswered:
                return None
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            if await tx.traces.spent_since(midnight) >= self._daily_budget_usd:
                log.error("the budget of %s USD for today is spent", self._daily_budget_usd)
                await self._desk.hand_over(tx, chat, HandoffReason.BUDGET, None)
                return None
            messages = await tx.messages.since(chat.id, chat.episode_started_at, _HISTORY)
            last_order = await tx.proposals.last_order(chat.id)
            asked = tuple(
                message
                for message in messages
                if message.author is Author.CUSTOMER
                and chat.answered_seq < message.seq <= (chat.last_customer_seq or 0)
            )
            if not asked:  # it was left from before a person closed the conversation
                await tx.conversations.mark_answered(chat, chat.last_customer_seq or 0)
                return None
        return chat, Question(
            conversation_id=chat.id,
            channel=chat.channel,
            before=tuple(message for message in messages if message not in asked),
            asked=asked,
            now=now,
            last_order=last_order,
            customer_phone=chat.customer_phone,
        )

    async def _settle(self, tx: Transaction, question: Question, outcome: Outcome) -> str:
        """Whether the answer still fits is known only now, with the conversation locked."""
        chat = await tx.conversations.lock(question.conversation_id)
        answered = question.asked[-1].seq
        if chat is None or chat.handler is not Handler.ASSISTANT or chat.answered_seq >= answered:
            return "superseded"
        waited = self._now() - question.asked[0].created_at
        if waited < _LONGEST_WAIT and await tx.jobs.is_queued(f"turn:{chat.id}"):
            return "superseded"  # the customer wrote more, and that job answers all of it
        match outcome:
            case Reply():
                await self._desk.say(tx, chat, outcome.text)
                result = "replied"
            case Proposal():
                result = await self._offer(tx, chat, question, outcome)
            case _:
                await self._desk.hand_over(tx, chat, outcome.reason, outcome.summary)
                result = "handed_over"
        await tx.conversations.mark_answered(chat, answered)
        return result

    async def _offer(
        self, tx: Transaction, chat: Conversation, question: Question, order: Proposal
    ) -> str:
        """The customer may have said yes to an earlier summary while this one was made. Two
        summaries for one purchase end in two parcels.
        """
        confirmed = await tx.proposals.confirmed_since(chat.id, question.asked[0].created_at)
        if confirmed is None:
            await tx.proposals.offer(order, self._now())
            text, buttons = letters.proposal(order), letters.proposal_buttons(order)
            await self._desk.say(tx, chat, text, buttons=buttons)
            return "proposed"
        if order.asks_for_the_same_as(confirmed):
            return "superseded"
        summary = (
            "Клієнт підтвердив замовлення й водночас попросив інакше. "
            f"Цього другого варіанта він не бачив:\n{letters.proposal(order)}"
        )
        await self._desk.hand_over(tx, chat, HandoffReason.ORDER_CHANGE, summary)
        return "handed_over"

    async def _trace(
        self, tx: Transaction, chat: Conversation, outcome: str, record: Record, started: float
    ) -> None:
        usage = record.usage
        await tx.traces.add(
            Trace(
                conversation_id=chat.id,
                outcome=outcome,
                prompt_version=self._assistant.prompt_version,
                model=self._assistant.model,
                steps=record.steps,
                input_tokens=usage.input_tokens,
                cached_tokens=usage.cached_tokens,
                output_tokens=usage.output_tokens,
                cost_usd=usage.cost_usd,
                duration_ms=round((time.monotonic() - started) * 1000),
            ),
            self._now(),
        )

    @asynccontextmanager
    async def _typing(self, chat: Conversation) -> AsyncIterator[None]:
        """«…is typing» while the model works. It is a courtesy, so trouble with it is ignored."""

        async def keep_typing(sender: ChannelSender) -> None:
            while True:
                try:
                    await sender.show_typing(chat.chat_id)
                except HubError as error:
                    log.debug("no typing sign: %s", error)
                    return
                await asyncio.sleep(_TYPING_LASTS)

        sender = self._senders.get(chat.channel)
        task = asyncio.create_task(keep_typing(sender)) if sender else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                await asyncio.wait([task])
