"""Handing over to a person and back, with Odoo's inbox and without one."""

import asyncio
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest

from commerce_hub.contracts import AnsweredElsewhere, Author, Channel, Handler, HandoffReason
from commerce_hub.core import letters
from commerce_hub.errors import BadExchange, Refused, Unavailable
from tests.house import House

COMPLAINT = {"reason": "complaint", "summary": "Намет S00012 протікає, клієнтка просить заміну"}


async def test_a_complaint_goes_to_a_person_with_a_summary(house: House) -> None:
    house.model.calls("handoff_to_operator", **COMPLAINT)
    await house.ask("Намет протікає! Замовлення S00012")
    chat = await house.chat()
    assert chat.handler is Handler.WAITING
    assert "15\u00a0хвилин" in house.sender.texts[-1]
    copy = house.office.chats[chat.id]
    assert (copy.handler, copy.handoff_reason, copy.handoff_summary) == (
        Handler.WAITING,
        HandoffReason.COMPLAINT,
        COMPLAINT["summary"],
    )
    await house.ask("Ви тут?")  # no model answers now, and the person sees the message
    assert "Ви тут?" in [message.text for message in house.office.messages.values()]


async def test_a_person_answers_and_gives_the_chat_back(house: House) -> None:
    house.model.says("Вітаю!")
    await house.ask("Привіт")
    chat = await house.chat()
    message = uuid4()
    await house.odoo(
        "operator_message", conversation=chat.id, message=message, text="Це Марія. Заміню."
    )
    await house.work()
    assert house.sender.texts[-1] == "Це Марія. Заміню."
    assert house.office.messages[message].author is Author.OPERATOR
    assert (await house.chat()).handler is Handler.OPERATOR

    await house.odoo("give_back", conversation=chat.id)
    house.model.says("Ось що ми маємо.")
    await house.ask("А є пальники?")
    assert house.sender.texts[-2:] == [
        "Далі з вами знову помічник-програма.",
        "Ось що ми маємо.",
    ]
    # The assistant knows what the person promised, and that it was a person.
    assert "[менеджер] Це Марія. Заміню." in house.model.histories[-1][-2].text


async def test_instagram_hears_when_a_person_replies_after_more_than_a_day(house: House) -> None:
    house.model.says("Вітаю!")
    await house.ask("Привіт", channel=Channel.INSTAGRAM)
    chat = await house.chat(channel=Channel.INSTAGRAM)
    for hours in (23, 2):
        house.clock.advance(hours=hours)
        await house.odoo(
            "operator_message", conversation=chat.id, message=uuid4(), text=f"Ще {hours}"
        )
        await house.work()
    replies = zip(house.sender.texts, house.sender.late, strict=True)
    assert list(replies)[-2:] == [("Ще 23", False), ("Ще 2", True)]


async def test_a_question_left_open_is_answered_after_giving_back(house: House) -> None:
    house.model.calls("handoff_to_operator", **COMPLAINT)
    await house.ask("Покличте людину")
    await house.ask("А який у вас графік?")
    chat = await house.chat()
    await house.odoo("give_back", conversation=chat.id)
    house.model.says("Уточнюю графік.")
    await house.work()
    assert house.sender.texts[-1] == "Уточнюю графік."


async def test_closing_starts_from_a_clean_page(house: House) -> None:
    house.model.says("Вітаю!")
    await house.ask("Мій старий намет зіпсувався")
    house.clock.advance(minutes=1)
    await house.odoo("close", conversation=(await house.chat()).id)
    house.clock.advance(days=3)
    house.model.says("Вітаю знову!")
    await house.ask("Добрий день")
    assert "штучним інтелектом" in house.sender.texts[-2]
    assert len(house.model.histories[-1]) == 3
    assert "зіпсувався" not in str(house.model.histories[-1])


async def test_news_from_odoo_counts_once(house: House) -> None:
    house.model.says("Вітаю!")
    await house.ask("Привіт")
    chat, event = await house.chat(), uuid4()
    for _ in range(2):
        await house.odoo(
            "operator_message", event, conversation=chat.id, message=uuid4(), text="Вітаю"
        )
    await house.work()
    assert house.sender.texts.count("Вітаю") == 1


@pytest.mark.parametrize(
    ("kind", "payload", "problem"),
    [
        ("operator_mesage", {}, "unknown kind of event: operator_mesage"),
        ("operator_message", {"conversation": "x"}, "wrong conversation, message, text"),
        ("take_over", {}, "wrong conversation"),
        ("marketplace_cancelled", {"marketplace": "olx", "id": "1", "order": "S1"},
         "wrong marketplace, reason"),
    ],
)  # fmt: skip
async def test_news_that_make_no_sense_are_refused(
    house: House, kind: str, payload: dict[str, str], problem: str
) -> None:
    with pytest.raises(BadExchange, match=problem):
        await house.odoo(kind, None, **payload)
    assert (await house.jobs())[-1]["kind"] != "marketplace_action"


async def test_news_about_a_forgotten_conversation_are_ignored(house: House) -> None:
    await house.odoo("take_over", conversation=uuid4())
    await house.work()
    assert house.sender.sent == []


async def test_a_reply_from_the_messengers_own_inbox_stops_the_assistant(house: House) -> None:
    house.model.says("Вітаю!")
    await house.ask("Привіт", channel=Channel.INSTAGRAM)
    answer = AnsweredElsewhere(
        channel=Channel.INSTAGRAM,
        chat_id="42",
        event_id="m1",
        text="Пишу з телефону",
        sent_at=house.clock(),
    )
    await house.hub.intake.answered_elsewhere(answer)
    await house.hub.intake.answered_elsewhere(answer)
    await house.ask("Ок", channel=Channel.INSTAGRAM)
    assert (await house.chat(channel=Channel.INSTAGRAM)).handler is Handler.OPERATOR
    assert "Пишу з телефону" not in house.sender.texts  # it was sent already
    copies = [m.text for m in house.office.messages.values() if m.author is Author.OPERATOR]
    assert copies == ["Пишу з телефону"]


async def test_a_reply_from_the_messengers_own_inbox_answers_the_question(house: House) -> None:
    await house.customer("Чи є сині намети?", channel=Channel.INSTAGRAM)
    await house.hub.intake.answered_elsewhere(
        AnsweredElsewhere(
            channel=Channel.INSTAGRAM, chat_id="42", event_id="m1", text="Синіх немає.",
            sent_at=house.clock(),
        )
    )  # fmt: skip
    chat = await house.chat(channel=Channel.INSTAGRAM)
    await house.odoo("give_back", conversation=chat.id)
    await house.work()  # nothing was planned for the model
    chat = await house.chat(channel=Channel.INSTAGRAM)
    assert (chat.handler, chat.has_unanswered) == (Handler.ASSISTANT, False)


async def test_our_own_words_that_come_back_are_nobodys_answer(house: House) -> None:
    """Instagram repeats every message of the shop, and does not say which program wrote it."""
    house.model.says("Синіх немає, є зелені.\n\nПоказати?")
    await house.ask("Чи є сині намети?", channel=Channel.INSTAGRAM)
    for number, message in enumerate(house.sender.sent):
        await house.hub.intake.answered_elsewhere(
            AnsweredElsewhere(
                channel=Channel.INSTAGRAM, chat_id="42", event_id=f"echo-{number}",
                text=" ".join(message.text.split()), sent_at=house.clock(),
            )
        )  # fmt: skip
    assert (await house.chat(channel=Channel.INSTAGRAM)).handler is Handler.ASSISTANT
    said = [m.text for m in await house.messages(channel=Channel.INSTAGRAM)]
    assert len(said) == len(house.sender.sent) + 1


async def test_a_question_from_before_the_chat_was_closed_is_not_asked_again(house: House) -> None:
    await house.customer("Чи є сині намети?")
    house.clock.advance(seconds=1)
    chat = await house.chat()
    for event in ("close", "take_over", "give_back"):
        await house.odoo(event, conversation=chat.id)
    await house.work()  # nothing was planned for the model
    assert (await house.chat()).handler is Handler.ASSISTANT


async def test_the_team_hears_about_a_customer_who_waits_too_long(house: House) -> None:
    house.model.calls("handoff_to_operator", **COMPLAINT)
    await house.ask("Поганий намет")
    chat = await house.chat()
    since = house.clock().isoformat()
    await house.odoo("handoff_late", conversation=chat.id, waiting_since=since)
    await house.work()
    ((kind, _, details),) = house.notifier.notices
    assert kind == "customer_waits"
    assert details == {
        "conversation": str(chat.id),
        "channel": "telegram",
        "reason": "complaint",
        "waiting_since": since,
    }


async def test_odoo_gets_a_chat_at_once_only_when_a_person_has_it(house: House) -> None:
    """Copies of chats that a program answers were most of what Odoo did on a busy day."""
    copies = frozenset({"mirror"})
    await house.customer("Є намет на двох?")
    assert not await house.hub.queue.run_next(copies)  # it comes together with the answer
    house.model.calls("handoff_to_operator", **COMPLAINT)
    await house.work()
    await house.customer("Ви тут?")
    assert await house.hub.queue.run_next(copies)
    assert "Ви тут?" in [message.text for message in house.office.messages.values()]


async def test_no_customer_waits_behind_the_copies_of_other_chats(house: House) -> None:
    class StuckInbox:
        async def mirror(self, *about: Any) -> None:
            await asyncio.Event().wait()

    hub = house.build(inbox=StuckInbox())
    chats = [str(number) for number in range(10)]
    for chat in chats:
        house.model.says("Вітаю!")
        await house.customer("Привіт", chat_id=chat)
    await house.work("turn")
    await house.everything_is_due()
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        work = group.create_task(hub.queue.serve(hub.crews, asyncio.Event()))
        while house.sender.texts.count("Вітаю!") < len(chats):  # noqa: ASYNC110  # a list has no event
            await asyncio.sleep(0.02)
        work.cancel()


async def test_the_copy_in_odoo_catches_up_after_an_outage(house: House) -> None:
    house.office.trouble += [Unavailable("Odoo: 502")] * 3
    house.model.says("Вітаю!")
    await house.ask("Привіт")
    texts = [message.text for message in house.office.messages.values()]
    assert texts[0] == "Привіт"
    assert texts[-1] == "Вітаю!"
    async with house.database.transaction() as tx:
        assert await tx.conversations.unmirrored((await house.chat()).id, 10) is None


async def test_a_copy_that_odoo_refuses_stays_for_a_person(house: House) -> None:
    house.office.trouble.append(Refused("Odoo: 422 conversation.customer_name"))
    house.model.says("Вітаю!")
    await house.ask("Привіт")
    assert {(job["kind"], job["state"]) for job in await house.jobs()} >= {("mirror", "failed")}
    assert [kind for kind, _, _ in house.notifier.notices] == ["job_failed:mirror"]


# KeyCRM has no inbox: a person finds a request there and calls


@pytest.fixture
def keycrm(house: House) -> House:
    house.build(inbox=None, callbacks=house.office)
    return house


async def test_without_an_inbox_the_customer_is_asked_for_a_number(keycrm: House) -> None:
    keycrm.model.calls("handoff_to_operator", **COMPLAINT)
    await keycrm.customer("Намет протікає!")
    await keycrm.work("turn", "send")
    assert "Напишіть, будь ласка, номер телефону" in keycrm.sender.texts[-1]
    await keycrm.customer("0671112233")
    await keycrm.work("send", "contact")
    assert "вам зателефонує" in keycrm.sender.texts[-1]
    ((chat, texts),) = keycrm.office.contacts
    assert (chat.customer_phone, chat.handoff_summary) == ("+380671112233", COMPLAINT["summary"])
    assert "Намет протікає!" in texts
    # Nobody will answer in the chat, so the assistant goes on.
    keycrm.model.says("Чим іще допомогти?")
    await keycrm.ask("Дякую")
    assert keycrm.sender.texts[-1] == "Чим іще допомогти?"


async def test_without_a_number_the_request_goes_after_ten_minutes(keycrm: House) -> None:
    keycrm.model.calls("handoff_to_operator", **COMPLAINT)
    await keycrm.customer("Намет протікає!")
    await keycrm.everything_is_due()
    await keycrm.hub.queue.run_next(frozenset({"turn"}))
    async with keycrm.database.transaction() as tx:
        cursor = await tx.connection.execute(
            "SELECT run_at - now() AS wait FROM jobs WHERE kind = 'contact'"
        )
        (row,) = await cursor.fetchall()
    assert timedelta(minutes=9) < row["wait"] <= timedelta(minutes=10)


async def test_a_number_that_was_written_already_is_not_asked_for(keycrm: House) -> None:
    keycrm.model.calls("handoff_to_operator", **COMPLAINT)
    await keycrm.ask("Намет протікає! Подзвоніть мені, 067 111 22 33")
    assert "вам зателефонує" in keycrm.sender.texts[-1]
    ((chat, _),) = keycrm.office.contacts
    assert chat.customer_phone == "+380671112233"


async def test_what_was_asked_meanwhile_is_answered_after_the_request(keycrm: House) -> None:
    keycrm.model.calls("handoff_to_operator", **COMPLAINT)
    await keycrm.customer("Намет протікає!")
    await keycrm.work("turn", "send")
    await keycrm.customer("0671112233")
    await keycrm.customer("А спальники у вас є?")
    keycrm.model.says("Так, спальники є.")
    await keycrm.work()
    assert len(keycrm.office.contacts) == 1
    assert keycrm.sender.texts[-1] == "Так, спальники є."
    assert not (await keycrm.chat()).has_unanswered


async def test_a_person_in_the_messengers_own_inbox_has_the_chat_for_a_day(keycrm: House) -> None:
    """In Odoo a manager gives a chat back. Here nobody can."""
    keycrm.model.says("Вітаю!")
    await keycrm.ask("Привіт", channel=Channel.INSTAGRAM)
    await keycrm.hub.intake.answered_elsewhere(
        AnsweredElsewhere(
            channel=Channel.INSTAGRAM, chat_id="42", event_id="m1", text="Пишу з телефону",
            sent_at=keycrm.clock(),
        )
    )  # fmt: skip
    keycrm.clock.advance(hours=23)
    await keycrm.ask("Дякую", channel=Channel.INSTAGRAM)  # nothing was planned for the model
    keycrm.clock.advance(hours=2)
    keycrm.model.says("Так, є зелені.")
    await keycrm.ask("А намети є?", channel=Channel.INSTAGRAM)
    assert keycrm.sender.texts[-2:] == [letters.back_from_a_person(), "Так, є зелені."]


async def test_a_request_that_keycrm_refuses_does_not_end_the_chat(keycrm: House) -> None:
    keycrm.office.trouble.append(Refused("KeyCRM: 422 pipeline_id"))
    keycrm.model.calls("handoff_to_operator", **COMPLAINT)
    await keycrm.ask("Намет протікає! Мій номер 0671112233")
    assert [kind for kind, _, _ in keycrm.notifier.notices] == ["job_failed:contact"]
    keycrm.model.says("Так, спальники є.")
    await keycrm.ask("А спальники у вас є?")
    assert keycrm.sender.texts[-1] == "Так, спальники є."


async def test_chats_that_people_had_in_odoo_go_on_without_it(house: House) -> None:
    """The shop has moved to KeyCRM, and nobody opens Odoo any more."""
    for chat_id in ("waiting", "answered"):
        house.model.calls("handoff_to_operator", **COMPLAINT)
        await house.ask("Намет протікає!", chat_id=chat_id)
    await house.odoo("take_over", conversation=(await house.chat("answered")).id)
    house.build(inbox=None, callbacks=house.office)
    for chat_id in ("waiting", "answered"):
        house.model.says("Так, спальники є.")
        await house.ask("А спальники у вас є?", chat_id=chat_id)
        assert (await house.chat(chat_id)).handler is Handler.ASSISTANT
        assert house.sender.texts[-1] == "Так, спальники є."


def test_people_answer_in_one_place(house: House) -> None:
    with pytest.raises(ValueError, match="exactly one of them"):
        house.build(callbacks=house.office)
