"""The type of a connection, named once."""

from psycopg import AsyncConnection
from psycopg.rows import DictRow

type Connection = AsyncConnection[DictRow]
