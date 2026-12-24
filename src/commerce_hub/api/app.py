"""The HTTP side of the hub."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from commerce_hub.api import onec, tools, webhooks, website
from commerce_hub.api.access import Doors
from commerce_hub.errors import BadExchange, HubError, Unavailable
from commerce_hub.wiring import VERSION, App

log = logging.getLogger(__name__)


def create_api(opening: AbstractAsyncContextManager[App]) -> FastAPI:
    @asynccontextmanager
    async def lifespan(api: FastAPI) -> AsyncIterator[None]:
        async with opening as app:
            api.state.app = app
            listener = asyncio.create_task(app.signals.run())
            log.info("the API of commerce hub %s is ready", VERSION)
            try:
                yield
            finally:
                listener.cancel()

    # The description of the API is for `make openapi` and not for visitors.
    api = FastAPI(
        title="Commerce hub",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    api.state.doors = Doors()
    for router in (webhooks.router, website.router, onec.router, tools.public, tools.router):
        api.include_router(router)
    api.add_exception_handler(HubError, _hub_error)
    return api


async def _hub_error(request: Request, error: Exception) -> JSONResponse:
    log.warning("%s %s: %s", request.method, request.url.path, error)
    if isinstance(error, BadExchange):
        return JSONResponse({"detail": str(error)}, 422)
    if isinstance(error, Unavailable):
        wait = round(error.retry_after or 5)
        return JSONResponse({"detail": "try again later"}, 503, {"Retry-After": str(wait)})
    return JSONResponse({"detail": "this did not work"}, 502)
