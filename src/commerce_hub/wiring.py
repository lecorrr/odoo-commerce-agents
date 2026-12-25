"""Puts the real adapters into the hub, as the settings say. Nothing else knows them all."""

import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from importlib.resources import files
from typing import Literal, Protocol

import anthropic
import httpx
import openai

from commerce_hub.adapters.articles import ArticleFiles
from commerce_hub.adapters.backoffice.keycrm import KeyCrm
from commerce_hub.adapters.backoffice.odoo import Odoo, OdooApi, OdooExchange
from commerce_hub.adapters.channels.meta import MetaSender
from commerce_hub.adapters.channels.telegram import TelegramSender
from commerce_hub.adapters.channels.web import WebSender
from commerce_hub.adapters.embeddings import GEMMA, OpenAIEmbedder, Prefixes
from commerce_hub.adapters.lemmas import UkrainianLemmatizer
from commerce_hub.adapters.llm.claude import ClaudeModel
from commerce_hub.adapters.llm.openai_responses import OpenAIModel
from commerce_hub.adapters.llm.prices import prices_for
from commerce_hub.adapters.llm.scripted import ScriptedModel
from commerce_hub.adapters.marketplaces.prom import Prom
from commerce_hub.adapters.marketplaces.rozetka import Rozetka
from commerce_hub.adapters.pace import Pace
from commerce_hub.adapters.team import N8nNotifier, NobodyToTell
from commerce_hub.config import Settings
from commerce_hub.contracts import Channel
from commerce_hub.core.prompt import Shop
from commerce_hub.errors import ConfigError
from commerce_hub.ports import (
    BackOffice,
    Callbacks,
    ChannelSender,
    Courier,
    Inbox,
    LanguageModel,
    Library,
    MarketplaceShop,
    ShopSystem,
)
from commerce_hub.services.hub import Hub, Outside, Rules, build_hub
from commerce_hub.services.storefront import Storefront
from commerce_hub.services.webchat import WebChat
from commerce_hub.store.database import Database
from commerce_hub.store.signals import Signals

log = logging.getLogger(__name__)
VERSION = version("odoo-commerce-agents")

type Check = Callable[[], Awaitable[None]]
type Process = Literal["api", "worker"]
# KeyCRM takes 20 requests a minute with one key, and each process counts its own. The API needs one
# for every 50 variants that the website shows, once a minute.
_KEYCRM_REQUESTS_PER_MINUTE: dict[Process, int] = {"api": 5, "worker": 15}


@dataclass(frozen=True, slots=True)
class App:
    settings: Settings
    database: Database
    signals: Signals
    hub: Hub
    web_chat: WebChat
    storefront: Storefront
    checks: Mapping[str, Check]  # raise when a system does not answer or does not know our key


class _Checkable(Protocol):
    async def check(self) -> None: ...


@dataclass(frozen=True, slots=True)
class _Office:
    main: _Checkable
    office: BackOffice
    library: Library
    courier: Courier | None = None
    inbox: Inbox | None = None
    callbacks: Callbacks | None = None
    system: ShopSystem | None = None


def utc_now() -> datetime:
    return datetime.now(tz=UTC)


@asynccontextmanager
async def open_app(settings: Settings, process: Process) -> AsyncIterator[App]:
    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(
            httpx.AsyncClient(
                timeout=httpx.Timeout(30, connect=5),
                limits=httpx.Limits(max_connections=50),
                headers={"User-Agent": f"commerce-hub/{VERSION}"},
            )
        )
        database = Database(settings.database_url.get_secret_value(), connections=20)
        await database.open()
        stack.push_async_callback(database.close)
        signals = Signals(database.url)
        outside, checks = await _outside(settings, process, client, stack)
        rules = Rules(
            shop=Shop(
                settings.shop_name, settings.shop_url, settings.reviews_url, settings.product_page
            ),
            prompt_source=(files("commerce_hub") / "prompts" / "assistant.uk.md").read_text(
                encoding="utf-8"
            ),
            time_zone=settings.time_zone,
            answer_minutes=settings.answer_minutes,
            messages_per_minute=settings.messages_per_minute,
            daily_budget_usd=settings.daily_budget_usd,
            longest_answer=timedelta(seconds=settings.longest_answer_seconds),
            answers_at_once=settings.answers_at_once,
            onec_price_type=settings.onec_price_type,
            index_every=timedelta(minutes=1 if settings.backoffice == "odoo" else 30),
        )
        hub = build_hub(database, signals, outside, rules, utc_now)
        yield App(
            settings=settings,
            database=database,
            signals=signals,
            hub=hub,
            web_chat=WebChat(
                database,
                signals,
                hub.intake,
                utc_now,
                secret=settings.session_secret.get_secret_value(),
            ),
            storefront=Storefront(database, outside.office, time.monotonic),
            checks={"database": database.check, **checks},
        )


async def _outside(
    settings: Settings, process: Process, client: httpx.AsyncClient, stack: AsyncExitStack
) -> tuple[Outside, dict[str, Check]]:
    if settings.backoffice == "odoo":
        back = _odoo(settings, client)
    else:
        back = _keycrm(settings, client, _KEYCRM_REQUESTS_PER_MINUTE[process])
    model = await open_model(settings, stack)
    embedder = await open_embedder(settings, stack)
    telegram = _telegram(settings, client)
    meta = _meta(settings, client)
    rozetka, prom = _rozetka(settings, client), _prom(settings, client)
    senders: dict[Channel, ChannelSender] = {Channel.WEB: WebSender()}
    if telegram:
        senders[Channel.TELEGRAM] = telegram
    if meta:
        senders |= {Channel.MESSENGER: meta, Channel.INSTAGRAM: meta}
    marketplaces: list[MarketplaceShop] = [shop for shop in (rozetka, prom) if shop]
    team = settings.team_webhook_url and settings.team_webhook_token
    outside = Outside(
        office=back.office,
        library=back.library,
        courier=back.courier,
        inbox=back.inbox,
        callbacks=back.callbacks,
        system=back.system,
        model=model,
        lemmatizer=UkrainianLemmatizer(),
        embedder=embedder,
        notifier=(
            N8nNotifier(client, settings.team_webhook_url or "", team.get_secret_value())
            if team
            else NobodyToTell()
        ),
        senders=senders,
        marketplaces=tuple(marketplaces),
    )
    checked: dict[str, _Checkable | None] = {
        settings.backoffice: back.main,
        f"model {model.name}": model,
        "embeddings": embedder,
        "telegram": telegram,
        "meta": meta,
        "rozetka": rozetka,
        "prom": prom,
    }
    return outside, {name: system.check for name, system in checked.items() if system}


def _odoo(settings: Settings, client: httpx.AsyncClient) -> _Office:
    if not (settings.odoo_url and settings.odoo_api_key):
        raise ConfigError("ODOO_URL, ODOO_API_KEY: needed with odoo")
    api = OdooApi(
        client, settings.odoo_url, settings.odoo_database, settings.odoo_api_key.get_secret_value()
    )
    odoo = Odoo(api)
    return _Office(
        main=odoo,
        office=odoo,
        library=odoo,
        courier=odoo,
        inbox=odoo,
        system=OdooExchange(api),
    )


def _keycrm(settings: Settings, client: httpx.AsyncClient, per_minute: int) -> _Office:
    if not settings.keycrm_api_key or settings.keycrm_source_id is None:
        raise ConfigError("KEYCRM_API_KEY, KEYCRM_SOURCE_ID: needed with keycrm")
    keycrm = KeyCrm(
        client,
        settings.keycrm_url,
        settings.keycrm_api_key.get_secret_value(),
        source_id=settings.keycrm_source_id,
        pipeline_id=settings.keycrm_pipeline_id,
        pace=Pace("KeyCRM", per_minute, clock=time.monotonic),
    )
    return _Office(
        main=keycrm,
        office=keycrm,
        library=ArticleFiles(settings.knowledge_dir),
        callbacks=keycrm,
    )


async def open_model(settings: Settings, stack: AsyncExitStack) -> LanguageModel:
    if settings.llm_provider == "scripted":
        log.warning("LLM_PROVIDER=scripted: a few rules answer the customers, not an AI")
        return ScriptedModel(settings.llm_scripted_seconds)
    prices = prices_for(settings.llm_model, settings.llm_prices)
    timeout = settings.longest_answer_seconds
    if settings.llm_provider == "claude":
        key = settings.anthropic_api_key
        # Without a key the SDK looks for the sign-in that `ant auth login` left on this machine.
        client = await stack.enter_async_context(
            anthropic.AsyncAnthropic(
                api_key=key.get_secret_value() if key else None, timeout=timeout, max_retries=1
            )
        )
        if not (client.api_key or client.auth_token or client.credentials):
            raise ConfigError("ANTHROPIC_API_KEY: needed with LLM_PROVIDER=claude")
        return ClaudeModel(client, settings.llm_model, prices, effort=settings.llm_effort)
    key = settings.openai_api_key
    other = await stack.enter_async_context(
        openai.AsyncOpenAI(
            # A server of one's own asks for none.
            api_key=key.get_secret_value() if key else "none",
            base_url=settings.llm_base_url,
            timeout=timeout,
            max_retries=1,
        )
    )
    return OpenAIModel(other, settings.llm_model, prices, effort=settings.llm_effort)


async def open_embedder(settings: Settings, stack: AsyncExitStack) -> OpenAIEmbedder | None:
    if not (settings.embeddings_base_url and settings.embeddings_model):
        log.warning("EMBEDDINGS_MODEL is not set: products and articles are found by words only")
        return None
    key = settings.embeddings_api_key
    client = await stack.enter_async_context(
        openai.AsyncOpenAI(
            api_key=key.get_secret_value() if key else "none",
            base_url=settings.embeddings_base_url,
            timeout=30,
            max_retries=1,
        )
    )
    prefixes = GEMMA if "gemma" in settings.embeddings_model else Prefixes()
    return OpenAIEmbedder(client, settings.embeddings_model, prefixes)


def _telegram(settings: Settings, client: httpx.AsyncClient) -> TelegramSender | None:
    if settings.telegram_bot_token is None:
        return None
    return TelegramSender(
        client, settings.telegram_url, settings.telegram_bot_token.get_secret_value()
    )


def _meta(settings: Settings, client: httpx.AsyncClient) -> MetaSender | None:
    if settings.meta_page_id is None or settings.meta_page_token is None:
        return None
    return MetaSender(
        client,
        settings.meta_url,
        settings.meta_page_id,
        settings.meta_page_token.get_secret_value(),
    )


def _rozetka(settings: Settings, client: httpx.AsyncClient) -> Rozetka | None:
    if settings.rozetka_username is None or settings.rozetka_password is None:
        return None
    return Rozetka(
        client,
        settings.rozetka_url,
        settings.rozetka_username,
        settings.rozetka_password.get_secret_value(),
        now=utc_now,
    )


def _prom(settings: Settings, client: httpx.AsyncClient) -> Prom | None:
    if settings.prom_token is None:
        return None
    return Prom(client, settings.prom_url, settings.prom_token.get_secret_value(), now=utc_now)
