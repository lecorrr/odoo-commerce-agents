"""What the shop's website needs: products, articles and the chat."""

import json
import logging
from collections import Counter
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sse_starlette import EventSourceResponse

from commerce_hub.api.access import Guard, Hub, Visitor, address_of
from commerce_hub.contracts import Money
from commerce_hub.services.storefront import Product as ShownProduct
from commerce_hub.services.webchat import View

log = logging.getLogger(__name__)
router = APIRouter()
_STREAMS_OF_ONE_VISITOR = 5


class _Answer(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Variant(_Answer):
    sku: str
    name: str
    attributes: dict[str, str]
    price: Money
    currency: str
    available: int | None


class Product(_Answer):
    id: str
    name: str
    category: str
    description: str
    variants: list[Variant]


class Article(_Answer):
    id: str
    title: str
    topic: str
    text: str


class Session(BaseModel):
    token: str


class Button(_Answer):
    title: str
    action: str


class ChatMessage(_Answer):
    id: UUID
    seq: int
    author: Literal["customer", "assistant", "operator"]
    text: str
    buttons: list[Button]
    created_at: datetime


class Chat(_Answer):
    messages: list[ChatMessage]
    answering: bool
    with_person: bool


class NewMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    action: str | None = Field(default=None, max_length=64)


@router.get("/shop/products")
async def products(app: Hub) -> list[Product]:
    return [Product.model_validate(product) for product in await app.storefront.products()]


@router.get("/shop/products/{product_id}")
async def product(product_id: str, app: Hub) -> Product:
    found: ShownProduct | None = await app.storefront.product(product_id)
    if found is None:
        raise HTTPException(404, "there is no such product")
    return Product.model_validate(found)


@router.get("/shop/articles")
async def articles(app: Hub) -> list[Article]:
    return [Article.model_validate(article) for article in await app.storefront.articles()]


@router.post("/chat/sessions", status_code=status.HTTP_201_CREATED)
async def new_session(request: Request, app: Hub, doors: Guard) -> Session:
    doors.new_sessions.use(address_of(request))
    return Session(token=app.web_chat.new_token())


@router.get("/chat/messages")
async def chat(visitor: Visitor, app: Hub, after: Annotated[int, Query(ge=0)] = 0) -> Chat:
    return Chat.model_validate(await app.web_chat.look(visitor, after))


@router.post("/chat/messages", status_code=status.HTTP_202_ACCEPTED)
async def write(
    message: NewMessage, request: Request, visitor: Visitor, app: Hub, doors: Guard
) -> None:
    if not (message.text or message.action):
        raise HTTPException(422, "an empty message")
    doors.messages.use(address_of(request))
    await app.web_chat.write(visitor, message.id, message.text, message.action)


@router.get("/chat/stream")
async def stream(request: Request, visitor: Visitor, app: Hub, doors: Guard) -> EventSourceResponse:
    """New messages as they come. A browser that lost the connection names the last one it saw."""
    last_seen = request.headers.get("last-event-id", "") or request.query_params.get("after", "")
    if doors.open_streams[visitor] >= _STREAMS_OF_ONE_VISITOR:
        raise HTTPException(429, "too many open windows", {"Retry-After": "30"})
    after = int(last_seen) if last_seen.isascii() and last_seen.isdigit() else 0
    views = app.web_chat.follow(visitor, after)
    return EventSourceResponse(_events(visitor, views, doors.open_streams), ping=15)


async def _events(
    visitor: str, views: AsyncIterator[View], open_streams: Counter[str]
) -> AsyncIterator[dict[str, str]]:
    open_streams[visitor] += 1
    try:
        async for view in views:
            shown = Chat.model_validate(view).model_dump(mode="json")
            event = {"event": "chat", "data": json.dumps(shown, ensure_ascii=False)}
            if view.messages:
                event["id"] = str(view.messages[-1].seq)
            yield event
    finally:
        open_streams[visitor] -= 1
        if not open_streams[visitor]:
            del open_streams[visitor]
