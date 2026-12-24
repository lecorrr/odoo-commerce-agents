"""The pool of connections, and a transaction with everything that can be done inside it."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from pgvector.psycopg import register_vector_async
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from commerce_hub.store.catalogue import Catalogue, Cursors, Knowledge
from commerce_hub.store.connection import Connection
from commerce_hub.store.conversations import Conversations, Messages
from commerce_hub.store.exchange import Exchange
from commerce_hub.store.jobs import Jobs
from commerce_hub.store.orders import Proposals, Traces
from commerce_hub.store.statistics import Statistics


@dataclass(slots=True)
class Transaction:
    """Everything done through it is stored together or not at all."""

    connection: Connection
    conversations: Conversations = field(init=False)
    messages: Messages = field(init=False)
    jobs: Jobs = field(init=False)
    proposals: Proposals = field(init=False)
    traces: Traces = field(init=False)
    catalogue: Catalogue = field(init=False)
    knowledge: Knowledge = field(init=False)
    cursors: Cursors = field(init=False)
    exchange: Exchange = field(init=False)
    statistics: Statistics = field(init=False)

    def __post_init__(self) -> None:
        self.conversations = Conversations(self.connection)
        self.messages = Messages(self.connection)
        self.jobs = Jobs(self.connection)
        self.proposals = Proposals(self.connection)
        self.traces = Traces(self.connection)
        self.catalogue = Catalogue(self.connection)
        self.knowledge = Knowledge(self.connection)
        self.cursors = Cursors(self.connection)
        self.exchange = Exchange(self.connection)
        self.statistics = Statistics(self.connection)


class Database:
    def __init__(self, url: str, *, connections: int = 10) -> None:
        self.url = url
        self._pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
            url,
            min_size=1,
            max_size=connections,
            timeout=10,
            open=False,
            configure=_configure,
            # After a restart of the server each dead connection would cost a customer's request.
            check=AsyncConnectionPool.check_connection,
            kwargs={
                "row_factory": dict_row,
                "application_name": "commerce-hub",
                # A query that hangs would hold its connection and its locks for ever.
                "options": "-c statement_timeout=15s -c idle_in_transaction_session_timeout=60s",
            },
        )

    async def open(self) -> None:
        await self._pool.open(wait=True, timeout=10)

    async def close(self) -> None:
        await self._pool.close()

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Transaction]:
        async with self._pool.connection() as connection:
            yield Transaction(connection)

    async def check(self) -> None:
        """Raise unless the database answers."""
        async with self._pool.connection() as connection:
            await connection.execute("SELECT 1")


async def _configure(connection: Connection) -> None:
    await register_vector_async(connection)
    await connection.commit()
