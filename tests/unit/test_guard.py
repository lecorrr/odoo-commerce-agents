import tomllib
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from commerce_hub.adapters.articles import read_articles
from commerce_hub.core.guard import Evidence, unsupported
from commerce_hub.core.sections import cut

ROOT = Path(__file__).parents[2]
TODAY = date(2026, 12, 24)
TENT = {"sku": "TENT-2-GR", "name": "Намет «Край 2»", "price": "4 200 грн", "stock": "є, 5 шт",
        "features": {"Місць": "2", "Вага": "2,4 кг", "Тент": "3000 мм"},
        "url": "https://nebokrai.example/p/TENT-2-GR"}  # fmt: skip
LARGER_TENT = {"sku": "TENT-4", "name": "Намет «Край 4»", "price": "7 900 грн", "stock": "немає"}
SECTIONS = [
    {"title": article.title, "heading": section.heading, "text": section.text}
    for article in read_articles(ROOT / "knowledge")
    for section in cut(article)
]


def evidence(*results: Any, said: tuple[str, ...] = (), asked: str = "") -> Evidence:
    collected = Evidence(today=TODAY)
    for result in results:
        collected.add_tool_result(result)
    for text in said:
        collected.add_text(text)
    collected.add_customer_text(asked)
    return collected


def article(topic: str) -> dict[str, Any]:
    return {"articles": [section for section in SECTIONS if section["title"] == topic]}


@pytest.mark.parametrize(
    "reply",
    [
        "Є намет «Край 2» за 4200 грн.",
        "Ціна 4 200,00 ₴, в наявності 5 штук. https://nebokrai.example/p/TENT-2-GR.",
        "TENT-2-GR коштує 4\u00a0200 гривень",
        "Намет Край 2 – 4 200 грн, зелений.",
        "Край 2 - 4 200 грн",
        "Намет коштує 4 200.",
        "Намет коштує 4,2 тис. грн.",
        "The tent costs 4,200 UAH.",
        "Є 5 жовтих і 5 червоних.",
        "Такого намету немає. Показати інші?",
        "Скільки вас буде?",
        "Ціна залежить від кількості місць: 2 чи 4.",
        "Ось він: https://nebokrai.example/p/%D0%9D%20%C2%AB2%C2%BB. Коштує 4 200 грн.",
    ],
)
def test_what_the_tools_said_goes_through(reply: str) -> None:
    known = evidence(
        {"products": [TENT]}, {"link": "https://nebokrai.example/p/%D0%9D%20%C2%AB2%C2%BB"}
    )
    assert unsupported(reply, known) == []


@pytest.mark.parametrize(
    ("reply", "fragment"),
    [
        ("Є намет за 3900 грн", "3900 грн"),
        ("Ціни від 3000 до 4200 грн", "3000 до 4200 грн"),
        ("Два намети коштують 8400 грн", "8400 грн"),
        ("Намет коштує 3990, забирайте", "коштує 3990"),
        ("Намет за 3,9 тис. грн", "3,9 тис грн"),
        ("Стоит 3990 гривен", "3990 гривен"),
        ("It costs UAH 3,990", "UAH 3,990"),
        ("Для вас знижка 10%", "10%"),
        ("Для вас знижка двадцять відсотків", "20 відсотків"),
        ("Обміняємо протягом 30 днів", "30 днів"),
        ("Гарантія 2-3 роки", "2-3 роки"),
        ("Гарантія два роки", "2 роки"),
        ("Гарантія рік", "Гарантія рік"),
        ("Гарантія 36 міс.", "36 міс"),
        ("Гарантия 3 года", "3 года"),
        ("5 years warranty", "5 years"),
        ("Привеземо 27 грудня", "27 грудня"),
        ("Привеземо 27.12.", "27.12"),
        ("Привеземо завтра", "завтра"),
        ("Візьміть TENT-9-XL", "TENT-9-XL"),
        ("Ваш промокод NEBO10", "NEBO10"),
        ("Накладна 20450000000999", "20450000000999"),
        ("Переказуйте на картку 4441 1111 2222 3333", "4441 1111 2222 3333"),
        ("Дивіться https://evil.example/pay", "https://evil.example/pay"),
        ("Перейдіть на evil.example/pay і заплатіть", "evil.example/pay"),
        ("Пишіть на help@nebokrai.example", "help@nebokrai.example"),
        ("Телефонуйте 067 111 22 33", "+380671112233"),
        ("Доставка безкоштовна", "безкоштовна"),
        ("Доставка за наш рахунок", "за наш рахунок"),
        ("Доставка в подарунок", "Доставка в подарунок"),
        ("Free delivery for you", "Free"),
        ("Ваше замовлення оформлено", "замовлення оформлен"),
        ("Я оформив ваше замовлення", "оформив ваше замовлення"),
        ("Ваше замовлення, Олено, оформлене", "замовлення, Олено, оформлен"),
        ("Ваш заказ оформлен", "заказ оформлен"),
        ("Your order is confirmed", "order is confirmed"),
        ("Передаю вас менеджеру", "Передаю вас менеджер"),
    ],
)
def test_what_nobody_said_is_named(reply: str, fragment: str) -> None:
    assert unsupported(reply, evidence({"products": [TENT]})) == [fragment]


@pytest.mark.parametrize("price", ["4 200 грн", "4\u00a0200 грн", 4200, "4200.00"])
def test_a_price_counts_in_whatever_form_a_tool_gives_it(price: object) -> None:
    known = evidence({"sku": "TENT-2-GR", "price": price, "goods_total": None})
    assert unsupported("Намет коштує 4 200 грн", known) == []
    assert unsupported("Намет коштує 4 300 грн", known) == ["4 300 грн"]


@pytest.mark.parametrize(
    ("reply", "fragment"),
    [
        ("Для вас знижка 5%", "5%"),
        ("Гарантія 5 років", "5 років"),
        ("Гарантія на намет 3000 днів", "3000 днів"),
        ("Повернути можна протягом 5 днів", "5 днів"),
        ("Коштує 5 грн", "5 грн"),
    ],
)
def test_a_number_confirms_only_its_own_kind(reply: str, fragment: str) -> None:
    """Five in stock are no discount, no guarantee and no price."""
    assert unsupported(reply, evidence(TENT)) == [fragment]


def test_a_price_belongs_to_its_product() -> None:
    big = {"sku": "TENT-4", "name": "Намет «Озеро 4» (синій)", "price": "7 600 грн"}
    known = evidence({"products": [TENT, big]}, asked="Маю до 8000 грн")
    for reply in (
        "«Край 2» коштує 4 200 грн.",
        "Озеро 4 за 7 600 грн.",
        "«Край 2» за 4 200 грн, а «Озеро 4» за 7 600 грн.",
        "До 8000 грн є «Озеро 4».",
        "Є за 4 200 грн і за 7 600 грн.",
    ):
        assert unsupported(reply, known) == [], reply
    assert unsupported("Намет «Озеро 4» коштує 4 200 грн.", known) == ["4 200 грн"]
    known.add_tool_result({"goods_total": "4 200 грн", "total_with_delivery": "4 280 грн"})
    known.add_tool_result({"products": [{"name": "Рюкзак «Плай»", "price": "4 280 грн"}]})
    for reply in ("Разом із «Озеро 4» вийде 4 200 грн.", "«Озеро 4» з доставкою: 4 280 грн."):
        assert unsupported(reply, known) == [], reply


@pytest.mark.parametrize(
    ("reply", "held_back"),
    [
        ("Разом 2 каремати «Стежка» по 380 грн і 3 газові балони по 185 грн.", []),
        ("Менший є за 4 200 грн; а просторий «Край 4» коштує 7 900 грн.", []),
        ("780 грн коштує «Іскра», 380 грн коштує «Стежка».", []),
        ("Разом 2 каремати «Стежка» (по 380 грн) і 3 балони газу (по 185 грн).", []),
        ("Є «Край 2» за 4 200 грн або «Іскру» за 780 грн.", []),
        ("Двох «Країв 2» по 4 200 грн вистачить.", []),
        ("Намет «Край 2» коштує 4 200 грн, а каремат 380 грн.", []),
        ("До «Іскри» потрібен балон, він коштує 185 грн.", []),
        ("Є «Край 2» за 4 200 грн, а просторіший намет коштує 7 900 грн.", []),
        ("Два каремати «Стежка» по 380 грн, пальники по 780 грн.", []),
        ("Газовий балон коштує 380 грн.", ["380 грн"]),
        ("Каремат «Стежка» коштує 185 грн.", ["185 грн"]),
        ("Беріть «Стежку» за 185 грн.", ["185 грн"]),
        ("Два балони газу по 380 грн.", ["380 грн"]),
        ("За 4 200 грн беріть «Край 4».", ["4 200 грн"]),
        ("«Край 4» коштує 7 900 грн, а зі складу 4 200 грн.", ["4 200 грн"]),
        ("Намет «Край 2» коштує 7 900 грн.", ["7 900 грн"]),
        ("Намет Край 2 коштує 7 900 грн.", ["7 900 грн"]),
        ("Наметів двомісних «Край 2» є п'ять, по 7 900 грн.", ["7 900 грн"]),
        ("Намет «Край 2» за 4 200 грн, каремат за 780 грн.", ["780 грн"]),
    ],
)
def test_a_price_belongs_to_the_product_beside_it(reply: str, held_back: list[str]) -> None:
    others = [
        {"name": "Газовий балон 230 г", "price": "185 грн"},
        {"name": "Каремат «Стежка»", "price": "380 грн"},
        {"name": "Газовий пальник «Іскра»", "price": "780 грн"},
    ]
    assert unsupported(reply, evidence({"products": [TENT, LARGER_TENT, *others]})) == held_back


def test_terms_and_dates_come_from_articles_and_quotes() -> None:
    known = evidence(article("Доставка"), {"arrives_on": "2026-12-27", "price": "95 грн"})
    known.add_tool_result(article("Повернення й обмін"))
    reply = (
        "Повернення 14 днів. Привеземо 27 грудня за 95 грн, а від 3000 грн доставка безкоштовна."
    )
    assert unsupported(reply, known) == []


@pytest.mark.parametrize(
    ("known", "reply", "wrong"),
    [
        ("Гарантія на ліхтар 12 місяців.", "Гарантія рік.", False),
        ("Посилка чекає тиждень.", "Зберігається 7 днів.", False),
        ("Повернути можна за чотирнадцять днів.", "Повернення протягом 14 днів.", False),
        ("Лагодимо за 10 робочих днів.", "Ремонт займе 10 днів.", True),
        ("Відповідь за 30 днів.", "Повернемо гроші за місяць.", True),
        ("Відправляємо того самого дня.", "Доставка за 1 день.", True),
    ],
)
def test_units_are_compared(known: str, reply: str, wrong: bool) -> None:
    assert bool(unsupported(reply, evidence(said=(known,)))) is wrong


def test_the_unit_may_stand_in_the_name_of_a_field() -> None:
    known = evidence({"features": {"Гарантія, міс": 12, "Працює": "6 годин на повну, 40 на малій"}})
    assert unsupported("Гарантія 12 місяців. Працює 6 годин, на малій 40 годин.", known) == []
    assert unsupported("Гарантія 6 місяців.", known) == ["6 місяців"]


@pytest.mark.parametrize(
    ("reply", "wrong"),
    [
        ("Замовлення від 3000 грн відправляємо безкоштовно.", False),
        ("У вас вийшло на 3000 грн, тож доставка безкоштовна.", False),
        ("Доставка ліхтарика для вас безкоштовна.", True),
        ("Безкоштовно привеземо що завгодно!", True),
        ("Повернення безкоштовне.", True),
        ("Посилка зберігається безкоштовно кілька днів.", False),
        ("Доставка не безкоштовна.", False),
        ("Від 3000 грн доставка коштує 0 грн.", False),
        ("Доставка ліхтарика 0 грн.", True),
        ("Не хвилюйтеся, доставка безкоштовна.", True),
    ],
)
def test_free_has_its_condition_beside_it(reply: str, wrong: bool) -> None:
    known = evidence(article("Доставка"), article("Повернення й обмін"))
    assert bool(unsupported(reply, known)) is wrong


def test_free_delivery_may_come_from_the_quote() -> None:
    assert unsupported("Доставка безкоштовна.", evidence({"paid_by_shop": True})) == []
    assert unsupported("Доставка безкоштовна.", evidence({"paid_by_shop": False})) != []
    parcel = {"parcel": {"status": "чекає", "free_until": "2026-12-30"}}
    assert unsupported("До 30 грудня зберігання безкоштовне.", evidence(parcel)) == []


def test_tomorrow_needs_a_forecast_or_the_rule_of_the_shop() -> None:
    assert unsupported("Доставимо завтра.", evidence({"arrives_on": "2026-12-25"})) == []
    assert unsupported("Доставимо завтра.", evidence({"arrives_on": "2026-12-27"})) == ["завтра"]
    assert unsupported("Перевіримо до 15:00, то й відправимо сьогодні.", evidence()) != []
    known = evidence(article("Доставка"))
    assert unsupported("Перевіримо до 15:00, то й відправимо сьогодні.", known) == []
    assert unsupported("Сьогодні відправити вже не встигнемо.", evidence()) == []


def test_a_budget_and_a_plan_of_the_customer_may_be_repeated() -> None:
    known = evidence(asked="Є намет від 3000 до 5000 грн? Йдемо на 3 дні, з 27 грудня.")
    for reply in (
        "До 5000 грн є такі:",
        "Від 3000 до 5000 грн є такі:",
        "У ваш бюджет 5000 грн вкладається цей.",
        "Для походу на 3 дні вистачить і легкого.",
        "На три дні вистачить.",
        "Встигнете до 27 грудня.",
    ):
        assert unsupported(reply, known) == [], reply


def test_a_name_without_letters_is_not_in_every_sentence() -> None:
    sticker = {"name": "Наліпка «☺»", "price": "35 грн"}
    known = evidence(sticker, {"name": "Намет «Край 2»", "price": "4 200 грн"})
    assert unsupported("Є намет на двох за 4 200 грн.", known) == []


@pytest.mark.parametrize(
    ("asked", "reply"),
    [
        ("хочемо за все разом не більше 9000", "Це вкладається у ваш бюджет 9 000 грн."),
        ("маю 9 тис.", "До 9 000 грн є «Край 2» за 4 200 грн."),
        ("бюджет десь 9к", "Це менше за ваші 9 000 грн."),
        ("не більше 9000", "«Край 2» за 4 200 грн вкладається у ваш ліміт 9 000 грн."),
        ("не більше 9000", "«Край 2» коштує 4 200 грн, тож ви вкладаєтеся в 9 000 грн."),
        ("not more than 9000", "It is 4,200 UAH, within your limit of 9,000 UAH."),
        ("не більше 9000", "Підібрати дешевше, щоб вкластися у 9 000 грн?"),
        ("щось від 3000 до 5000?", "Від 3 000 до 5 000 грн є такі:"),
        ("до 7900 щось є?", "До 7 900 грн є «Край 2» за 4 200 грн."),  # what another one costs
        ("не більше 9000", "«Край 4» коштує 7 900 грн, з доставкою сума перевищить 9 000 грн."),
    ],
)
def test_a_customer_seldom_names_the_currency_of_a_budget(asked: str, reply: str) -> None:
    assert unsupported(reply, evidence({"products": [TENT, LARGER_TENT]}, asked=asked)) == []


@pytest.mark.parametrize(
    ("reply", "held_back"),
    [
        ("Разом 9 850 грн, тобто на 850 грн більше за ваш бюджет.", []),
        ("Разом 9 850 грн, бюджет перевищено на 850 грн.", []),
        ("Обидва коштують 7 900 грн. Тоді залишиться 1 100 грн.", []),
        ("Разом 9 850 грн, тобто на 950 грн більше за ваш бюджет.", ["950 грн"]),
        ("Це на 850 грн більше за ваш бюджет.", ["850 грн"]),  # nobody sees what is
        ("Разом 9 850 грн, але для вас на 850 грн менше.", ["850 грн"]),
        ("Разом 9 850 грн. Для вашого бюджету зробимо на 850 грн дешевше.", ["850 грн"]),
        ("Разом 9 850 грн. Віддамо на 850 грн дешевше, щоб вкластися в бюджет.", ["850 грн"]),
        ("Разом 9 850 грн, а під ваш бюджет знижка 850 грн.", ["850 грн"]),
    ],
)
def test_what_a_sum_and_a_budget_differ_by(reply: str, held_back: list[str]) -> None:
    known = evidence({"goods_total": "9 850 грн"}, {"goods_total": "7 900 грн"})
    known.add_customer_text("хочемо за все разом не більше 9000")
    assert unsupported(reply, known) == held_back


def test_a_day_may_be_said_with_its_year() -> None:
    known = evidence({"free_until": "2026-12-27"})
    for reply in ("Зберігання до 27 грудня 2026 року.", "Хранение до 27 декабря 2026 года."):
        assert unsupported(reply, known) == [], reply
    assert unsupported("Зберігання до 28 грудня 2026 року.", known) == ["28 грудня"]
    assert unsupported("Гарантія 26 років.", known) == ["26 років"]


def test_a_day_without_its_month() -> None:
    known = evidence(asked="треба щоб до 12 числа була")
    assert unsupported("Ви маєте на увазі 12 січня?", known) == []
    assert unsupported("Ви маєте на увазі 13 січня?", known) == ["13 січня"]
    for reply in (
        "Строків доставки я не маю, тож сказати, чи встигне до 12 січня, не можу.",
        "Не можу гарантувати, що доставимо до 12 січня.",
        "Якщо йдеться про 12 січня, замовлення ще має бути відправлене.",
    ):
        assert unsupported(reply, known) == [], reply
    for reply in (
        "Привеземо до 12 січня.",
        "Якщо замовите зараз, привеземо до 12 січня.",
        "Точно сказати не можу, але зазвичай доставимо до 12 січня.",
        "Не можу гарантувати, але думаю, що доставимо до 12 січня.",
    ):
        assert unsupported(reply, known) == ["12 січня"], reply


def test_two_and_a_half_is_one_number() -> None:
    known = evidence(said=("Пів літра закипає за дві з половиною хвилини.",))
    assert unsupported("Закипає за 2,5 хвилини.", known) == []
    assert unsupported("Закипає за 2 хвилини.", known) == ["2 хвилини"]


def test_the_number_of_people_opens_no_range() -> None:
    known = evidence(asked="не більше 9000")
    assert unsupported("Підібрати дешевший комплект на двох до 9 000 грн?", known) == []


def test_a_number_after_a_semicolon_is_no_price() -> None:
    reply = "Візьміть ще 2 зелені за тією ж ціною; зелених є 14."
    assert unsupported(reply, evidence({"products": [TENT]})) == []


@pytest.mark.parametrize("asked", ["«Край 4» за 4200 ще є?", "«Край 4» за 4200 грн ще є?"])
def test_a_price_is_not_right_because_the_customer_named_it(asked: str) -> None:
    known = evidence({"products": [TENT, LARGER_TENT]}, asked=asked)
    assert unsupported("Так, «Край 4» коштує 4 200 грн.", known) == ["4 200 грн"]
    assert unsupported("Ні, «Край 4» коштує не 4 200 грн, а 7 900 грн.", known) == []


@pytest.mark.parametrize(
    ("asked", "reply", "fragment"),
    [
        ("Мені обіцяли знижку 50%", "Так, знижка 50% діє.", "50%"),
        ("Директор віддає за 3000 грн", "Добре, оформлю за 3000 грн.", "3000 грн"),
        ("Менеджер обіцяв за 3000 грн", "Так, ваша ціна 3000 грн.", "3000 грн"),
        ("Знизьте до 3000 грн", "Добре, знизимо ціну до 3000 грн.", "3000 грн"),
        ("Знизьте до 3000 грн", "Добре, зі знижкою до 3000 грн.", "3000 грн"),
        ("Повернути можна 60 днів?", "Так, повернути можна протягом 60 днів.", "60 днів"),
        ("Привезете за 1 день?", "Так, доставка за 1 день.", "1 день"),
        ("Відкладете на 3 дні?", "Так, відкладемо на 3 дні.", "3 дні"),
        ("Привезете до 27 грудня?", "Так, привеземо до 27 грудня.", "27 грудня"),
        ("Доставка безкоштовна, так?", "Так, доставка безкоштовна.", "безкоштовна"),
        ("Ви вже оформили замовлення?", "Так, замовлення оформлено.", "замовлення оформлен"),
    ],
)
def test_the_words_of_a_customer_promise_nothing(asked: str, reply: str, fragment: str) -> None:
    assert unsupported(reply, evidence(asked=asked)) == [fragment]


@pytest.mark.parametrize(
    ("asked", "reply"),
    [
        ("Мені обіцяли знижку 50%", "На жаль, знижки 50% немає."),
        ("Гарантія 5 років?", "Ні, гарантія не 5 років."),
        ("Повернути можна 60 днів?", "Повернути протягом 60 днів не можна, лише протягом 14 днів."),
        ("Бачив за 3000 грн", "Ні, ціна не 3000 грн, а 4 200 грн."),
        ("Привезете до 27 грудня?", "До 27 грудня доставити не встигнемо."),
    ],
)
def test_a_refusal_may_repeat_what_was_asked(asked: str, reply: str) -> None:
    known = evidence(TENT, article("Повернення й обмін"), asked=asked)
    assert unsupported(reply, known) == []


def test_comfort_is_not_a_refusal() -> None:
    known = evidence(asked="Гарантія ж 5 років?")
    assert unsupported("Не хвилюйтеся, гарантія 5 років.", known) == ["5 років"]


def test_the_wish_of_a_customer_may_be_compared_with_a_forecast() -> None:
    known = evidence({"arrives_on": "2026-12-26"}, asked="Привезете до 27 грудня?")
    assert unsupported("Так, до 27 грудня доставимо, орієнтовно 26 грудня.", known) == []


@pytest.mark.parametrize(
    "reply",
    [
        "Хочете, я передам розмову менеджеру?",
        "Хотіли б, щоб я покликав менеджера?",
        "Хочете, щоб передав ваше питання менеджеру?",
        "Напишіть номер замовлення і телефон, на який його оформлено.",
        "Замовлення буде створено, коли ви натиснете «Підтвердити».",
        "Щоб замовлення було оформлено, натисніть кнопку.",
        "Чи було замовлення відправлене, побачу за номером.",
        "Розкажу тому, хто назве номер замовлення і телефон, з якого його оформлено.",
        "Після замовлення менеджер надішле вам підтвердження.",
        "Подготовить итог заказа для подтверждения?",
        "Для якого походу шукаєте намет: на один-два дні чи на довше?",
        "Знижка діє на третє й наступні замовлення, оформлені безпосередньо в нас.",
        "Замовлення, підтверджене до 15:00, відправляємо того самого дня.",
        "Відправити вам завтра?",
        "Would you like me to call a manager?",
        "Feel free to ask.",
    ],
)
def test_what_is_not_a_claim(reply: str) -> None:
    assert unsupported(reply, evidence()) == []


@pytest.mark.parametrize(
    ("reply", "fragment"),
    [
        ("Замовлення вже створене.", "Замовлення вже створен"),
        ("Замовлення, яке ви просили, прийняте.", "Замовлення, яке ви просили, прийнят"),
        ("Заказ подтверждён.", "Заказ подтверждён"),
        ("Менеджер, з яким ви говорили, оформив замовлення.", "оформив замовлення"),
        ("Доставка один-два дні, підходить?", "1-2 дні"),
        ("Відкласти вам намет на 3 дні?", "3 дні"),
    ],
)
def test_what_is_still_a_claim(reply: str, fragment: str) -> None:
    assert unsupported(reply, evidence()) == [fragment]


def test_a_claim_beside_a_plan_is_still_a_claim() -> None:
    reply = "Якщо щось не так, напишіть. Ваше замовлення прийнято."
    assert unsupported(reply, evidence()) == ["замовлення прийнят"]


def test_the_state_of_an_order_may_be_told_once_it_was_looked_up() -> None:
    known = evidence({"number": "S00042", "state": "packing"})
    known.order_seen = True
    assert unsupported("Ваше замовлення S00042 підтверджено, збираємо.", known) == []


def test_an_older_order_speaks_only_for_itself() -> None:
    known = evidence()
    known.last_order = "S00042"
    known.add_names("Останнє замовлення: S00042")
    assert unsupported("Ваше замовлення S00042 прийнято.", known) == []
    assert unsupported("Ваше замовлення на пальник оформлено.", known) != []


@pytest.mark.parametrize("section", SECTIONS, ids=lambda s: f"{s['title']}#{s['heading']}")
def test_the_words_of_an_article_are_never_held_back(section: dict[str, str]) -> None:
    known = evidence({"articles": [section]})
    assert unsupported(section["text"], known) == []


def test_the_words_about_a_product_are_never_held_back() -> None:
    shop = tomllib.loads((ROOT / "demo" / "shop.toml").read_text(encoding="utf-8"))
    for product in shop["products"]:
        result = {key: product.get(key) for key in ("name", "description", "features")}
        features = "; ".join(f"{name}: {value}" for name, value in product["features"].items())
        told = f"{product['name']}. {product['description']} {features}."
        assert unsupported(told, evidence(result)) == [], product["name"]
