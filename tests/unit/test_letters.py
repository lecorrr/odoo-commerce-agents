from datetime import date
from decimal import Decimal
from uuid import UUID

from commerce_hub.contracts import Branch, City, HandoffReason, OrderLine, Parcel, Payment, Proposal
from commerce_hub.core import letters

ID = UUID("019b5a00-0000-7000-8000-000000000001")


def offer(**changes: object) -> Proposal:
    values: dict[str, object] = {
        "id": ID, "conversation_id": ID, "first_name": "Олена", "last_name": "Коваленко",
        "phone": "+380671234567", "payment": Payment.CASH_ON_DELIVERY,
        "city": City(ref="c", name="Львів"),
        "branch": Branch(ref="b", number="5", name="Відділення №5: вул. Городоцька, 120"),
        "lines": (
            OrderLine(sku="TENT-2", name="Намет «Край 2»", quantity=1, price=Decimal(4200)),
            OrderLine(sku="GAS-1", name="Газ", quantity=2, price=Decimal("149.50")),
        ),
        "delivery_price": Decimal(95),
    }  # fmt: skip
    return Proposal.model_validate({**values, **changes})


def test_money_as_people_write_it() -> None:
    assert letters.money(Decimal("4200.00")) == "4\u00a0200\u00a0грн"
    assert letters.money(Decimal("1234567.5")) == "1\u00a0234\u00a0567,50\u00a0грн"


def test_the_customer_sees_everything_they_confirm() -> None:
    text = letters.proposal(offer()).replace("\u00a0", " ")
    for part in (
        "Намет «Край 2», 1 шт × 4 200 грн = 4 200 грн", "Газ, 2 шт × 149,50 грн = 299 грн",
        "Разом за товари: 4 499 грн", "приблизно 95 грн",
        "Львів, Відділення №5: вул. Городоцька, 120",
        "Олена Коваленко, +380671234567", "Оплата: при отриманні",
    ):  # fmt: skip
        assert part in text


def test_who_pays_for_the_delivery_is_said() -> None:
    assert "коштом магазину" in letters.proposal(offer(delivery_paid_by_shop=True))
    assert "за тарифом перевізника" in letters.proposal(offer(delivery_price=None))


def test_an_address_in_words_where_there_is_no_directory() -> None:
    assert "Куди: Львів, 5" in letters.proposal(offer(city=None, branch=None, address="Львів, 5"))


def test_a_button_fits_into_telegram() -> None:
    assert all(len(button.action.encode()) <= 64 for button in letters.proposal_buttons(offer()))


def test_news_of_a_parcel() -> None:
    news = Parcel(
        number="2045",
        state="arrived",
        city="Львів",
        branch="Відділення №5",
        free_until=date(2027, 1, 3),
    )
    text = letters.parcel("S00042", news)
    assert text is not None
    assert "Львів, Відділення №5. Безкоштовно зберігається до 3 січня." in text
    assert "повертається" in (letters.parcel("S1", Parcel(number="1", state="refused")) or "")
    assert "накладна Нової пошти 2045" in (
        letters.parcel("S1", Parcel(number="2045", state="created")) or ""
    )
    assert letters.parcel("S1", Parcel(number="1", state="in_transit")) is None


def test_the_reason_of_a_handover_changes_the_words() -> None:
    texts = {letters.handed_over(reason, 15) for reason in HandoffReason}
    assert len(texts) == 3
    assert all("15\u00a0хвилин" in text for text in texts)
