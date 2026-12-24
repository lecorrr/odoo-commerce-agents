"""Files that 1C sends in pieces."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from commerce_hub.store.connection import Connection


@dataclass(frozen=True, slots=True)
class ExchangeFile:
    id: UUID
    session: str
    name: str
    state: Literal["uploading", "queued", "done", "failed"]
    size: int
    error: str | None


class Exchange:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def append(self, session: str, name: str, content: bytes) -> int:
        """Add a piece and return the size of the whole file so far.

        1C repeats an exchange from its first file, and a name that was already worked through
        starts again from nothing.
        """
        await self._connection.execute(
            "DELETE FROM exchange_files WHERE session = %s AND name = %s AND state <> 'uploading'",
            (session, name),
        )
        cursor = await self._connection.execute(
            """
            INSERT INTO exchange_files (session, name, size) VALUES (%s, %s, %s)
            ON CONFLICT ON CONSTRAINT exchange_files_one_per_name
                DO UPDATE SET size = exchange_files.size + excluded.size
            RETURNING id, size
            """,
            (session, name, len(content)),
        )
        row = await cursor.fetchone()
        if row is None:
            raise RuntimeError("an insert that always returns a row returned none")
        await self._connection.execute(
            "INSERT INTO exchange_chunks (file_id, position, content)"
            " SELECT %s, count(*), %s FROM exchange_chunks WHERE file_id = %s",
            (row["id"], content, row["id"]),
        )
        return int(row["size"])

    async def find(self, session: str, name: str) -> ExchangeFile | None:
        return await self._one("session = %s AND name = %s", (session, name))

    async def get(self, file_id: UUID) -> ExchangeFile | None:
        return await self._one("id = %s", (file_id,))

    async def content(self, file: ExchangeFile) -> bytes:
        cursor = await self._connection.execute(
            "SELECT content FROM exchange_chunks WHERE file_id = %s ORDER BY position", (file.id,)
        )
        return b"".join(row["content"] for row in await cursor.fetchall())

    async def mark_queued(self, file: ExchangeFile) -> bool:
        cursor = await self._connection.execute(
            "UPDATE exchange_files SET state = 'queued' WHERE id = %s AND state = 'uploading'",
            (file.id,),
        )
        return cursor.rowcount == 1

    async def close(self, file: ExchangeFile, error: str | None) -> None:
        """The outcome stays for 1C to ask about, the content is not needed any more."""
        await self._connection.execute(
            "UPDATE exchange_files SET state = %s, error = %s WHERE id = %s",
            ("failed" if error else "done", error, file.id),
        )
        await self._connection.execute("DELETE FROM exchange_chunks WHERE file_id = %s", (file.id,))

    async def forget_older_than(self, moment: datetime) -> int:
        cursor = await self._connection.execute(
            "DELETE FROM exchange_files WHERE created_at < %s", (moment,)
        )
        return cursor.rowcount

    async def _one(self, condition: str, values: tuple[object, ...]) -> ExchangeFile | None:
        cursor = await self._connection.execute(
            f"SELECT id, session, name, state, size, error FROM exchange_files WHERE {condition}",
            values,
        )
        row = await cursor.fetchone()
        return ExchangeFile(**row) if row else None
