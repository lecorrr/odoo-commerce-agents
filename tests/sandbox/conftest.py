"""The stand-ins and the hub, each talking to the other as they do in the demo."""

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from commerce_hub.adapters.channels.meta import MetaSender
from commerce_hub.adapters.channels.telegram import TelegramSender
from commerce_hub.adapters.marketplaces.prom import Prom
from commerce_hub.adapters.marketplaces.rozetka import Rozetka
from commerce_hub.contracts import Channel
from sandbox.app import Settings, create_sandbox
from tests.api.conftest import serve
from tests.house import SECRETS, SETTINGS, House

ROOT = Path(__file__).parents[2]
SHOP_FILE = ROOT / "demo" / "shop.toml"
URL = "http://sandbox"


@dataclass(frozen=True)
class World:
    house: House
    settings: Settings
    sandbox: httpx.AsyncClient  # both for the adapters of the hub and for the page
    hub_url: str
    restart: Callable[[], None]  # the sandbox forgets everything

    async def play(self, path: str, **body: Any) -> Any:
        """What the page of the sandbox does when somebody presses a button there."""
        response = await self.sandbox.post(f"{URL}/play{path}", json=body)
        response.raise_for_status()
        return None if response.status_code == 204 else response.json()

    async def phone(self, channel: str, chat: str) -> list[dict[str, Any]]:
        """What the customer sees."""
        response = await self.sandbox.get(f"{URL}/play/chats/{channel}/{chat}")
        lines: list[dict[str, Any]] = response.json()["lines"]
        return lines

    async def state(self) -> dict[str, Any]:
        state: dict[str, Any] = (await self.sandbox.get(f"{URL}/play/state")).json()
        return state

    @property
    def rozetka(self) -> Rozetka:
        return Rozetka(self.sandbox, f"{URL}/rozetka", "shop", "password", now=self.house.clock)

    @property
    def prom(self) -> Prom:
        return Prom(self.sandbox, f"{URL}/prom/api/v1", "prom-token", now=self.house.clock)


@pytest.fixture
async def world(house: House) -> AsyncIterator[World]:
    async with serve(house) as door, httpx.AsyncClient(timeout=10) as to_the_hub:
        hub_url = str(door.http.base_url).rstrip("/")
        settings = Settings(
            hub_url=hub_url,
            shop_file=SHOP_FILE,
            telegram_bot_token=SETTINGS["telegram_bot_token"],
            telegram_webhook_secret=SECRETS["telegram_webhook_secret"],
            meta_page_id=SETTINGS["meta_page_id"],
            meta_page_token=SETTINGS["meta_page_token"],
            meta_app_id=SETTINGS["meta_app_id"],
            meta_app_secret=SECRETS["meta_app_secret"],
            rozetka_username="shop",
            rozetka_password="password",
            prom_token="prom-token",
            keycrm_api_key="keycrm-key",
        )

        def start() -> FastAPI:
            return create_sandbox(settings, client=to_the_hub, now=house.clock)

        transport = httpx.ASGITransport(start())
        async with httpx.AsyncClient(transport=transport) as sandbox:
            telegram = TelegramSender(sandbox, f"{URL}/telegram", SETTINGS["telegram_bot_token"])
            meta = MetaSender(
                sandbox, f"{URL}/meta", SETTINGS["meta_page_id"], SETTINGS["meta_page_token"]
            )
            house.build(
                senders={
                    Channel.TELEGRAM: telegram,
                    Channel.MESSENGER: meta,
                    Channel.INSTAGRAM: meta,
                }
            )
            restart = lambda: setattr(transport, "app", start())  # noqa: E731
            yield World(house, settings, sandbox, hub_url, restart)
