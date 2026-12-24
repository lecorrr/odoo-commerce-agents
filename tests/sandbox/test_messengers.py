"""A customer in Telegram, Instagram or Messenger, through signed webhooks and the real adapters."""

import pytest

from commerce_hub.contracts import Channel, Handler
from tests.fakes import BRANCH
from tests.house import SETTINGS
from tests.sandbox.conftest import URL, World

EVERYWHERE = pytest.mark.parametrize("channel", ["telegram", "instagram", "messenger"])


async def texts(world: World, channel: str, chat: str = "5001") -> list[str]:
    return [line["text"] for line in await world.phone(channel, chat)]


@EVERYWHERE
async def test_a_question_reaches_the_hub_and_the_answer_reaches_the_phone(
    world: World, channel: str
) -> None:
    world.house.model.says("Так, є зелений і помаранчевий.")
    await world.play(f"/chats/{channel}/5001", text="Є двомісний намет?")
    await world.house.work()
    question, greeting, answer = await texts(world, channel)
    assert question == "Є двомісний намет?"
    assert "помічник" in greeting
    assert answer == "Так, є зелений і помаранчевий."


@EVERYWHERE
async def test_the_customer_presses_a_button(world: World, channel: str) -> None:
    world.house.model.calls("find_branch", city="Львів", branch="5")
    world.house.model.calls(
        "propose_order",
        items=[{"sku": "TENT-2-GR", "quantity": 1}],
        first_name="Олена",
        last_name="Коваленко",
        phone="0670000001",
        branch_ref=BRANCH.ref,
        payment="cash_on_delivery",
    )
    await world.play(
        f"/chats/{channel}/5001", text="Намет зелений, Львів, 5, Олена Коваленко, 0670000001"
    )
    await world.house.work()
    offer = (await world.phone(channel, "5001"))[-1]
    confirm = offer["buttons"][0]
    assert confirm["title"] == "Підтвердити"
    await world.play(f"/chats/{channel}/5001/press", line=offer["id"], **confirm)
    await world.house.work()
    assert [p.first_name for p in world.house.office.proposals] == ["Олена"]


async def test_our_own_message_that_meta_shows_us_is_not_a_person_who_answered(
    world: World,
) -> None:
    for answer in ("Вітаю!", "Так, є."):
        world.house.model.says(answer)
        await world.play("/chats/instagram/5001", text="Вітаю")
        await world.house.work()
    chat = await world.house.chat("5001", Channel.INSTAGRAM)
    assert chat.handler is Handler.ASSISTANT
    assert (await texts(world, "instagram"))[-1] == "Так, є."


async def test_an_answer_from_the_app_of_instagram_makes_the_assistant_silent(
    world: World,
) -> None:
    world.house.model.says("Вітаю!")
    await world.play("/chats/instagram/5001", text="Вітаю")
    await world.house.work()
    await world.play("/chats/instagram/5001/elsewhere", text="Це Андрій, я допоможу")
    await world.play("/chats/instagram/5001", text="Дякую!")
    await world.house.work()
    assert (await world.house.chat("5001", Channel.INSTAGRAM)).handler is Handler.OPERATOR
    assert (await texts(world, "instagram"))[-1] == "Дякую!"


async def test_meta_refuses_a_message_a_day_later_and_telegram_does_not(world: World) -> None:
    for channel in ("messenger", "telegram"):
        world.house.model.says("Вітаю!")
        await world.play(f"/chats/{channel}/5001", text="Вітаю")
    await world.house.work()
    world.house.clock.advance(hours=25)
    for channel in (Channel.MESSENGER, Channel.TELEGRAM):
        chat = await world.house.chat("5001", channel)
        await world.house.odoo("parcel", conversation=chat.id, proposal="", order="S1",
                               number="204", state="arrived", status="", city="Львів",
                               branch="№5", free_until="2026-12-30")  # fmt: skip
    await world.house.work()
    assert "Львів" in (await texts(world, "telegram"))[-1]
    assert (await texts(world, "messenger"))[-1] == "Вітаю!"


async def test_a_customer_who_blocked_the_bot_is_not_written_to_again_and_again(
    world: World,
) -> None:
    await world.play("/chats/telegram/5001/block")
    world.house.model.says("Вітаю!")
    await world.play("/chats/telegram/5001", text="Вітаю")
    await world.house.work()
    assert await texts(world, "telegram") == ["Вітаю"]
    assert {m.delivery for m in await world.house.messages("5001")} == {"received", "failed"}


@EVERYWHERE
async def test_a_message_after_a_restart_is_not_taken_for_an_old_one(
    world: World, channel: str
) -> None:
    for _ in range(2):
        world.house.model.says("Є намети.")
        await world.play(f"/chats/{channel}/5001", text="Вітаю")
        await world.house.work()
        assert (await texts(world, channel))[-1] == "Є намети."
        world.house.clock.advance(seconds=5)
        world.restart()


@pytest.mark.parametrize(
    ("text", "mode", "read"),
    [
        ("a_b & c < d", None, "a_b & c < d"),
        ("<b>Чат</b> &lt;1&gt; &amp;", "HTML", "Чат <1> &"),
        ('<a href="http://odoo">Odoo</a>', "HTML", "Odoo"),
        ("<b>Чат", "HTML", None),
        ("Чат</b>", "HTML", None),
        ("<div>Чат</div>", "HTML", None),
        ("job_failed", "Markdown", None),
    ],
)
async def test_telegram_refuses_a_message_with_broken_marks(
    world: World, text: str, mode: str | None, read: str | None
) -> None:
    body = {"chat_id": -1001, "text": text, **({"parse_mode": mode} if mode else {})}
    token = SETTINGS["telegram_bot_token"]
    answer = await world.sandbox.post(f"{URL}/telegram/bot{token}/sendMessage", json=body)
    assert answer.status_code == (400 if read is None else 200)
    assert await texts(world, "telegram", "-1001") == ([] if read is None else [read])


async def test_the_page_opens(world: World) -> None:
    response = await world.sandbox.get("http://sandbox/")
    assert "Пісочниця" in response.text
