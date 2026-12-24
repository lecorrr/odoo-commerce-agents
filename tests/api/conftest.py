"""The API on a real port, with the hub of the tests behind it."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
import uvicorn

from commerce_hub.api.app import create_api
from commerce_hub.wiring import App
from tests.house import House


class Door:
    """A client of the running API, and the hub behind it."""

    def __init__(self, house: House, http: httpx.AsyncClient, app: App) -> None:
        self.house = house
        self.http = http
        self.app = app


@asynccontextmanager
async def serve(
    house: House, *, trusted_proxies: str = "127.0.0.1", **settings: Any
) -> AsyncIterator[Door]:
    app = house.app(**settings)

    @asynccontextmanager
    async def opening() -> AsyncIterator[App]:
        yield app

    config = uvicorn.Config(
        create_api(opening()),
        port=0,
        log_config=None,
        ws="none",
        timeout_graceful_shutdown=1,
        forwarded_allow_ips=trusted_proxies,
    )
    server = uvicorn.Server(config)
    serving = asyncio.create_task(server.serve())
    while not server.started:  # noqa: ASYNC110  # uvicorn has no event for it
        await asyncio.sleep(0.005)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10) as http:
            yield Door(house, http, app)
    finally:
        server.should_exit = True
        await serving


@pytest.fixture
async def door(house: House) -> AsyncIterator[Door]:
    async with serve(house) as door:
        yield door
