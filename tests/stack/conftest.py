"""Against the running demo: `make demo`, then `make test-stack`.

These tests write to customers and place orders, so they refuse to run without the sandbox. What
they create stays in the demo.
"""

import asyncio
import random
import subprocess
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from commerce_hub.adapters.marketplaces.prom import Prom
from commerce_hub.adapters.marketplaces.rozetka import Rozetka
from commerce_hub.contracts import Marketplace, MarketplaceOrder

ROOT = Path(__file__).parents[2]


def settings_of_the_shop() -> dict[str, str]:
    path = ROOT / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


@pytest.fixture(scope="session")
def settings() -> dict[str, str]:
    values = settings_of_the_shop()
    if not values.get("SANDBOX"):
        pytest.fail("the stack tests need the demo with its sandbox: run make demo")
    return values


async def until[Found](
    look: Callable[[], Awaitable[Found | None]], what: str, seconds: float = 30
) -> Found:
    """Ask again and again, because the hub and Odoo work in the background."""
    deadline = time.monotonic() + seconds
    while True:
        if found := await look():
            return found
        if time.monotonic() > deadline:
            raise AssertionError(f"waited {seconds} seconds for {what}")
        await asyncio.sleep(0.3)


async def exchange_with_1c() -> str:
    """Returns what 1C has to say about it."""

    def play() -> str:
        command = ["make", "--no-print-directory", "onec"]
        done = subprocess.run(  # noqa: S603  # our own words
            command, check=False, cwd=ROOT, capture_output=True, text=True, timeout=120
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    return await asyncio.to_thread(play)


async def fill_the_shelves() -> str:
    """Bring back what earlier tests sold, and return what 1C has to say about it.

    The first exchange tells 1C of the sales. Until then Odoo takes what was shipped off the stock
    that 1C reports. The second exchange brings the goods.
    """
    await exchange_with_1c()
    return await exchange_with_1c()


async def release_what_earlier_runs_hold(shop: "Shopkeeper") -> None:
    """Their orders stay open and keep the goods. After a few runs nothing would be left to buy."""
    a_while_ago = f"{datetime.now(tz=UTC) - timedelta(minutes=2):%Y-%m-%d %H:%M:%S}"
    theirs = [("picking_type_code", "=", "outgoing"), ("create_date", "<", a_while_ago)]
    held = await shop.find("stock.picking", [*theirs, ("state", "=", "assigned")])
    await shop.call("stock.picking", "do_unreserve", [picking["id"] for picking in held])


class OdooError(Exception):
    """What a person reads in the red box."""


@dataclass
class Shopkeeper:
    """A person of the shop, signed in to Odoo with a browser."""

    http: httpx.AsyncClient

    async def sign_in(self, password: str) -> None:
        await self._post("/web/session/authenticate", db="odoo", login="admin", password=password)

    async def call(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        return await self._post(
            f"/web/dataset/call_kw/{model}/{method}",
            model=model, method=method, args=args, kwargs=kwargs,
        )  # fmt: skip

    async def find(self, model: str, domain: list[Any], *fields: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = await self.call(
            model, "search_read", domain, list(fields), order="id"
        )
        return rows

    async def approve(self, order_id: int) -> None:
        """Press the button of the open order. It sends along the remarks that a person sees."""
        (order,) = await self.find("sale.order", [("id", "=", order_id)], "assistant_note")
        await self.call(
            "sale.order", "action_assistant_approve", [order_id],
            context={"assistant_note_seen": order["assistant_note"]},
        )  # fmt: skip

    async def _post(self, path: str, **params: Any) -> Any:
        response = await self.http.post(path, json={"jsonrpc": "2.0", "params": params})
        answer = response.raise_for_status().json()
        if error := answer.get("error"):
            raise OdooError(error["data"]["message"])
        return answer["result"]


@dataclass
class Customer:
    """Somebody with a phone in their hand."""

    sandbox: httpx.AsyncClient
    channel: str
    name: str = "Олена Коваленко"
    chat: str = field(default_factory=lambda: str(random.randrange(10**8, 10**9)))  # noqa: S311
    phone: str = field(
        default_factory=lambda: f"+38067{random.randrange(10**7):07}"  # noqa: S311
    )
    _seen: int = 0

    async def writes(self, text: str) -> None:
        await self._play("", name=self.name, text=text)

    async def presses(self, title: str) -> None:
        for line in reversed(await self._screen()):
            for button in line["buttons"]:
                if button["title"] == title:
                    await self._play("/press", name=self.name, line=line["id"], **button)
                    return
        raise AssertionError(f"there is no button «{title}» on the screen")

    async def hears(self, part: str, seconds: float = 30) -> str:
        """The next message from the shop that contains this."""

        async def look() -> str | None:
            for line in await self._screen():
                if line["id"] > self._seen and line["side"] == "shop" and part in line["text"]:
                    self._seen = line["id"]
                    return str(line["text"])
            return None

        return await until(look, f"«{part}» in {self.channel} {self.chat}", seconds)

    async def hears_nothing(self, seconds: float = 3) -> None:
        await asyncio.sleep(seconds)
        new = [line["text"] for line in await self._screen() if line["id"] > self._seen]
        assert new == []

    async def catch_up(self) -> None:
        """Everything that is on the screen already is old."""
        self._seen = max((line["id"] for line in await self._screen()), default=0)

    async def _screen(self) -> list[dict[str, Any]]:
        response = await self.sandbox.get(f"/play/chats/{self.channel}/{self.chat}")
        lines: list[dict[str, Any]] = response.raise_for_status().json()["lines"]
        return lines

    async def _play(self, path: str, **body: Any) -> None:
        response = await self.sandbox.post(
            f"/play/chats/{self.channel}/{self.chat}{path}", json=body
        )
        assert response.is_success, response.text


@dataclass
class Stack:
    settings: dict[str, str] = field(repr=False)  # secrets, and a failed test prints its values
    odoo: httpx.AsyncClient
    hub: httpx.AsyncClient
    sandbox: httpx.AsyncClient
    shopkeeper: Shopkeeper

    def customer(self, channel: str = "telegram", **about: Any) -> Customer:
        return Customer(self.sandbox, channel, **about)

    async def play(self, path: str, **body: Any) -> Any:
        response = await self.sandbox.post(f"/play{path}", json=body)
        assert response.is_success, response.text
        return response.json() if response.content else None

    async def bought(self, marketplace: Marketplace) -> MarketplaceOrder:
        """Somebody buys the green tent for two there. The order as the hub reads it."""
        item = {"rozetka": "401200011", "prom": "K2-GRN"}[marketplace]
        order_id = str((await self.play(f"/orders/{marketplace}", items=[item]))["id"])
        url, now = str(self.sandbox.base_url).rstrip("/"), lambda: datetime.now(tz=UTC)
        shop: Rozetka | Prom = (
            Rozetka(self.sandbox, f"{url}/rozetka", self.settings["ROZETKA_USERNAME"],
                    self.settings["ROZETKA_PASSWORD"], now=now)
            if marketplace is Marketplace.ROZETKA
            else Prom(self.sandbox, f"{url}/prom/api/v1", self.settings["PROM_TOKEN"], now=now)
        )  # fmt: skip
        page = await shop.orders(None, None)
        while (found := next((o for o in page.rows if o.id == order_id), None)) is None:
            assert page.next_id, f"{marketplace} does not show order {order_id}"
            page = await shop.orders(None, page.next_id)
        return found

    async def failures(self) -> list[str]:
        """Events that Odoo and jobs that the hub have given up."""
        events = await self.shopkeeper.find(
            "commerce.outbox", [("state", "=", "failed")], "kind", "last_error"
        )
        headers = {"Authorization": f"Bearer {self.settings['AUTOMATION_TOKEN']}"}
        metrics = (await self.hub.get("/metrics", headers=headers)).raise_for_status().text
        jobs = [line for line in metrics.splitlines() if 'state="failed"' in line]
        return [f"{event['kind']} {event['id']}: {event['last_error']}" for event in events] + jobs

    async def world(self) -> dict[str, Any]:
        """Parcels, orders and prices as the outside world has them."""
        state: dict[str, Any] = (await self.sandbox.get("/play/state")).raise_for_status().json()
        return state


@pytest.fixture(scope="session")
async def stack(settings: dict[str, str]) -> AsyncIterator[Stack]:
    def at(port: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=f"http://127.0.0.1:{settings[port]}", timeout=60)

    async with at("ODOO_PORT") as odoo, at("HUB_PORT") as hub, at("SANDBOX_PORT") as sandbox:
        shopkeeper = Shopkeeper(odoo)
        await shopkeeper.sign_in(settings["ODOO_ADMIN_PASSWORD"])
        await release_what_earlier_runs_hold(shopkeeper)
        yield Stack(settings, odoo, hub, sandbox, shopkeeper)


@pytest.fixture
def ref() -> str:
    return str(uuid4())
