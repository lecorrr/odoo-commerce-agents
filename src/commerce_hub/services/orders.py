"""From the customer's yes to an order in the back office."""

from uuid import UUID

from commerce_hub.contracts import HandoffReason, Proposal
from commerce_hub.core import letters
from commerce_hub.ports import BackOffice
from commerce_hub.services.desk import Desk
from commerce_hub.services.notices import tell_team
from commerce_hub.store.database import Database
from commerce_hub.store.jobs import Job
from commerce_hub.store.orders import ProposalState

_SLOW_AFTER_ATTEMPT = 2


class Orders:
    def __init__(
        self, database: Database, desk: Desk, office: BackOffice, *, news_come_here: bool
    ) -> None:
        """news_come_here is False when the back office does not say what becomes of an order."""
        self._database = database
        self._desk = desk
        self._office = office
        self._news_come_here = news_come_here

    async def run(self, job: Job) -> None:
        proposal = await self._confirmed(UUID(job.payload["proposal"]))
        if proposal is None:
            return
        if job.attempts == _SLOW_AFTER_ATTEMPT + 1:
            await self._tell(proposal, letters.order_delayed())
        placed = await self._office.place_order(proposal)
        async with self._database.transaction() as tx:
            if chat := await tx.conversations.lock(proposal.conversation_id):
                await tx.proposals.placed(proposal.id, placed.number)
                text = letters.order_received(placed.number, news_come_here=self._news_come_here)
                await self._desk.say(tx, chat, text)

    async def give_up(self, job: Job, error: str) -> None:
        proposal = await self._confirmed(UUID(job.payload["proposal"]))
        if proposal is None:
            return
        async with self._database.transaction() as tx:
            if chat := await tx.conversations.lock(proposal.conversation_id):
                await tx.proposals.failed(proposal.id)
                await self._desk.say(tx, chat, letters.order_failed())
                summary = (
                    "Клієнт підтвердив замовлення, але воно не записалося. Оформіть його вручну.\n"
                    f"{letters.proposal(proposal)}\nПомилка: {error}"
                )
                await self._desk.hand_over(
                    tx, chat, HandoffReason.ASSISTANT_FAILED, summary, silently=True
                )
                # When a person has the chat already, the summary is not shown to them, and the
                # customer has been promised that somebody knows. So this is told in any case.
                goods = "; ".join(f"{line.name} × {line.quantity}" for line in proposal.lines)
                await tell_team(
                    tx,
                    "order_failed",
                    "Замовлення клієнта не записалося. Оформіть його вручну",
                    {
                        "conversation": str(chat.id),
                        "channel": chat.channel.value,
                        "goods": goods,
                        "error": error,
                    },
                )

    async def _confirmed(self, proposal_id: UUID) -> Proposal | None:
        async with self._database.transaction() as tx:
            stored = await tx.proposals.get(proposal_id)
        return stored.proposal if stored and stored.state is ProposalState.CONFIRMED else None

    async def _tell(self, proposal: Proposal, text: str) -> None:
        async with self._database.transaction() as tx:
            if chat := await tx.conversations.lock(proposal.conversation_id):
                await self._desk.say(tx, chat, text)
