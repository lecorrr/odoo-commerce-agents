"""The exchange with 1C: it uploads goods, prices and stock, and takes the orders away.

1C runs the conversation and repeats it from the start after any failure, so each step here is
either safe to repeat or finished as a whole.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from commerce_hub.core import commerceml
from commerce_hub.errors import BadExchange, Refused
from commerce_hub.ports import ShopSystem
from commerce_hub.services.desk import Now
from commerce_hub.services.notices import ONE_NOTICE_PER, tell_team
from commerce_hub.store.database import Database
from commerce_hub.store.exchange import ExchangeFile
from commerce_hub.store.jobs import Job

log = logging.getLogger(__name__)
LARGEST_FILE = 64 * 1024 * 1024
ORDERS_GIVEN = "onec_orders:"  # names of the cursors that keep which orders 1C was given
_ROWS_AT_ONCE = 500
_PROBLEMS_SHOWN = 20


class OneC:
    def __init__(
        self, database: Database, system: ShopSystem, now: Now, *, price_type: str
    ) -> None:
        self._database = database
        self._system = system
        self._now = now
        self._price_type = price_type

    async def upload(self, session: str, name: str, piece: bytes) -> None:
        async with self._database.transaction() as tx:
            size = await tx.exchange.append(session, name, piece)
            if size > LARGEST_FILE:
                raise BadExchange(f"{name} is larger than {LARGEST_FILE // 1024 // 1024} MB")

    async def import_file(self, session: str, name: str) -> ExchangeFile:
        """1C asks this again and again until the file is done. The first time starts the work."""
        async with self._database.transaction() as tx:
            file = await tx.exchange.find(session, name)
            if file is None:
                raise BadExchange(f"{name} was not uploaded")
            if await tx.exchange.mark_queued(file):
                await tx.jobs.add("onec_import", f"onec:{session}", {"file": str(file.id)})
        return file

    async def run(self, job: Job) -> None:
        async with self._database.transaction() as tx:
            file = await tx.exchange.get(UUID(job.payload["file"]))
            content = await tx.exchange.content(file) if file else b""
        if file is None or file.state != "queued":
            return
        # A file of 64 MB is read for seconds. In a thread it does not stop everything else.
        root = await asyncio.to_thread(commerceml.parse, content)
        products, bad_products = commerceml.products(root)
        offers, bad_offers = commerceml.offers(root, self._price_type)
        problems = [
            *bad_products,
            *await self._send(file, self._system.import_products, products),
            *bad_offers,
            *await self._send(file, self._system.import_offers, offers),
        ]
        async with self._database.transaction() as tx:
            await tx.exchange.close(file, None)
            if problems:
                await tell_team(
                    tx,
                    "onec_problems",
                    f"1С: {file.name}, не прийнято рядків: {len(problems)}",
                    {"problems": problems[:_PROBLEMS_SHOWN]},
                )

    async def give_up(self, job: Job, error: str) -> None:
        """1C gets the reason at its next question and shows it to whoever looks after it."""
        async with self._database.transaction() as tx:
            if file := await tx.exchange.get(UUID(job.payload["file"])):
                await tx.exchange.close(file, error[:500])
                await tell_team(
                    tx,
                    "onec_failed",
                    f"1С: файл {file.name} не прийнято",
                    {"error": error},
                    at_most_every=ONE_NOTICE_PER,
                )

    async def orders(self, session: str) -> bytes:
        """What 1C has not taken yet. Which orders those were is kept until it says «success»."""
        documents = await self._system.orders_for_1c()
        async with self._database.transaction() as tx:
            ids = [document["id"] for document in documents]
            await tx.cursors.move(_given_to(session), json.dumps(ids))
        return commerceml.orders(documents, self._now())

    async def orders_taken(self, session: str) -> None:
        async with self._database.transaction() as tx:
            given = await tx.cursors.get(_given_to(session))
        if ids := json.loads(given or "[]"):
            await self._system.orders_taken_by_1c(session, ids)
        async with self._database.transaction() as tx:
            await tx.cursors.forget(_given_to(session))

    async def _send(
        self,
        file: ExchangeFile,
        take: Callable[[str, list[dict[str, Any]]], Awaitable[list[str]]],
        rows: list[dict[str, Any]],
    ) -> list[str]:
        problems = []
        for batch in commerceml.in_batches(rows, _ROWS_AT_ONCE):
            try:
                problems += await take(file.session, batch)
            except Refused as error:
                raise BadExchange(f"{file.name}: {error}") from error
        return problems


def _given_to(session: str) -> str:
    return ORDERS_GIVEN + session
