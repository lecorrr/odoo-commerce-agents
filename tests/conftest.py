"""A real PostgreSQL for every test that touches the store.

On a laptop those tests are skipped without TEST_DATABASE_URL (make test-db starts one). In the
pipeline a missing database is a failure, because a skipped test looks like a passed one.
"""

import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime

import pytest

from commerce_hub.adapters.lemmas import UkrainianLemmatizer
from commerce_hub.store.database import Database
from evals.database import temporary_database
from tests.clock import Clock
from tests.house import House
from tests.http_stub import HttpStub

TABLES = (
    "conversations, messages, inbound_events, jobs, proposals, turns, products, articles,"
    " article_sections, cursors, exchange_files, exchange_chunks"
)


@pytest.fixture
def stub() -> Iterator[HttpStub]:
    server = HttpStub()
    server.start()
    yield server
    server.stop()
    assert server.unused == 0, "less was asked for than the test prepared"


@pytest.fixture
def clock() -> Clock:
    # Close to the real time, because the queue goes by the clock of the database.
    return Clock(datetime.now(tz=UTC).replace(microsecond=0))


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    server = os.environ.get("TEST_DATABASE_URL", "")
    if not server:
        if os.environ.get("CI"):
            pytest.fail("TEST_DATABASE_URL is not set in the pipeline")
        pytest.skip("set TEST_DATABASE_URL to run against a real PostgreSQL (make test-db)")
    with temporary_database(server) as url:
        yield url


@pytest.fixture(scope="session")
async def session_database(database_url: str) -> AsyncIterator[Database]:
    database = Database(database_url, connections=12)
    await database.open()
    yield database
    await database.close()


@pytest.fixture
async def database(session_database: Database) -> AsyncIterator[Database]:
    yield session_database
    async with session_database.transaction() as tx:
        await tx.connection.execute(f"TRUNCATE {TABLES}")


@pytest.fixture(scope="session")
def lemmatizer() -> UkrainianLemmatizer:
    return UkrainianLemmatizer()


@pytest.fixture
async def house(
    database: Database, clock: Clock, lemmatizer: UkrainianLemmatizer
) -> AsyncIterator[House]:
    house = House(database, clock, lemmatizer)
    await house.hub.queue.plan_routines()
    while await house.hub.queue.run_next(frozenset({"index_products", "index_articles"})):
        pass
    yield house
    assert house.model.script == [], "the model was asked less often than the test planned"
