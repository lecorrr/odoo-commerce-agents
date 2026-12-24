"""News from Odoo: what the shop's people did, and where the parcels are."""

import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import Field, ValidationError

from commerce_hub.contracts import (
    Author,
    CancelReason,
    Conversation,
    Frozen,
    Handler,
    Marketplace,
    Parcel,
)
from commerce_hub.core import letters
from commerce_hub.core.desk import DeskEvent
from commerce_hub.core.plaintext import cleaned
from commerce_hub.errors import BadExchange
from commerce_hub.services.desk import Desk
from commerce_hub.services.notices import tell_team
from commerce_hub.store.database import Database, Transaction

log = logging.getLogger(__name__)
_SOURCE = "odoo"


class Event(Frozen):
    id: UUID
    kind: str
    payload: dict[str, Any]


class _AboutChat(Frozen):
    conversation: UUID


class _OperatorMessage(_AboutChat):
    message: UUID
    text: str = Field(min_length=1, max_length=4096)


class _Late(_AboutChat):
    waiting_since: datetime


class _AboutOrder(_AboutChat):
    order: str


class _ParcelNews(_AboutOrder):
    number: str
    state: str
    status: str = ""
    city: str = ""
    branch: str = ""
    free_until: date | None = None


class _MarketplaceNews(Frozen):
    marketplace: Marketplace
    id: str
    order: str


class _MarketplaceCancelled(_MarketplaceNews):
    reason: CancelReason


class _MarketplaceShipped(_MarketplaceNews):
    tracking: str


class OfficeEvents:
    def __init__(self, database: Database, desk: Desk) -> None:
        self._database = database
        self._desk = desk
        self._handlers: dict[str, Callable[[Transaction, dict[str, Any]], Awaitable[None]]] = {
            "operator_message": self._operator_message,
            "take_over": self._take_over,
            "give_back": self._give_back,
            "close": self._close,
            "handoff_late": self._late,
            "order_approved": self._approved,
            "order_declined": self._declined,
            "parcel": self._parcel,
            "marketplace_accepted": self._marketplace("accept", _MarketplaceNews),
            "marketplace_cancelled": self._marketplace("cancel", _MarketplaceCancelled),
            "marketplace_shipped": self._marketplace("ship", _MarketplaceShipped),
        }

    async def handle(self, event: Event) -> None:
        """Safe to repeat: Odoo sends an event again until it gets an answer."""
        handler = self._handlers.get(event.kind)
        if handler is None:
            raise BadExchange(f"unknown kind of event: {event.kind}")
        async with self._database.transaction() as tx:
            if not await tx.messages.is_new_event(_SOURCE, str(event.id)):
                return
            try:
                await handler(tx, event.payload)
            except ValidationError as error:
                fields = sorted({str(item["loc"][0]) for item in error.errors() if item["loc"]})
                raise BadExchange(f"{event.kind}: wrong {', '.join(fields)}") from error

    async def _operator_message(self, tx: Transaction, payload: dict[str, Any]) -> None:
        news = _OperatorMessage.model_validate(payload)
        if chat := await self._chat(tx, news):
            chat = await self._desk.move(tx, chat, DeskEvent.TAKEN_OVER)
            await tx.conversations.mark_answered(chat, chat.last_customer_seq or 0)
            text = cleaned(news.text, 4096)
            await self._desk.say(tx, chat, text, author=Author.OPERATOR, message_id=news.message)

    async def _take_over(self, tx: Transaction, payload: dict[str, Any]) -> None:
        if chat := await self._chat(tx, _AboutChat.model_validate(payload)):
            await self._desk.move(tx, chat, DeskEvent.TAKEN_OVER)

    async def _give_back(self, tx: Transaction, payload: dict[str, Any]) -> None:
        if chat := await self._chat(tx, _AboutChat.model_validate(payload)):
            chat = await self._desk.move(tx, chat, DeskEvent.GIVEN_BACK)
            if chat.handler is Handler.ASSISTANT and chat.has_unanswered:
                await self._desk.ask_assistant(tx, chat)

    async def _close(self, tx: Transaction, payload: dict[str, Any]) -> None:
        if chat := await self._chat(tx, _AboutChat.model_validate(payload)):
            await self._desk.move(tx, chat, DeskEvent.CLOSED)

    async def _late(self, tx: Transaction, payload: dict[str, Any]) -> None:
        news = _Late.model_validate(payload)
        if chat := await self._chat(tx, news):
            await tell_team(
                tx,
                "customer_waits",
                "Клієнт чекає на менеджера довше, ніж обіцяно",
                {
                    "conversation": str(chat.id),
                    "channel": chat.channel.value,
                    "reason": chat.handoff_reason.value if chat.handoff_reason else None,
                    "waiting_since": news.waiting_since.isoformat(),
                },
            )

    async def _approved(self, tx: Transaction, payload: dict[str, Any]) -> None:
        news = _AboutOrder.model_validate(payload)
        await self._tell_customer(tx, news, letters.order_approved(news.order))

    async def _declined(self, tx: Transaction, payload: dict[str, Any]) -> None:
        news = _AboutOrder.model_validate(payload)
        await self._tell_customer(tx, news, letters.order_declined(news.order))

    async def _tell_customer(self, tx: Transaction, news: _AboutOrder, text: str) -> None:
        """Meta takes nothing from a program a day after the customer wrote. A person may still
        write to them, or call.
        """
        chat = await self._chat(tx, news)
        if chat is None or await self._desk.say(tx, chat, text):
            return
        await tell_team(
            tx,
            "news_not_delivered",
            f"Повідомте клієнта самі: замовлення {news.order}",
            {"conversation": str(chat.id), "channel": chat.channel.value, "text": text},
        )

    async def _parcel(self, tx: Transaction, payload: dict[str, Any]) -> None:
        news = _ParcelNews.model_validate(payload)
        text = letters.parcel(news.order, Parcel.model_validate(news.model_dump()))
        # If the messenger does not take it, Nova Poshta still writes to the recipient itself.
        if text and (chat := await self._chat(tx, news)):
            await self._desk.say(tx, chat, text)

    def _marketplace(
        self, action: str, model: type[_MarketplaceNews]
    ) -> Callable[[Transaction, dict[str, Any]], Awaitable[None]]:
        async def queue(tx: Transaction, payload: dict[str, Any]) -> None:
            news = model.model_validate(payload)
            # One lane per order, so that «shipped» never overtakes «accepted».
            await tx.jobs.add(
                "marketplace_action",
                f"{news.marketplace}:{news.id}",
                {"action": action, **news.model_dump(mode="json")},
            )

        return queue

    async def _chat(self, tx: Transaction, news: _AboutChat) -> Conversation | None:
        """None when the conversation was forgotten meanwhile, as old ones are."""
        chat = await tx.conversations.lock(news.conversation)
        if chat is None:
            log.warning("news about a conversation that is not here: %s", news.conversation)
        return chat
