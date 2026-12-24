"""The pool, against a server that is restarted under it."""

import asyncio

import psycopg

from commerce_hub.store.database import Database


async def test_connections_that_died_with_the_server_cost_no_request(database_url: str) -> None:
    """After a restart of PostgreSQL every connection in the pool is dead, and nobody told it."""
    database = Database(database_url, connections=3)
    await database.open()
    try:
        async with (
            database.transaction() as first,
            database.transaction() as second,
            database.transaction() as third,
        ):
            ours = [tx.connection.info.backend_pid for tx in (first, second, third)]
        async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as other:
            for pid in ours:
                await other.execute("SELECT pg_terminate_backend(%s, 5000)", (pid,))
        await asyncio.gather(*(database.check() for _ in ours))
    finally:
        await database.close()
