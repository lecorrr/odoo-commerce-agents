"""Conversations and their messages."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from psycopg.types.json import Jsonb

from commerce_hub.contracts import (
    Author,
    Button,
    Channel,
    Conversation,
    Delivery,
    Greeting,
    Handler,
    HandoffReason,
    Message,
)
from commerce_hub.store.connection import Connection

_CONVERSATION = """
    id, channel, chat_id, customer_name, customer_phone, handler, revision, handoff_reason,
    handoff_summary, handoff_at, episode_started_at, greeting, last_customer_seq, last_customer_at,
    answered_seq
"""
_MESSAGE = "id, seq, conversation_id, author, text, buttons, delivery, error, created_at"


async def _tell_the_chat(connection: Connection, conversation_id: UUID) -> None:
    """Whoever shows this conversation should look again. It is sent when the transaction ends."""
    await connection.execute("SELECT pg_notify('hub', %s)", (f"message:{conversation_id}",))


@dataclass(frozen=True, slots=True)
class Unmirrored:
    """What the back office has not seen, with the versions to mark once it has."""

    conversation: Conversation
    version: int
    messages: tuple[tuple[Message, int], ...]


class Conversations:
    """Every method that changes a conversation expects its row to be locked by this transaction:
    by open_for or by lock.
    """

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def open_for(
        self, channel: Channel, chat_id: str, customer_name: str | None, at: datetime
    ) -> Conversation:
        """The conversation of this customer, made if there was none, and locked."""
        cursor = await self._connection.execute(
            f"""
            INSERT INTO conversations (channel, chat_id, customer_name, episode_started_at)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT conversations_one_per_chat DO UPDATE
                SET customer_name = coalesce(excluded.customer_name, conversations.customer_name)
            RETURNING {_CONVERSATION}
            """,
            (channel, chat_id, customer_name, at),
        )
        return Conversation.model_validate(await cursor.fetchone())

    async def lock(self, conversation_id: UUID) -> Conversation | None:
        return await self._one("id = %s FOR UPDATE", (conversation_id,))

    async def get(self, conversation_id: UUID) -> Conversation | None:
        """Without the lock, for reading only."""
        return await self._one("id = %s", (conversation_id,))

    async def find(self, channel: Channel, chat_id: str) -> Conversation | None:
        return await self._one("channel = %s AND chat_id = %s", (channel, chat_id))

    async def customer_wrote(
        self, conversation: Conversation, message: Message, sent_at: datetime
    ) -> Conversation:
        """The channel's own time counts here, because its window for replies starts from it."""
        cursor = await self._connection.execute(
            "UPDATE conversations SET last_customer_seq = %s, last_customer_at = %s,"
            f" changed = changed + 1 WHERE id = %s RETURNING {_CONVERSATION}",
            (message.seq, sent_at, conversation.id),
        )
        return Conversation.model_validate(await cursor.fetchone())

    async def move(
        self,
        conversation: Conversation,
        handler: Handler,
        greeting: Greeting | None,
        *,
        handoff: tuple[HandoffReason, str | None, datetime] | None = None,
        new_episode_at: datetime | None = None,
    ) -> Conversation:
        """Another one answers from now on. The reason of a hand-over stays while people have it."""
        reason, summary, at = handoff or (None, None, None)
        keeps_reason = handoff is None and handler is Handler.OPERATOR
        cursor = await self._connection.execute(
            f"""
            UPDATE conversations SET
                handler = %(handler)s,
                revision = revision + 1,
                changed = changed + 1,
                handoff_reason = CASE WHEN %(keep)s THEN handoff_reason ELSE %(reason)s END,
                handoff_summary = CASE WHEN %(keep)s THEN handoff_summary ELSE %(summary)s END,
                handoff_at = CASE WHEN %(keep)s THEN handoff_at ELSE %(at)s END,
                episode_started_at = coalesce(%(episode)s, episode_started_at),
                greeting = %(greeting)s
            WHERE id = %(id)s
            RETURNING {_CONVERSATION}
            """,
            {
                "id": conversation.id,
                "handler": handler,
                "greeting": greeting,
                "keep": keeps_reason,
                "reason": reason,
                "summary": summary,
                "at": at,
                "episode": new_episode_at,
            },
        )
        moved = Conversation.model_validate(await cursor.fetchone())
        await _tell_the_chat(self._connection, conversation.id)
        return moved

    async def mark_greeted(self, conversation: Conversation) -> None:
        await self._connection.execute(
            "UPDATE conversations SET greeting = NULL WHERE id = %s", (conversation.id,)
        )

    async def mark_answered(self, conversation: Conversation, seq: int) -> None:
        await self._connection.execute(
            "UPDATE conversations SET answered_seq = greatest(answered_seq, %s) WHERE id = %s",
            (seq, conversation.id),
        )

    async def wants_no_answer(self, before: Conversation) -> None:
        """The newest message was not a question. Those that waited before it still wait."""
        if before.has_unanswered:
            await self._connection.execute(
                "UPDATE conversations SET last_customer_seq = %s WHERE id = %s",
                (before.last_customer_seq, before.id),
            )
            return
        await self._connection.execute(
            "UPDATE conversations SET answered_seq = greatest(answered_seq, last_customer_seq)"
            " WHERE id = %s",
            (before.id,),
        )

    async def remember_phone(self, conversation: Conversation, phone: str) -> Conversation:
        cursor = await self._connection.execute(
            "UPDATE conversations SET customer_phone = %s, changed = changed + 1"
            f" WHERE id = %s RETURNING {_CONVERSATION}",
            (phone, conversation.id),
        )
        return Conversation.model_validate(await cursor.fetchone())

    async def unmirrored(self, conversation_id: UUID, limit: int) -> Unmirrored | None:
        """One consistent look at what changed. No lock: a later change gets a higher version."""
        cursor = await self._connection.execute(
            f"SELECT {_CONVERSATION}, changed, mirrored FROM conversations WHERE id = %s",
            (conversation_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        cursor = await self._connection.execute(
            f"SELECT {_MESSAGE}, changed FROM messages"
            " WHERE conversation_id = %s AND mirrored < changed ORDER BY seq LIMIT %s",
            (conversation_id, limit),
        )
        messages = await cursor.fetchall()
        if row["mirrored"] >= row["changed"] and not messages:
            return None
        return Unmirrored(
            Conversation.model_validate(row),
            row["changed"],
            tuple((Message.model_validate(message), message["changed"]) for message in messages),
        )

    async def mark_mirrored(self, seen: Unmirrored) -> None:
        await self._connection.execute(
            "UPDATE conversations SET mirrored = %s WHERE id = %s AND mirrored < %s",
            (seen.version, seen.conversation.id, seen.version),
        )
        async with self._connection.cursor() as cursor:
            await cursor.executemany(
                "UPDATE messages SET mirrored = %s WHERE id = %s",
                [(version, message.id) for message, version in seen.messages],
            )

    async def forget_older_than(self, moment: datetime, limit: int) -> int:
        """Delete conversations that ended long ago, with all their messages and traces."""
        cursor = await self._connection.execute(
            # Somebody who pressed the button «start» and wrote nothing has only the first time.
            "DELETE FROM conversations WHERE id IN (SELECT id FROM conversations"
            " WHERE coalesce(last_customer_at, episode_started_at) < %s LIMIT %s)",
            (moment, limit),
        )
        return cursor.rowcount

    async def _one(self, condition: str, values: tuple[object, ...]) -> Conversation | None:
        cursor = await self._connection.execute(
            f"SELECT {_CONVERSATION} FROM conversations WHERE {condition}", values
        )
        row = await cursor.fetchone()
        return Conversation.model_validate(row) if row else None


class Messages:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def is_new_event(self, source: str, event_id: str) -> bool:
        """True once for an event of a channel or a marketplace, however often it is sent."""
        cursor = await self._connection.execute(
            "INSERT INTO inbound_events (source, event_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (source, event_id),
        )
        return cursor.rowcount == 1

    async def add(
        self,
        conversation_id: UUID,
        author: Author,
        text: str,
        *,
        at: datetime,
        buttons: Sequence[Button] = (),
        message_id: UUID | None = None,
        already_sent: bool = False,
    ) -> Message:
        delivery = Delivery.SENT if already_sent else Delivery.QUEUED
        if author is Author.CUSTOMER:
            delivery = Delivery.RECEIVED
        cursor = await self._connection.execute(
            f"""
            INSERT INTO messages (id, conversation_id, author, text, buttons, delivery, created_at)
            VALUES (coalesce(%s, uuidv7()), %s, %s, %s, %s, %s, %s)
            RETURNING {_MESSAGE}
            """,
            (
                message_id,
                conversation_id,
                author,
                text,
                Jsonb([button.model_dump() for button in buttons]),
                delivery,
                at,
            ),
        )
        message = Message.model_validate(await cursor.fetchone())
        await _tell_the_chat(self._connection, conversation_id)
        return message

    async def since(self, conversation_id: UUID, moment: datetime, limit: int) -> list[Message]:
        """The newest messages of an episode, oldest first."""
        cursor = await self._connection.execute(
            f"SELECT {_MESSAGE} FROM messages WHERE conversation_id = %s AND created_at >= %s"
            " ORDER BY seq DESC LIMIT %s",
            (conversation_id, moment, limit),
        )
        return [Message.model_validate(row) for row in reversed(await cursor.fetchall())]

    async def last_of_the_shop(self, conversation_id: UUID, limit: int) -> list[Message]:
        """The newest messages that the customer did not write, the last one first."""
        cursor = await self._connection.execute(
            f"SELECT {_MESSAGE} FROM messages WHERE conversation_id = %s AND author <> 'customer'"
            " ORDER BY seq DESC LIMIT %s",
            (conversation_id, limit),
        )
        return [Message.model_validate(row) for row in await cursor.fetchall()]

    async def last_word_of_a_person(self, conversation_id: UUID) -> datetime | None:
        cursor = await self._connection.execute(
            "SELECT max(created_at) AS said_at FROM messages"
            " WHERE conversation_id = %s AND author = 'operator'",
            (conversation_id,),
        )
        row = await cursor.fetchone()
        return row["said_at"] if row else None

    async def after(self, conversation_id: UUID, seq: int, limit: int) -> list[Message]:
        cursor = await self._connection.execute(
            f"SELECT {_MESSAGE} FROM messages WHERE conversation_id = %s AND seq > %s"
            " ORDER BY seq LIMIT %s",
            (conversation_id, seq, limit),
        )
        return [Message.model_validate(row) for row in await cursor.fetchall()]

    async def from_customer_since(self, conversation_id: UUID, moment: datetime) -> int:
        cursor = await self._connection.execute(
            "SELECT count(*) AS number FROM messages"
            " WHERE conversation_id = %s AND author = 'customer' AND created_at >= %s",
            (conversation_id, moment),
        )
        row = await cursor.fetchone()
        return int(row["number"]) if row else 0

    async def next_to_send(self, conversation_id: UUID) -> Message | None:
        cursor = await self._connection.execute(
            f"SELECT {_MESSAGE} FROM messages"
            " WHERE conversation_id = %s AND delivery = 'queued' ORDER BY seq LIMIT 1",
            (conversation_id,),
        )
        row = await cursor.fetchone()
        return Message.model_validate(row) if row else None

    async def mark_sent(self, message: Message) -> None:
        await self._set_delivery(message, Delivery.SENT, None)

    async def mark_failed(self, message: Message, error: str) -> None:
        await self._set_delivery(message, Delivery.FAILED, error)

    async def _set_delivery(self, message: Message, state: Delivery, error: str | None) -> None:
        await self._connection.execute(
            "UPDATE messages SET delivery = %s, error = %s, changed = changed + 1 WHERE id = %s",
            (state, error, message.id),
        )

    async def forget_events_older_than(self, moment: datetime) -> int:
        cursor = await self._connection.execute(
            "DELETE FROM inbound_events WHERE received_at < %s", (moment,)
        )
        return cursor.rowcount
