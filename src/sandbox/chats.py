"""What every customer sees on the screen of their phone, and the way back to the hub."""

from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

import httpx

type Side = Literal["customer", "shop"]


class NotDeliveredError(Exception):
    """The hub did not take a webhook."""


@dataclass(frozen=True, slots=True)
class Button:
    title: str
    action: str


@dataclass(frozen=True, slots=True)
class Line:
    id: int
    side: Side
    text: str
    at: datetime
    buttons: tuple[Button, ...] = ()

    def shown(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "side": self.side,
            "text": self.text,
            "at": self.at.isoformat(),
            "buttons": [{"title": b.title, "action": b.action} for b in self.buttons],
        }


@dataclass(slots=True)
class Chats:
    now: Callable[[], datetime]
    blocked: set[tuple[str, str]] = field(default_factory=set)  # they do not want to hear from us
    _lines: dict[tuple[str, str], deque[Line]] = field(default_factory=dict)
    _count: int = 0

    def add(
        self, channel: str, chat: str, side: Side, text: str, buttons: tuple[Button, ...] = ()
    ) -> Line:
        self._count += 1
        line = Line(self._count, side, text, self.now(), buttons)
        self._lines.setdefault((channel, chat), deque(maxlen=500)).append(line)
        return line

    def of(self, channel: str, chat: str) -> list[Line]:
        return list(self._lines.get((channel, chat), ()))

    def line(self, channel: str, chat: str, line_id: int) -> Line:
        return next(line for line in self.of(channel, chat) if line.id == line_id)

    def last_from_customer(self, channel: str, chat: str) -> datetime | None:
        times = [line.at for line in self.of(channel, chat) if line.side == "customer"]
        return times[-1] if times else None

    def all(self) -> list[tuple[str, str]]:
        """The chat that was written in last comes first."""
        return sorted(self._lines, key=lambda key: -self._lines[key][-1].id)


@dataclass(frozen=True, slots=True)
class HubDoor:
    client: httpx.AsyncClient
    url: str

    async def deliver(self, path: str, body: bytes, headers: Mapping[str, str]) -> None:
        """Post a webhook. A real service would repeat it; here a person sees that it failed."""
        try:
            response = await self.client.post(
                f"{self.url}{path}",
                content=body,
                headers={"Content-Type": "application/json", **headers},
            )
        except httpx.HTTPError as error:
            raise NotDeliveredError(f"the hub does not answer: {type(error).__name__}") from error
        if not response.is_success:
            raise NotDeliveredError(
                f"the hub answered {response.status_code}: {response.text[:200]}"
            )
