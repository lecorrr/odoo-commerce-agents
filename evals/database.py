"""A database of its own for a run, gone when the run is over. The tests use it too."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict

from commerce_hub.store import migrate


@contextmanager
def temporary_database(server: str) -> Iterator[str]:
    """Its address, with the hub's tables in it."""
    name = f"hub_{uuid4().hex[:12]}"
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(f"CREATE DATABASE {name}")
    try:
        parts = {**conninfo_to_dict(server), "name": name}
        url = "postgresql://{user}:{password}@{host}:{port}/{name}".format(**parts)
        migrate.upgrade(url)
        yield url
    finally:
        with psycopg.connect(server, autocommit=True) as connection:
            connection.execute(f"DROP DATABASE {name} WITH (FORCE)")
