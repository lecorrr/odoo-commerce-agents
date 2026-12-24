"""Orders that were offered to customers, and the traces of the assistant's answers."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from commerce_hub.contracts import Proposal
from commerce_hub.store.connection import Connection


class ProposalState(StrEnum):
    OFFERED = "offered"
    WITHDRAWN = "withdrawn"
    CONFIRMED = "confirmed"
    PLACED = "placed"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class StoredProposal:
    proposal: Proposal
    state: ProposalState
    order_number: str | None

    @property
    def is_confirmed(self) -> bool:
        """The customer said yes to it, whatever became of it later."""
        return self.state not in {ProposalState.OFFERED, ProposalState.WITHDRAWN}


class Proposals:
    """Callers hold the lock of the conversation."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def offer(self, proposal: Proposal, at: datetime) -> None:
        await self.withdraw(proposal.conversation_id)
        await self._connection.execute(
            "INSERT INTO proposals (id, conversation_id, body, created_at) VALUES (%s, %s, %s, %s)",
            (
                proposal.id,
                proposal.conversation_id,
                Jsonb(proposal.model_dump(mode="json")),
                at,
            ),
        )

    async def withdraw(self, conversation_id: UUID) -> None:
        await self._connection.execute(
            "UPDATE proposals SET state = 'withdrawn'"
            " WHERE conversation_id = %s AND state = 'offered'",
            (conversation_id,),
        )

    async def confirmed_since(self, conversation_id: UUID, moment: datetime) -> Proposal | None:
        """The newest order that the customer has said yes to from that moment on."""
        cursor = await self._connection.execute(
            "SELECT body FROM proposals WHERE conversation_id = %s AND confirmed_at >= %s"
            " ORDER BY confirmed_at DESC, id DESC LIMIT 1",
            (conversation_id, moment),
        )
        row = await cursor.fetchone()
        return Proposal.model_validate(row["body"]) if row else None

    async def confirm(
        self, proposal_id: UUID, conversation_id: UUID, *, since: datetime, at: datetime
    ) -> bool:
        """True once, for an open offer of this very conversation."""
        cursor = await self._connection.execute(
            "UPDATE proposals SET state = 'confirmed', confirmed_at = %s"
            " WHERE id = %s AND conversation_id = %s AND state = 'offered' AND created_at >= %s",
            (at, proposal_id, conversation_id, since),
        )
        return cursor.rowcount == 1

    async def get(self, proposal_id: UUID) -> StoredProposal | None:
        cursor = await self._connection.execute(
            "SELECT body, state, order_number FROM proposals WHERE id = %s", (proposal_id,)
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return StoredProposal(
            Proposal.model_validate(row["body"]), ProposalState(row["state"]), row["order_number"]
        )

    async def placed(self, proposal_id: UUID, order_number: str) -> None:
        await self._connection.execute(
            "UPDATE proposals SET state = 'placed', order_number = %s"
            " WHERE id = %s AND state = 'confirmed'",
            (order_number, proposal_id),
        )

    async def failed(self, proposal_id: UUID) -> None:
        await self._connection.execute(
            "UPDATE proposals SET state = 'failed' WHERE id = %s AND state = 'confirmed'",
            (proposal_id,),
        )

    async def last_order(self, conversation_id: UUID) -> str | None:
        """The number of the newest order made in this conversation."""
        cursor = await self._connection.execute(
            "SELECT order_number FROM proposals WHERE conversation_id = %s AND state = 'placed'"
            " ORDER BY created_at DESC, id DESC LIMIT 1",
            (conversation_id,),
        )
        row = await cursor.fetchone()
        return row["order_number"] if row else None


@dataclass(frozen=True, slots=True)
class Trace:
    conversation_id: UUID
    outcome: str
    prompt_version: str
    model: str
    steps: list[Any]
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost_usd: Decimal
    duration_ms: int


class Traces:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def add(self, trace: Trace, at: datetime) -> None:
        await self._connection.execute(
            """
            INSERT INTO turns (
                conversation_id, outcome, prompt_version, model, steps, input_tokens, cached_tokens,
                output_tokens, cost_usd, duration_ms, created_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                trace.conversation_id,
                trace.outcome,
                trace.prompt_version,
                trace.model,
                Jsonb(trace.steps),
                trace.input_tokens,
                trace.cached_tokens,
                trace.output_tokens,
                trace.cost_usd,
                trace.duration_ms,
                at,
            ),
        )

    async def spent_since(self, moment: datetime) -> Decimal:
        cursor = await self._connection.execute(
            "SELECT coalesce(sum(cost_usd), 0) AS spent FROM turns WHERE created_at >= %s",
            (moment,),
        )
        row = await cursor.fetchone()
        return Decimal(row["spent"]) if row else Decimal(0)

    async def of_conversation(self, conversation_id: UUID, limit: int) -> list[dict[str, Any]]:
        cursor = await self._connection.execute(
            "SELECT outcome, prompt_version, model, steps, input_tokens, cached_tokens,"
            " output_tokens, cost_usd, duration_ms, created_at FROM turns"
            " WHERE conversation_id = %s ORDER BY created_at DESC, id DESC LIMIT %s",
            (conversation_id, limit),
        )
        return await cursor.fetchall()

    async def forget_older_than(self, moment: datetime) -> int:
        cursor = await self._connection.execute(
            "DELETE FROM turns WHERE created_at < %s", (moment,)
        )
        return cursor.rowcount
