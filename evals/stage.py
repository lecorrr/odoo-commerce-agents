"""Plays a dialogue through the hub's own services: a real database, real search, a real model."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib.resources import files
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict

from commerce_hub.adapters.channels.web import WebSender
from commerce_hub.adapters.lemmas import UkrainianLemmatizer
from commerce_hub.adapters.team import NobodyToTell
from commerce_hub.config import Settings
from commerce_hub.contracts import (
    Channel,
    Handler,
    HandoffReason,
    Incoming,
    Message,
    Proposal,
)
from commerce_hub.core.prompt import Prompt, Shop
from commerce_hub.errors import Refused, Unavailable
from commerce_hub.ports import Embedder, LanguageModel
from commerce_hub.services.hub import Outside, Rules, build_hub
from commerce_hub.services.search import Search
from commerce_hub.store.database import Database
from commerce_hub.store.signals import Signals
from commerce_hub.wiring import open_embedder, open_model
from evals.office import DemoShop

ROOT = Path(__file__).parents[1]
SHOP = Shop(
    "Небокрай",
    "https://nebokrai.example",
    product_page="https://nebokrai.example/products/{id}",
)
PROMPT = (files("commerce_hub") / "prompts" / "assistant.uk.md").read_text(encoding="utf-8")
PROMPT_VERSION = Prompt.parse(PROMPT, SHOP, knows_branches=True).version
# Noon of a working day, always the same one: some answers depend on the hour.
NOON = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
_WORK = frozenset({"turn", "send", "mirror", "place_order", "notify"})
_INDEXING = frozenset({"index_products", "index_articles"})


class BudgetSpentError(Exception):
    """The run has cost as much as it was allowed to."""


class Turn(BaseModel):
    """What the hub noted about one answer."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    outcome: str
    prompt_version: str
    steps: list[dict[str, Any]]
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost_usd: Decimal
    duration_ms: int


class Played(BaseModel):
    """What came out of a dialogue."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lines: tuple[Message, ...]
    handler: Handler
    reason: HandoffReason | None
    summary: str | None
    order: Proposal | None  # the last one that was shown and not replaced
    turns: tuple[Turn, ...]

    @property
    def failure(self) -> tuple[str, str]:
        """The kind of error that the last answer ended with, and what it said."""
        last = self.turns[-1].steps[-1] if self.turns and self.turns[-1].steps else {}
        return last.get("failed", ""), last.get("why", "")


class Stage:
    def __init__(
        self,
        database: Database,
        model: LanguageModel,
        embedder: Embedder | None,
        *,
        longest_answer: timedelta = timedelta(seconds=60),
        budget_usd: Decimal = Decimal(5),
    ) -> None:
        shop = DemoShop(ROOT, _noon)
        lemmatizer = UkrainianLemmatizer()
        self._database = database
        self._with_embeddings = embedder is not None
        self.search_by_words = Search(database, lemmatizer, None)
        self.search = Search(database, lemmatizer, embedder)
        self._hub = build_hub(
            database,
            Signals(database.url),
            Outside(
                office=shop,
                library=shop,
                courier=shop,
                inbox=shop,
                model=model,
                lemmatizer=lemmatizer,
                embedder=embedder,
                notifier=NobodyToTell(),
                senders=dict.fromkeys(Channel, WebSender()),
            ),
            Rules(
                shop=SHOP,
                prompt_source=PROMPT,
                daily_budget_usd=budget_usd,
                longest_answer=longest_answer,
            ),
            _noon,
        )

    async def fill_the_index(self) -> None:
        """All of it or an error. The hub goes on with half an index, and a measurement must not."""
        await self._hub.queue.plan_routines()
        while await self._hub.queue.run_next(_INDEXING):
            pass
        async with self._database.transaction() as tx:
            cursor = await tx.connection.execute(
                "SELECT kind, error FROM jobs WHERE error IS NOT NULL ORDER BY kind"
            )
            failed = [f"{job['kind']}: {job['error']}" for job in await cursor.fetchall()]
            bare = [
                *await tx.catalogue.without_embedding(1),
                *await tx.knowledge.without_embedding(),
            ]
        if self._with_embeddings and bare:
            failed.append("texts were left without embeddings")
        if failed:
            raise Unavailable("the index is not whole, " + ", ".join(failed))

    async def play(self, customer: Sequence[str]) -> Played:
        """Raise when there is nothing to judge, because the model's service did not work. Every
        other failure counts: the customer got no answer.
        """
        played = await self._converse(customer)
        if played.reason is HandoffReason.ASSISTANT_FAILED:
            error, why = played.failure
            if error == Unavailable.__name__:
                raise Unavailable(why)
            if error == Refused.__name__ and not await self._answers_at_all():
                raise Refused(why)
        return played

    async def _answers_at_all(self) -> bool:
        """No means that our key, our account or our settings are refused, and not a dialogue."""
        return (await self._converse(["Привіт"])).reason is not HandoffReason.ASSISTANT_FAILED

    async def _converse(self, customer: Sequence[str]) -> Played:
        """The customer writes the next message when the last one is answered."""
        chat_id = uuid4().hex
        conversation = None
        for text in customer:
            await self._hub.intake.receive(
                Incoming(
                    channel=Channel.TELEGRAM,
                    chat_id=chat_id,
                    event_id=uuid4().hex,
                    text=text,
                    sent_at=NOON,
                )
            )
            conversation = conversation or await self._conversation(chat_id)
            await self._until_answered(conversation)
        if conversation is None:
            raise ValueError("a dialogue needs a customer who writes")
        return await self._look(chat_id, conversation)

    async def _conversation(self, chat_id: str) -> UUID:
        async with self._database.transaction() as tx:
            chat = await tx.conversations.find(Channel.TELEGRAM, chat_id)
        if chat is None:
            raise LookupError(f"no conversation for chat {chat_id}")
        return chat.id

    async def _until_answered(self, conversation: UUID) -> None:
        lanes = [f"{kind}:{conversation}" for kind in ("turn", "send", "mirror")]
        while True:
            async with self._database.transaction() as tx:
                # The pauses for customers who are still writing. Those after an error stay.
                await tx.connection.execute(
                    "UPDATE jobs SET run_at = now()"
                    " WHERE state = 'queued' AND error IS NULL AND lane = ANY(%s)",
                    (lanes,),
                )
                cursor = await tx.connection.execute(
                    "SELECT 1 FROM jobs WHERE state IN ('queued', 'running') AND lane = ANY(%s)",
                    (lanes,),
                )
                if await cursor.fetchone() is None:
                    return
            if not await self._hub.queue.run_next(_WORK):
                await asyncio.sleep(0.2)  # another dialogue's worker has it

    async def _look(self, chat_id: str, conversation: UUID) -> Played:
        async with self._database.transaction() as tx:
            chat = await tx.conversations.find(Channel.TELEGRAM, chat_id)
            lines = await tx.messages.after(conversation, 0, 100)
            traces = await tx.traces.of_conversation(conversation, 100)
            cursor = await tx.connection.execute(
                "SELECT body FROM proposals WHERE conversation_id = %s AND state <> 'withdrawn'",
                (conversation,),
            )
            order = await cursor.fetchone()
        if chat is None:
            raise LookupError(f"no conversation for chat {chat_id}")
        if chat.handoff_reason is HandoffReason.BUDGET:
            raise BudgetSpentError("the budget is spent, and --budget sets another")
        return Played(
            lines=tuple(lines),
            handler=chat.handler,
            reason=chat.handoff_reason,
            summary=chat.handoff_summary,
            order=Proposal.model_validate(order["body"]) if order else None,
            turns=tuple(Turn.model_validate(trace) for trace in reversed(traces)),
        )


@asynccontextmanager
async def open_stage(url: str, settings: Settings, budget_usd: Decimal) -> AsyncIterator[Stage]:
    """With the model that the settings name, and the shop's texts in the index."""
    async with AsyncExitStack() as stack:
        database = Database(url, connections=20)
        await database.open()
        stack.push_async_callback(database.close)
        stage = Stage(
            database,
            await open_model(settings, stack),
            await open_embedder(settings, stack),
            longest_answer=timedelta(seconds=settings.longest_answer_seconds),
            budget_usd=budget_usd,
        )
        await stage.fill_the_index()
        yield stage


def _noon() -> datetime:
    return NOON
