"""Who may come in, and how often. Every route asks one of these questions before anything else."""

import time
from collections import Counter, deque
from collections.abc import Callable
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request

from commerce_hub.core import signing
from commerce_hub.wiring import App


def app_of(request: Request) -> App:
    return cast(App, request.app.state.app)


Hub = Annotated[App, Depends(app_of)]


async def read_body(request: Request, limit: int) -> bytes:
    """Not more than the limit, whatever the caller announces."""
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > limit:
            raise HTTPException(413, f"more than {limit} bytes")
    return bytes(body)


def bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def our_own_tool(request: Request, app: Hub) -> None:
    """n8n and monitoring."""
    if not signing.same(app.settings.automation_token.get_secret_value(), bearer(request)):
        raise HTTPException(401, "a wrong token", {"WWW-Authenticate": "Bearer"})


def visitor_of(request: Request, app: Hub) -> str:
    visitor = app.web_chat.visitor(bearer(request))
    if visitor is None:
        raise HTTPException(401, "a wrong token", {"WWW-Authenticate": "Bearer"})
    return visitor


Visitor = Annotated[str, Depends(visitor_of)]


def address_of(request: Request) -> str:
    """Of the visitor and not of our proxy: uvicorn takes it from X-Forwarded-For, but only when a
    trusted proxy has written it.
    """
    return request.client.host if request.client else "unknown"


class Doors:
    """What this process remembers about its callers. It is one per API, and lost at a restart."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.new_sessions = Limit(20, 3600, clock)
        self.messages = Limit(60, 60, clock)
        self.wrong_passwords = Limit(10, 60, clock)
        self.open_streams: Counter[str] = Counter()


def doors_of(request: Request) -> Doors:
    return cast(Doors, request.app.state.doors)


Guard = Annotated[Doors, Depends(doors_of)]


class Limit:
    """At most so many calls in so many seconds for each key. In memory: the API is one process."""

    def __init__(self, calls: int, seconds: float, clock: Callable[[], float]) -> None:
        self._calls = calls
        self._seconds = seconds
        self._clock = clock
        self._seen: dict[str, deque[float]] = {}

    def check(self, key: str) -> None:
        """Raise when nothing is left. It does not count as a call."""
        now = self._clock()
        self._forget(now)
        times = self._seen.get(key)
        if times and len(times) >= self._calls:
            wait = max(1, round(times[0] + self._seconds - now))
            raise HTTPException(429, "too often", {"Retry-After": str(wait)})

    def use(self, key: str) -> None:
        self.check(key)
        self._seen.setdefault(key, deque()).append(self._clock())

    def _forget(self, now: float) -> None:
        for key in list(self._seen):
            times = self._seen[key]
            while times and now - times[0] >= self._seconds:
                times.popleft()
            if not times:
                del self._seen[key]
