"""The whole hub on stand-ins and a real database, moved step by step by the test."""

import time
from importlib.resources import files
from typing import Any
from uuid import UUID, uuid4

from commerce_hub.adapters.lemmas import UkrainianLemmatizer
from commerce_hub.config import Settings
from commerce_hub.contracts import Channel, Conversation, Incoming, Message
from commerce_hub.core.prompt import Shop
from commerce_hub.services.hub import Hub, Outside, Rules, build_hub
from commerce_hub.services.office_events import Event
from commerce_hub.services.storefront import Storefront
from commerce_hub.services.webchat import WebChat
from commerce_hub.store.database import Database
from commerce_hub.store.signals import Signals
from commerce_hub.wiring import App
from tests.clock import Clock
from tests.fakes import FakeEmbedder, FakeMarketplace, FakeNotifier, FakeOffice, FakeSender, Puppet

PROMPT = (files("commerce_hub") / "prompts" / "assistant.uk.md").read_text(encoding="utf-8")
SHOP = Shop("Небокрай", "https://nebokrai.example")
SECRETS = {
    "session_secret": "session-" + "s" * 32,
    "automation_token": "automation-" + "a" * 32,
    "odoo_webhook_secret": "odoo-" + "o" * 32,
    "telegram_webhook_secret": "telegram-" + "t" * 32,
    "meta_app_secret": "meta-app-secret",
    "meta_verify_token": "meta-verify",
    "onec_password": "onec-password-1",
}
SETTINGS: dict[str, Any] = {
    **SECRETS,
    "database_url": "postgresql://unused",
    "odoo_url": "http://odoo",
    "odoo_api_key": "key",
    "telegram_bot_token": "1:token",
    "meta_page_id": "1",
    "meta_page_token": "page-token",
    "meta_app_id": 77,
    "onec_user": "1c",
}


class House:
    def __init__(self, database: Database, clock: Clock, lemmatizer: UkrainianLemmatizer) -> None:
        self.database = database
        self.signals = Signals(database.url)
        self.clock = clock
        self.office = FakeOffice()
        self.model = Puppet()
        self.sender = FakeSender()
        self.notifier = FakeNotifier()
        self.marketplace = FakeMarketplace()
        self.outside = {
            "office": self.office,
            "library": self.office,
            "courier": self.office,
            "inbox": self.office,
            "system": self.office,
            "model": self.model,
            "lemmatizer": lemmatizer,
            "embedder": FakeEmbedder(),
            "notifier": self.notifier,
            "senders": dict.fromkeys(Channel, self.sender),
            "marketplaces": (self.marketplace,),
        }
        self.rules: dict[str, Any] = {"shop": SHOP, "prompt_source": PROMPT}
        self.hub = self.build()

    def build(self, *, rules: dict[str, Any] | None = None, **outside: Any) -> Hub:
        """Another hub on the same database, with something different about it."""
        self.outside |= outside
        self.rules |= rules or {}
        self.hub = build_hub(
            self.database,
            self.signals,
            Outside(**self.outside),  # type: ignore[arg-type]  # the names are the fields
            Rules(**self.rules),
            self.clock,
        )
        return self.hub

    def app(self, **settings: Any) -> App:
        """What the API and the worker are given when they start."""
        return App(
            settings=Settings.model_validate({**SETTINGS, **settings}),
            database=self.database,
            signals=self.signals,
            hub=self.hub,
            web_chat=WebChat(
                self.database,
                self.signals,
                self.hub.intake,
                self.clock,
                secret=SECRETS["session_secret"],
            ),
            storefront=Storefront(self.database, self.office, time.monotonic),
            checks={},
        )

    async def customer(self, text: str = "", **more: Any) -> None:
        """The customer writes, and nothing answers yet."""
        values = {
            "channel": Channel.TELEGRAM,
            "chat_id": "42",
            "event_id": uuid4().hex,
            "text": text,
            "sent_at": self.clock(),
            **more,
        }
        await self.hub.intake.receive(Incoming(**values))

    async def odoo(self, kind: str, event_id: UUID | None = None, **payload: Any) -> None:
        about = {key: str(value) for key, value in payload.items()}
        event = Event(id=event_id or uuid4(), kind=kind, payload=about)
        await self.hub.office_events.handle(event)

    async def work(self, *kinds: str) -> int:
        """Do all that waits, also what waits for its time, but not the routines."""
        wanted = frozenset(kinds) or self.hub.queue.kinds - {
            kind for kind in self.hub.queue.kinds if "_" in kind and kind.split("_")[0] in ROUTINES
        } - {"housekeeping"}
        done = 0
        while True:
            await self.everything_is_due()
            if not await self.hub.queue.run_next(wanted):
                return done
            done += 1

    async def everything_is_due(self) -> None:
        async with self.database.transaction() as tx:
            await tx.connection.execute("UPDATE jobs SET run_at = now() WHERE state = 'queued'")

    async def ask(self, text: str, **more: Any) -> None:
        await self.customer(text, **more)
        await self.work()

    async def chat(self, chat_id: str = "42", channel: Channel = Channel.TELEGRAM) -> Conversation:
        async with self.database.transaction() as tx:
            chat = await tx.conversations.find(channel, chat_id)
        assert chat is not None
        return chat

    async def messages(
        self, chat_id: str = "42", channel: Channel = Channel.TELEGRAM
    ) -> list[Message]:
        chat = await self.chat(chat_id, channel)
        async with self.database.transaction() as tx:
            return await tx.messages.after(chat.id, 0, 100)

    async def traces(self) -> list[dict[str, Any]]:
        chat = await self.chat()
        async with self.database.transaction() as tx:
            return list(reversed(await tx.traces.of_conversation(chat.id, 20)))

    async def jobs(self) -> list[dict[str, Any]]:
        async with self.database.transaction() as tx:
            cursor = await tx.connection.execute(
                "SELECT kind, state, attempts, error FROM jobs ORDER BY id"
            )
            return await cursor.fetchall()


ROUTINES = frozenset({"index", "orders", "listings"})
