from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest

from commerce_hub.adapters.backoffice.keycrm import KeyCrm
from commerce_hub.adapters.pace import Pace
from commerce_hub.contracts import (
    Author,
    Channel,
    Conversation,
    Delivery,
    Handler,
    HandoffReason,
    Message,
    OrderLine,
    Payment,
    Proposal,
)
from commerce_hub.errors import Refused, Unavailable
from tests.http_stub import HttpStub

NOW = datetime(2026, 12, 24, 10, 30, tzinfo=UTC)
PROPOSAL = UUID("00000000-0000-7000-8000-000000000002")


@pytest.fixture
async def crm(stub: HttpStub) -> AsyncIterator[KeyCrm]:
    async with httpx.AsyncClient(timeout=5) as client:
        pace = Pace("KeyCRM", 20, clock=lambda: 0.0)
        yield KeyCrm(client, stub.url, "key", source_id=3, pipeline_id=8, pace=pace)


def offer(sku: str | None = "TENT-2-GR", **changes: Any) -> dict[str, Any]:
    product = {"name": "Намет Горбан", "description": "Двомісний", "currency_code": "UAH",
               "is_archived": False}  # fmt: skip
    return {"id": 1, "product_id": 7, "sku": sku, "price": 4200.1, "quantity": 9, "in_reserve": 2,
            "properties": [{"name": "Колір", "value": "зелений"}], "product": product,
            **changes}  # fmt: skip


def page(*rows: dict[str, Any], total: int = 1, number: int = 1) -> dict[str, Any]:
    return {"total": total, "current_page": number, "per_page": 50, "data": list(rows)}


def order(source: str = "", **changes: Any) -> dict[str, Any]:
    return {"id": 1204, "source_uuid": source, "grand_total": 8400.2,
            "status": {"name": "Погодження"}, "shipping": {}, **changes}  # fmt: skip


def proposal() -> Proposal:
    return Proposal(
        id=PROPOSAL, conversation_id=PROPOSAL, first_name="Олена", last_name="Коваль",
        phone="+380671234567", address="Львів, відділення №5", payment=Payment.PREPAID,
        lines=(OrderLine(sku="TENT-2-GR", name="Намет", quantity=2, price=Decimal("4200.10")),),
    )  # fmt: skip


async def test_the_whole_catalogue_page_by_page(crm: KeyCrm, stub: HttpStub) -> None:
    archived = offer("OLD", product={"name": "Старий", "is_archived": True})
    stub.reply(page(offer(), offer(sku=None), archived, total=60))
    stub.reply(page(offer("MAT-1"), total=60, number=2))
    first = await crm.changed_cards(None, None)
    second = await crm.changed_cards(None, first.next_id)
    assert [(card.sku, card.active) for card in first.rows] == [("TENT-2-GR", True), ("OLD", False)]
    assert first.rows[0].name == "Намет Горбан (зелений)"
    assert (first.next_id, second.next_id) == ("2", None)
    assert stub.requests[1].query["page"] == ["2"]


async def test_a_card_names_its_category(crm: KeyCrm, stub: HttpStub) -> None:
    tent = offer(product={"name": "Намет", "category_id": 4})
    stub.reply(page(tent, offer("BAG", product={"name": "Рюкзак", "category_id": None}), total=60))
    stub.reply(page({"id": 4, "name": "Намети", "parent_id": None}))
    stub.reply(page(tent, total=60, number=2))
    first = await crm.changed_cards(None, None)
    second = await crm.changed_cards(None, first.next_id)
    assert [card.category for card in (*first.rows, *second.rows)] == ["Намети", "", "Намети"]
    # What is known is not asked for again: 20 requests a minute are for everything.
    assert [request.path for request in stub.requests] == [
        "/offers", "/products/categories", "/offers",
    ]  # fmt: skip
    assert stub.requests[1].query["filter[category_id]"] == ["4"]


async def test_a_category_with_a_new_name_is_noticed_in_the_next_round(
    crm: KeyCrm, stub: HttpStub
) -> None:
    for name in ("Намети", "Намети й тенти"):
        stub.reply(page(offer(product={"name": "Намет", "category_id": 4})))
        stub.reply(page({"id": 4, "name": name}))
        assert (await crm.changed_cards(None, None)).rows[0].category == name


async def test_what_has_no_price_yet_is_not_offered_for_nothing(
    crm: KeyCrm, stub: HttpStub
) -> None:
    stub.reply(page(offer(), offer("NEW", price=0), offer("NEWER", price=None)))
    assert [offer.sku for offer in await crm.offers(["TENT-2-GR", "NEW", "NEWER"])] == ["TENT-2-GR"]


async def test_what_is_reserved_cannot_be_sold(crm: KeyCrm, stub: HttpStub) -> None:
    stub.reply(page(offer(), offer("X", quantity=1, in_reserve=3)))
    first, second = await crm.offers(["TENT-2-GR", "X"])
    assert (first.price, first.available, second.available) == (Decimal("4200.1"), 7, 0)
    assert stub.requests[0].query["filter[sku]"] == ["TENT-2-GR,X"]


async def test_many_products_are_asked_for_in_parts(crm: KeyCrm, stub: HttpStub) -> None:
    stub.reply(page(offer("T-0")))
    stub.reply(page(offer("T-50")))
    found = await crm.offers([f"T-{number}" for number in range(51)])
    assert [offer.sku for offer in found] == ["T-0", "T-50"]
    assert stub.requests[1].query["filter[sku]"] == ["T-50"]


async def test_an_order_is_made_once(crm: KeyCrm, stub: HttpStub) -> None:
    stub.reply(page())
    stub.reply(order(str(PROPOSAL)), 201)
    placed = await crm.place_order(proposal())
    assert (placed.number, placed.total) == ("1204", Decimal("8400.2"))
    sent = stub.requests[1].json
    assert (sent["source_id"], sent["source_uuid"]) == (3, str(PROPOSAL))
    assert sent["shipping"]["shipping_receive_point"] == "Львів, відділення №5"
    assert sent["payments"] == [
        {"payment_method": "Передоплата", "amount": 8400.2, "status": "not_paid"}
    ]
    stub.reply(page(order("other"), order(str(PROPOSAL))))
    assert (await crm.place_order(proposal())).number == "1204"
    assert [request.method for request in stub.requests] == ["GET", "POST", "GET"]


async def test_an_order_is_shown_to_its_own_phone_only(crm: KeyCrm, stub: HttpStub) -> None:
    shipping = {"tracking_code": "20450000000001", "shipping_status": "in_transit",
                "shipping_receive_point": "Відділення №5"}  # fmt: skip
    stub.reply(page(order(shipping=shipping)))
    stub.reply(page(order()))
    found = await crm.order_status("№1204", "067 123 45 67")
    assert found is not None
    assert (found.state, found.parcel and found.parcel.number) == ("Погодження", "20450000000001")
    assert stub.requests[0].query["filter[buyer_phone]"] == ["+380671234567"]
    assert await crm.order_status("999", "0671234567") is None
    assert await crm.order_status("1204", "не знаю") is None


async def test_a_hand_over_is_a_card_with_the_whole_story(crm: KeyCrm, stub: HttpStub) -> None:
    conversation = Conversation(
        id=PROPOSAL, channel=Channel.WEB, chat_id="1", customer_name="Олена",
        customer_phone="+380671234567", handler=Handler.WAITING, revision=4,
        handoff_reason=HandoffReason.COMPLAINT, handoff_summary="Порвана стійка", handoff_at=NOW,
        episode_started_at=NOW, greeting=None, last_customer_seq=1, last_customer_at=NOW,
        answered_seq=0,
    )  # fmt: skip
    message = Message(
        id=PROPOSAL, seq=1, conversation_id=PROPOSAL, author=Author.CUSTOMER,
        text="Стійка тріснула", delivery=Delivery.RECEIVED, created_at=NOW,
    )  # fmt: skip
    stub.reply({"id": 5}, 201)
    await crm.ask_to_contact(conversation, [message])
    card = stub.requests[0].json
    assert (card["pipeline_id"], card["contact"]["phone"]) == (8, "+380671234567")
    assert "Порвана стійка" in card["manager_comment"]
    assert "Клієнт: Стійка тріснула" in card["manager_comment"]


@pytest.mark.parametrize(
    ("status", "expected"), [(422, Refused), (401, Unavailable), (429, Unavailable)]
)
async def test_what_keycrm_says_no_to(
    crm: KeyCrm, stub: HttpStub, status: int, expected: type[Exception]
) -> None:
    stub.reply({"message": "The given data was invalid"}, status)
    with pytest.raises(expected, match=f"KeyCRM: {status} The given data"):
        await crm.offers(["X"])


class Seconds:
    now = 0.0

    def __init__(self) -> None:
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


async def test_the_limit_is_kept_and_customers_go_first() -> None:
    clock = Seconds()
    pace = Pace("KeyCRM", 4, clock=clock, sleep=clock.sleep)
    await pace.turn(background=True)
    await pace.turn(background=True)
    with pytest.raises(Unavailable, match="limit of requests") as caught:
        await pace.turn(background=True)
    assert caught.value.retry_after == 60
    await pace.turn()
    await pace.turn()
    with pytest.raises(Unavailable):
        await pace.turn()  # a minute is too long to keep somebody waiting
    clock.now = 57
    await pace.turn()  # three seconds are not
    assert (clock.slept, clock.now) == ([3], 60)
