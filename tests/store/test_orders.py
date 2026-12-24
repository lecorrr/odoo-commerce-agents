import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from commerce_hub.contracts import Channel, Conversation, OrderLine, Payment, Proposal
from commerce_hub.store.database import Database
from commerce_hub.store.orders import ProposalState, Trace
from tests.clock import Clock

DAY = timedelta(hours=24)


def proposal(conversation_id: UUID) -> Proposal:
    return Proposal(
        id=uuid4(),
        conversation_id=conversation_id,
        lines=(OrderLine(sku="TENT-2", name="Намет", quantity=2, price=Decimal("4200.00")),),
        first_name="Олена",
        last_name="Коваленко",
        phone="+380671234567",
        payment=Payment.PREPAID,
    )


async def chat(database: Database, name: str = "42") -> Conversation:
    async with database.transaction() as tx:
        now = datetime.now(tz=UTC)
        return await tx.conversations.open_for(Channel.WEB, name, None, now)


async def test_a_new_offer_takes_the_place_of_the_old_one(database: Database, clock: Clock) -> None:
    conversation = await chat(database)
    old, new = proposal(conversation.id), proposal(conversation.id)
    async with database.transaction() as tx:
        await tx.proposals.offer(old, clock())
        await tx.proposals.offer(new, clock())
        since = clock() - DAY
        assert not await tx.proposals.confirm(old.id, conversation.id, since=since, at=clock())
        assert await tx.proposals.confirmed_since(conversation.id, since) is None
        assert await tx.proposals.confirm(new.id, conversation.id, since=since, at=clock())
        assert await tx.proposals.confirmed_since(conversation.id, clock()) == new
        later = clock() + timedelta(seconds=1)
        assert await tx.proposals.confirmed_since(conversation.id, later) is None
        await tx.proposals.placed(new.id, "S00042")
        stored = await tx.proposals.get(new.id)
        assert stored is not None
        assert (stored.proposal, stored.state) == (new, ProposalState.PLACED)
        assert await tx.proposals.last_order(conversation.id) == "S00042"


async def test_an_offer_expires_and_belongs_to_one_conversation(
    database: Database, clock: Clock
) -> None:
    conversation, stranger = await chat(database), await chat(database, "43")
    offer = proposal(conversation.id)
    async with database.transaction() as tx:
        await tx.proposals.offer(offer, clock())
        since = clock() - DAY
        assert not await tx.proposals.confirm(offer.id, stranger.id, since=since, at=clock())
        clock.advance(hours=25)
        since = clock() - DAY
        assert not await tx.proposals.confirm(offer.id, conversation.id, since=since, at=clock())


async def test_two_presses_of_the_button_confirm_once(database: Database, clock: Clock) -> None:
    conversation = await chat(database)
    offer = proposal(conversation.id)
    async with database.transaction() as tx:
        await tx.proposals.offer(offer, clock())

    async def press() -> bool:
        async with database.transaction() as tx:
            return await tx.proposals.confirm(
                offer.id, conversation.id, since=clock() - DAY, at=clock()
            )

    assert sorted(await asyncio.gather(*(press() for _ in range(6)))) == [False] * 5 + [True]


async def test_the_money_spent_today(database: Database, clock: Clock) -> None:
    conversation = await chat(database)
    trace = Trace(conversation.id, "replied", "1", "m", [], 1000, 800, 50, Decimal("0.0123"), 900)
    async with database.transaction() as tx:
        await tx.traces.add(trace, clock() - timedelta(days=1))
        await tx.traces.add(trace, clock())
        await tx.traces.add(trace, clock())
        assert await tx.traces.spent_since(clock()) == Decimal("0.0246")
        assert await tx.traces.spent_since(clock() + timedelta(1)) == 0
        assert len(await tx.traces.of_conversation(conversation.id, 10)) == 3
        assert await tx.traces.forget_older_than(clock()) == 1
