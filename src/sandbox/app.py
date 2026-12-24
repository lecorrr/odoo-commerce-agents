"""All stand-ins in one small server. For the demo and the tests, never for the internet."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from itertools import count

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic_settings import BaseSettings, SettingsConfigDict

from sandbox import meta, novaposhta, play, telegram
from sandbox.chats import Chats, HubDoor, NotDeliveredError

log = logging.getLogger(__name__)


class Settings(BaseSettings):
    """The variables of the hub, from the other side of each connection."""

    model_config = SettingsConfigDict(env_ignore_empty=True, extra="ignore", frozen=True)

    hub_url: str = "http://127.0.0.1:8060"
    telegram_bot_token: str
    telegram_webhook_secret: str
    meta_page_id: str
    meta_page_token: str
    meta_app_id: int
    meta_app_secret: str


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


def create_sandbox(
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
    now: Callable[[], datetime] = utc_now,
) -> FastAPI:
    client = client or httpx.AsyncClient(timeout=20)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with client:
            yield

    app = FastAPI(title="Sandbox", lifespan=lifespan)
    chats = Chats(now)
    # Of orders, parcels and updates. They do not start over after a restart, when everything else
    # here is forgotten: the hub and Odoo would take new things for those they know already.
    numbers = count(int(now().timestamp()))
    hub = HubDoor(client, settings.hub_url)
    bot = telegram.Telegram(
        chats, hub, settings.telegram_bot_token, settings.telegram_webhook_secret, numbers
    )
    page = meta.Meta(
        chats,
        hub,
        settings.meta_page_id,
        settings.meta_page_token,
        settings.meta_app_id,
        settings.meta_app_secret,
    )
    post = novaposhta.NovaPoshta(now, numbers)
    app.include_router(telegram.routes(bot))
    app.include_router(meta.routes(page))
    app.include_router(novaposhta.routes(post))
    playing = play.Play(chats, bot, page, post)
    app.include_router(play.chat_routes(playing))
    app.include_router(play.other_routes(playing))

    @app.exception_handler(NotDeliveredError)
    async def not_delivered(_: Request, error: NotDeliveredError) -> JSONResponse:
        log.warning("%s", error)
        return JSONResponse({"detail": str(error)}, 502)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    return app
