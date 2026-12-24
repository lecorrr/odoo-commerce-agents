from datetime import timedelta

from commerce_hub.contracts import (
    Author,
    Button,
    Channel,
    Delivery,
    Greeting,
    Handler,
    HandoffReason,
)
from commerce_hub.store.database import Database
from tests.clock import Clock

TELEGRAM = Channel.TELEGRAM


async def test_a_customer_has_one_conversation_per_channel(
    database: Database, clock: Clock
) -> None:
    async with database.transaction() as tx:
        first = await tx.conversations.open_for(TELEGRAM, "42", "Олена", clock())
        again = await tx.conversations.open_for(TELEGRAM, "42", None, clock())
        other = await tx.conversations.open_for(Channel.WEB, "42", None, clock())
    assert again.id == first.id != other.id
    assert (again.customer_name, again.handler, again.revision) == ("Олена", Handler.ASSISTANT, 1)


async def test_the_reason_of_a_handover_stays_while_people_have_the_chat(
    database: Database, clock: Clock
) -> None:
    async with database.transaction() as tx:
        chat = await tx.conversations.open_for(TELEGRAM, "42", None, clock())
        waiting = await tx.conversations.move(
            chat,
            Handler.WAITING,
            None,
            handoff=(HandoffReason.COMPLAINT, "Подерта палатка", clock()),
        )
        taken = await tx.conversations.move(waiting, Handler.OPERATOR, None)
        returned = await tx.conversations.move(taken, Handler.ASSISTANT, None)
    assert (waiting.handler, waiting.handoff_reason) == (Handler.WAITING, HandoffReason.COMPLAINT)
    assert (taken.handoff_reason, taken.handoff_summary) == (
        HandoffReason.COMPLAINT,
        "Подерта палатка",
    )
    assert (returned.handoff_reason, returned.handoff_at) == (None, None)
    assert [waiting.revision, taken.revision, returned.revision] == [2, 3, 4]


async def test_a_new_episode_has_an_empty_history(database: Database, clock: Clock) -> None:
    async with database.transaction() as tx:
        chat = await tx.conversations.open_for(TELEGRAM, "42", None, clock())
        await tx.messages.add(chat.id, Author.CUSTOMER, "Є намет?", at=clock())
        await tx.conversations.mark_greeted(chat)
        greeted = await tx.conversations.get(chat.id)
        clock.advance(days=3)
        chat = await tx.conversations.move(
            chat, Handler.CLOSED, Greeting.INTRODUCTION, new_episode_at=clock()
        )
        await tx.messages.add(chat.id, Author.CUSTOMER, "Це знову я", at=clock())
        history = await tx.messages.since(chat.id, chat.episode_started_at, 50)
    assert [message.text for message in history] == ["Це знову я"]
    assert greeted is not None
    assert (greeted.greeting, chat.greeting) == (None, Greeting.INTRODUCTION)


async def test_the_history_is_the_newest_messages_in_order(
    database: Database, clock: Clock
) -> None:
    async with database.transaction() as tx:
        chat = await tx.conversations.open_for(TELEGRAM, "42", None, clock())
        for number in range(5):
            await tx.messages.add(chat.id, Author.CUSTOMER, str(number), at=clock())
        newest = await tx.messages.since(chat.id, chat.episode_started_at - timedelta(1), 3)
        rest = await tx.messages.after(chat.id, newest[0].seq, 50)
    assert [message.text for message in newest] == ["2", "3", "4"]
    assert [message.text for message in rest] == ["3", "4"]


async def test_an_event_counts_once(database: Database) -> None:
    async with database.transaction() as tx:
        assert await tx.messages.is_new_event(TELEGRAM, "1001")
        assert not await tx.messages.is_new_event(TELEGRAM, "1001")
        assert await tx.messages.is_new_event(Channel.INSTAGRAM, "1001")


async def test_messages_leave_in_the_order_they_were_written(
    database: Database, clock: Clock
) -> None:
    async with database.transaction() as tx:
        chat = await tx.conversations.open_for(TELEGRAM, "42", None, clock())
        await tx.messages.add(chat.id, Author.CUSTOMER, "Є намет?", at=clock())
        buttons = (Button(title="Так", action="confirm:1"),)
        await tx.messages.add(chat.id, Author.ASSISTANT, "Є", at=clock(), buttons=buttons)
        await tx.messages.add(chat.id, Author.OPERATOR, "І ще один", at=clock())
        first = await tx.messages.next_to_send(chat.id)
        assert first is not None
        assert (first.text, first.buttons, first.delivery) == ("Є", buttons, Delivery.QUEUED)
        await tx.messages.mark_sent(first)
        second = await tx.messages.next_to_send(chat.id)
        assert second is not None
        await tx.messages.mark_failed(second, "the customer blocked the bot")
        assert await tx.messages.next_to_send(chat.id) is None


async def test_what_a_person_sent_from_the_messenger_is_not_sent_again(
    database: Database, clock: Clock
) -> None:
    async with database.transaction() as tx:
        chat = await tx.conversations.open_for(Channel.INSTAGRAM, "42", None, clock())
        message = await tx.messages.add(
            chat.id, Author.OPERATOR, "Відповідаю сам", at=clock(), already_sent=True
        )
        assert message.delivery is Delivery.SENT
        assert await tx.messages.next_to_send(chat.id) is None


async def test_the_window_for_replies_starts_when_the_customer_wrote(
    database: Database, clock: Clock
) -> None:
    async with database.transaction() as tx:
        chat = await tx.conversations.open_for(Channel.INSTAGRAM, "42", None, clock())
        message = await tx.messages.add(chat.id, Author.CUSTOMER, "Привіт", at=clock())
        hours_ago = clock() - timedelta(hours=5)  # the notification came late
        chat = await tx.conversations.customer_wrote(chat, message, hours_ago)
        assert (chat.last_customer_seq, chat.last_customer_at) == (message.seq, hours_ago)
        assert await tx.messages.from_customer_since(chat.id, clock()) == 1
        assert await tx.messages.from_customer_since(chat.id, clock() + timedelta(1)) == 0


async def test_a_change_made_while_the_mirror_was_talking_is_sent_next(
    database: Database, clock: Clock
) -> None:
    async with database.transaction() as tx:
        chat = await tx.conversations.open_for(TELEGRAM, "42", None, clock())
        message = await tx.messages.add(chat.id, Author.ASSISTANT, "Є", at=clock())
    async with database.transaction() as tx:
        seen = await tx.conversations.unmirrored(chat.id, 200)
        assert seen is not None
        assert [m.delivery for m, _ in seen.messages] == [Delivery.QUEUED]
    async with database.transaction() as tx:  # the message is sent before the mirror is done
        await tx.messages.mark_sent(message)
    async with database.transaction() as tx:
        await tx.conversations.mark_mirrored(seen)
        left = await tx.conversations.unmirrored(chat.id, 200)
        assert left is not None
        assert [m.delivery for m, _ in left.messages] == [Delivery.SENT]
        await tx.conversations.mark_mirrored(left)
        assert await tx.conversations.unmirrored(chat.id, 200) is None


async def test_old_conversations_are_forgotten_whole(database: Database, clock: Clock) -> None:
    async with database.transaction() as tx:
        old = await tx.conversations.open_for(TELEGRAM, "old", None, clock())
        message = await tx.messages.add(old.id, Author.CUSTOMER, "Привіт", at=clock())
        await tx.conversations.customer_wrote(old, message, clock())
        clock.advance(days=400)
        new = await tx.conversations.open_for(TELEGRAM, "new", None, clock())
        message = await tx.messages.add(new.id, Author.CUSTOMER, "Привіт", at=clock())
        await tx.conversations.customer_wrote(new, message, clock())
        assert await tx.conversations.forget_older_than(clock() - timedelta(days=365), 100) == 1
        assert await tx.conversations.find(TELEGRAM, "old") is None
        assert await tx.conversations.find(TELEGRAM, "new") is not None
        assert await tx.messages.after(old.id, 0, 10) == []
