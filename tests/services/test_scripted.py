"""The stand-in for the model has to be good enough for the demo: a question, an order, a person."""

import time
from decimal import Decimal

import pytest

from commerce_hub.adapters.llm.scripted import ScriptedModel
from commerce_hub.contracts import Author, Handler, HandoffReason, OrderStatus
from commerce_hub.errors import Unavailable
from commerce_hub.ports import Utterance
from tests.house import House


@pytest.fixture
def scripted(house: House) -> House:
    # As in a shop without any key: no embeddings either, so goods are found by words only.
    house.build(model=ScriptedModel(), embedder=None)
    return house


async def test_goods_within_a_budget(scripted: House) -> None:
    await scripted.ask("Є намет на двох до 5 000 грн?")
    answer = scripted.sender.texts[-1]
    assert "Намет «Край 2»" in answer
    assert "TENT-2-GR" in answer
    assert "Край 4" not in answer


async def test_an_order_from_the_first_word_to_the_button(scripted: House) -> None:
    await scripted.ask("Шукаю двомісний намет")
    await scripted.ask("Беру TENT-2-OR")
    assert "ім'я та прізвище отримувача; номер телефону" in scripted.sender.texts[-1]
    await scripted.ask("Олена Коваль, 067 111 22 33")
    assert scripted.sender.texts[-1] == (
        "Щоб скласти замовлення, напишіть, будь ласка: місто й номер відділення Нової пошти;"
        " спосіб оплати: при отриманні чи наперед."
    )
    await scripted.ask("Львів, відділення 5, при отриманні")
    offer = (await scripted.messages())[-1]
    assert "Отримувач: Олена Коваль, +380671112233" in offer.text
    assert [button.title for button in offer.buttons] == ["Підтвердити", "Змінити"]
    await scripted.ask("Підтвердити", action=offer.buttons[0].action)
    assert "S00001 записано" in scripted.sender.texts[-1]
    # What was said for the last order does not slip into the next one.
    await scripted.ask("Беру ще GAS-230")
    assert "ім'я та прізвище отримувача; номер телефону" in scripted.sender.texts[-1]


async def test_a_shop_without_a_directory_of_branches(scripted: House) -> None:
    scripted.build(courier=None)
    await scripted.ask("Беру TENT-2-GR, Олена Коваль, 0671112233, Львів, відділення 5, наперед")
    assert "Куди: Львів, відділення 5" in (await scripted.messages())[-1].text


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("Добрий день", "Що шукаєте для походу?"),
        ("Як повернути товар?", "Повернути товар можна протягом 14 днів."),
        ("Де моє замовлення?", "Напишіть номер замовлення і телефон"),
        ("Є мотоцикли?", "Такого в нас немає"),
        ("Беру TENT-9, Олена Коваль, 0671112233, Львів, відділення 5, наперед", "не вийде"),
        ("Беру TENT-2-GR, Олена Коваль, 0671112233, Марс, відділення 5, наперед", "не знайшов"),
    ],
)
async def test_plain_questions(scripted: House, text: str, answer: str) -> None:
    await scripted.ask(text)
    assert answer in scripted.sender.texts[-1]


async def test_the_state_of_an_order(scripted: House) -> None:
    status = OrderStatus(number="S00042", state="packing", total=Decimal(4200))
    scripted.office.statuses["S00042", "+380671112233"] = status
    await scripted.ask("Де моє замовлення S00042? Телефон 0671112233")
    assert scripted.sender.texts[-1] == "Замовлення S00042: збираємо посилку, 4 200 грн."
    await scripted.ask("А S00043?")
    assert "не знайшов" in scripted.sender.texts[-1]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Покличте людину", HandoffReason.ASKED_FOR_PERSON),
        ("Намет протікає!", HandoffReason.COMPLAINT),
        ("Хочу скасувати замовлення", HandoffReason.ORDER_CHANGE),
    ],
)
async def test_a_person_is_called(scripted: House, text: str, reason: HandoffReason) -> None:
    await scripted.ask(text)
    chat = await scripted.chat()
    assert (chat.handler, chat.handoff_reason) == (Handler.WAITING, reason)


async def test_a_back_office_that_is_down(scripted: House) -> None:
    scripted.office.trouble += [Unavailable("Odoo: 502"), Unavailable("Odoo: 502")]
    await scripted.customer("Є намети?")
    await scripted.work("turn", "send")
    assert scripted.sender.texts[-1].startswith("Зараз не можу це перевірити")


async def test_each_step_takes_the_time_of_a_real_model() -> None:
    question = Utterance(Author.CUSTOMER, "Є намет на двох?")
    dialogue = ScriptedModel(seconds_per_step=0.05).start("", [question], ())
    began = time.monotonic()
    first = await dialogue.next()
    assert [call.name for call in first.calls] == ["search_products"]
    assert time.monotonic() - began >= 0.05
