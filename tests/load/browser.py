"""The website as a browser uses it: pages, a cookie, and a stream that brings the answers."""

import asyncio
import json
import ssl
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any, Self
from uuid import uuid4

import httpx

# As in web/src/chat/transport.ts: how long the page waits, and when it comes back to a lost stream.
_PATIENCE_SECONDS = 15
_BACK_AFTER_SECONDS = 2
# Without this each of them reads all certificates of the machine, for an address without TLS.
_TLS = ssl.create_default_context()


class ComplaintError(Exception):
    """What the customer would complain about."""


@dataclass(frozen=True, slots=True)
class Heard:
    text: str
    actions: dict[str, str]  # of the buttons, by their titles
    at: float


class Browser:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http
        self._stream: asyncio.Task[None] | None = None
        self._last_seq = 0
        self.news: asyncio.Queue[Heard] = asyncio.Queue()

    @classmethod
    @asynccontextmanager
    async def at(cls, website: str, address: str) -> AsyncIterator[Self]:
        """Each visitor has an address of their own: the hub limits what comes from one."""
        async with httpx.AsyncClient(
            base_url=website,
            headers={"origin": website, "x-forwarded-for": address},
            timeout=_PATIENCE_SECONDS,
            trust_env=False,
            verify=_TLS,
        ) as http:
            browser = cls(http)
            try:
                yield browser
            finally:
                if browser._stream:
                    browser._stream.cancel()
                    with suppress(asyncio.CancelledError):
                        await browser._stream

    async def open(self, path: str) -> None:
        await self._ask("GET", path)

    async def say(self, text: str, action: str | None = None) -> None:
        message = {"id": str(uuid4()), "text": text} | ({"action": action} if action else {})
        await self._ask("POST", "/api/chat/messages", json=message)
        # Only the first message brings the cookie, and without it there is nothing to follow.
        self._stream = self._stream or asyncio.create_task(self._follow())

    async def hear(self, seconds: float) -> Heard:
        try:
            async with asyncio.timeout(seconds):
                return await self.news.get()
        except TimeoutError:
            raise ComplaintError(f"no answer within {seconds:.0f} seconds") from None

    async def _ask(self, method: str, path: str, **more: Any) -> None:
        try:
            response = await self._http.request(method, path, **more)
        except httpx.HTTPError as error:
            raise ComplaintError(f"{method} {path}: {type(error).__name__}") from error
        if not response.is_success:
            raise ComplaintError(f"{method} {path}: {response.status_code}")

    async def _follow(self) -> None:
        while True:
            with suppress(httpx.HTTPError):
                await self._read_stream()
            await asyncio.sleep(_BACK_AFTER_SECONDS)

    async def _read_stream(self) -> None:
        waits_for_news = httpx.Timeout(_PATIENCE_SECONDS, read=None)
        async with self._http.stream(
            "GET", "/api/chat/stream", params={"after": self._last_seq}, timeout=waits_for_news
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    self._read(json.loads(line.removeprefix("data:")))

    def _read(self, view: dict[str, Any]) -> None:
        for message in view["messages"]:
            if message["seq"] <= self._last_seq:
                continue
            self._last_seq = message["seq"]
            if message["author"] != "customer":
                actions = {button["title"]: button["action"] for button in message["buttons"]}
                self.news.put_nowait(Heard(message["text"], actions, time.monotonic()))
