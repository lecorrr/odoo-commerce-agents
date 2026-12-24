"""Every rule of the schema is broken once, and the right constraint has to object."""

import re
from typing import Any

import psycopg
import pytest

from commerce_hub.store.database import Database

CONVERSATION = (
    "INSERT INTO conversations (id, channel, chat_id, episode_started_at)"
    " VALUES ('{id}', 'web', '{chat}', now())"
)
A = "019b5a00-0000-7000-8000-00000000000a"
B = "019b5a00-0000-7000-8000-00000000000b"
MESSAGE = "INSERT INTO messages (conversation_id, author, text, delivery, error) VALUES "
PROPOSAL = (
    "INSERT INTO proposals (id, conversation_id, body, state, order_number, confirmed_at) VALUES "
)
TURN = (
    "INSERT INTO turns (conversation_id, outcome, prompt_version, model, steps, input_tokens,"
    " cached_tokens, output_tokens, cost_usd, duration_ms) VALUES "
)
FILE = "INSERT INTO exchange_files (session, name, state, error) VALUES "

BROKEN: dict[str, str] = {
    "conversations_known_channel":
        "INSERT INTO conversations (channel, chat_id, episode_started_at)"
        " VALUES ('viber', '1', now())",
    "conversations_known_handler": f"UPDATE conversations SET handler = 'nobody' WHERE id = '{A}'",
    "conversations_known_greeting": f"UPDATE conversations SET greeting = 'hi' WHERE id = '{A}'",
    "conversations_one_per_chat": CONVERSATION.format(id=B, chat="a"),
    "conversations_handoff_has_a_reason":
        f"UPDATE conversations SET handoff_reason = 'complaint' WHERE id = '{A}'",
    "conversations_waiting_was_handed_over":
        f"UPDATE conversations SET handler = 'waiting' WHERE id = '{A}'",
    "messages_known_author": MESSAGE + f"('{A}', 'robot', 'x', 'sent', NULL)",
    "messages_text_is_not_empty_or_huge": MESSAGE + f"('{A}', 'assistant', '', 'sent', NULL)",
    "messages_known_delivery": MESSAGE + f"('{A}', 'assistant', 'x', 'lost', NULL)",
    "messages_received_from_the_customer_only":
        MESSAGE + f"('{A}', 'assistant', 'x', 'received', NULL)",
    "messages_error_when_failed": MESSAGE + f"('{A}', 'assistant', 'x', 'failed', NULL)",
    "messages_conversation_id_fkey": MESSAGE + f"('{B}', 'assistant', 'x', 'sent', NULL)",
    "inbound_events_once":
        "INSERT INTO inbound_events (source, event_id) VALUES ('web', '1'), ('web', '1')",
    "jobs_known_state": "INSERT INTO jobs (kind, lane, state) VALUES ('turn', 'a', 'lost')",
    "jobs_attempts_not_negative":
        "INSERT INTO jobs (kind, lane, attempts) VALUES ('turn', 'a', -1)",
    "jobs_locked_while_running":
        "INSERT INTO jobs (kind, lane, state) VALUES ('turn', 'a', 'running')",
    "jobs_error_when_failed": "INSERT INTO jobs (kind, lane, state) VALUES ('turn', 'a', 'failed')",
    "jobs_one_queued_per_key":
        "INSERT INTO jobs (kind, lane, key) VALUES ('turn', 'a', 'k'), ('turn', 'b', 'k')",
    "jobs_one_running_per_lane":
        "INSERT INTO jobs (kind, lane, state, locked_until) VALUES"
        " ('turn', 'a', 'running', now()), ('turn', 'a', 'running', now())",
    "proposals_known_state": PROPOSAL + f"('{B}', '{A}', '{{}}', 'lost', NULL, NULL)",
    "proposals_number_when_placed": PROPOSAL + f"('{B}', '{A}', '{{}}', 'placed', NULL, now())",
    "proposals_confirmed_before_placed":
        PROPOSAL + f"('{B}', '{A}', '{{}}', 'placed', 'S1', NULL)",
    "proposals_one_offered_per_conversation":
        PROPOSAL + f"('{A}', '{A}', '{{}}', 'offered', NULL, NULL),"
        f" ('{B}', '{A}', '{{}}', 'offered', NULL, NULL)",
    "turns_known_outcome": TURN + f"('{A}', 'lost', '1', 'm', '[]', 0, 0, 0, 0, 0)",
    "turns_counts_not_negative": TURN + f"('{A}', 'replied', '1', 'm', '[]', -1, 0, 0, 0, 0)",
    "exchange_files_known_state": FILE + "('s', 'import.xml', 'lost', NULL)",
    "exchange_files_one_per_name":
        FILE + "('s', 'import.xml', 'done', NULL), ('s', 'import.xml', 'done', NULL)",
    "exchange_files_error_when_failed": FILE + "('s', 'import.xml', 'failed', NULL)",
}  # fmt: skip


@pytest.mark.parametrize(("constraint", "statement"), BROKEN.items(), ids=BROKEN)
async def test_a_broken_rule_is_refused(
    database: Database, constraint: str, statement: str
) -> None:
    async with database.transaction() as tx:
        await tx.connection.execute(CONVERSATION.format(id=A, chat="a"))
    with pytest.raises(psycopg.errors.IntegrityError) as caught:
        async with database.transaction() as tx:
            await tx.connection.execute(statement)
    assert caught.value.diag.constraint_name == constraint


async def test_no_rule_is_without_a_test(database: Database) -> None:
    async with database.transaction() as tx:
        cursor = await tx.connection.execute(
            "SELECT conname FROM pg_constraint WHERE contype IN ('c', 'u', 'x')"
            " AND connamespace = 'public'::regnamespace"
            " UNION SELECT indexrelid::regclass::text FROM pg_index"
            " WHERE indisunique AND NOT indisprimary AND indpred IS NOT NULL"
            " AND indrelid::regclass::text !~ '^pg_'"
        )
        rows: list[dict[str, Any]] = await cursor.fetchall()
    names = {row["conname"] for row in rows}
    assert len(names) > 20
    assert names - set(BROKEN) == set()


async def test_every_foreign_key_has_an_index(database: Database) -> None:
    """PostgreSQL does not make one, and deleting a conversation would read whole tables."""
    async with database.transaction() as tx:
        cursor = await tx.connection.execute(
            """
            SELECT conrelid::regclass::text AS child, conname FROM pg_constraint AS fk
            WHERE contype = 'f' AND NOT EXISTS (
                SELECT 1 FROM pg_index
                WHERE indrelid = fk.conrelid AND (indkey::smallint[])[0] = fk.conkey[1]
                    AND indpred IS NULL
            )
            """
        )
        assert await cursor.fetchall() == []


async def test_times_have_a_zone_and_no_money_is_a_float(database: Database) -> None:
    async with database.transaction() as tx:
        cursor = await tx.connection.execute(
            "SELECT table_name, column_name, data_type FROM information_schema.columns"
            " WHERE table_schema = 'public' AND (data_type LIKE 'timestamp without%'"
            " OR data_type IN ('real', 'double precision', 'money'))"
        )
        assert await cursor.fetchall() == []


def test_the_names_say_which_table(database_url: str) -> None:
    assert database_url
    assert all(re.match(r"[a-z]+(_[a-z]+)+$", name) for name in BROKEN)
