from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest

from commerce_hub.adapters.backoffice.odoo import Odoo, OdooApi, OdooExchange
from commerce_hub.contracts import (
    Author,
    Branch,
    Channel,
    Conversation,
    Delivery,
    Handler,
    HandoffReason,
    Listing,
    ListingOutcome,
    Marketplace,
    MarketplaceLine,
    MarketplaceOrder,
    Message,
    OrderLine,
    Payment,
    Proposal,
    StoredOrder,
)
from commerce_hub.errors import Refused, Unavailable
from tests.http_stub import HttpStub

NOW = datetime(2026, 12, 24, 10, 30, tzinfo=UTC)
CONVERSATION = UUID("00000000-0000-7000-8000-000000000001")
PROPOSAL = UUID("00000000-0000-7000-8000-000000000002")


@pytest.fixture
async def api(stub: HttpStub) -> AsyncIterator[OdooApi]:
    async with httpx.AsyncClient(timeout=5) as client:
        yield OdooApi(client, stub.url, "shop", "secret")


def proposal(branch: Branch | None) -> Proposal:
    return Proposal(
        id=PROPOSAL, conversation_id=CONVERSATION, first_name="Олена", last_name="Коваль",
        phone="+380671234567", branch=branch, payment=Payment.CASH_ON_DELIVERY,
        lines=(OrderLine(sku="TENT-2", name="Намет", quantity=2, price=Decimal("4200")),),
    )  # fmt: skip


async def test_a_call_carries_the_key_and_the_database(api: OdooApi, stub: HttpStub) -> None:
    stub.reply([{"sku": "TENT-2", "name": "Намет", "price": "4200.00", "currency": "UAH",
                 "available": 5}])  # fmt: skip
    (offer,) = await Odoo(api).offers(["TENT-2"])
    assert (offer.price, offer.available) == (Decimal("4200.00"), 5)
    request = stub.requests[0]
    assert request.path == "/json/2/product.product/hub_offers"
    assert request.json == {"skus": ["TENT-2"]}
    assert request.headers["authorization"] == "bearer secret"
    assert request.headers["x-odoo-database"] == "shop"


async def test_many_products_are_asked_for_in_parts(api: OdooApi, stub: HttpStub) -> None:
    offers = [
        {"sku": f"T-{n}", "name": "Намет", "price": "1.00", "currency": "UAH", "available": 1}
        for n in range(101)
    ]
    stub.reply(offers[:100])
    stub.reply(offers[100:])
    assert len(await Odoo(api).offers([offer["sku"] for offer in offers])) == 101  # type: ignore[misc]
    assert [len(request.json["skus"]) for request in stub.requests] == [100, 1]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (422, Refused),
        (401, Unavailable),
        (403, Unavailable),
        (404, Unavailable),
        (500, Unavailable),
    ],
)
async def test_only_bad_data_is_a_refusal(
    api: OdooApi, stub: HttpStub, status: int, expected: type[Exception]
) -> None:
    stub.reply({"name": "x", "message": "proposal.id must be a UUID"}, status)
    with pytest.raises(expected, match=f"hub_offers: {status} proposal.id must be"):
        await Odoo(api).offers(["TENT-2"])


async def test_the_catalogue_comes_in_parts(api: OdooApi, stub: HttpStub) -> None:
    row = {"sku": "TENT-2", "group": 7, "name": "Намет", "category": "Намети", "description": "",
           "attributes": {"Колір": "зелений"}, "active": True}  # fmt: skip
    stub.reply({"rows": [row], "next_id": 41, "as_of": "2026-12-24 10:00:00"})
    stub.reply({"rows": [], "next_id": None, "as_of": "2026-12-24 10:00:01"})
    odoo = Odoo(api)
    first = await odoo.changed_cards(None, None)
    last = await odoo.changed_cards(None, first.next_id)
    (card,) = first.rows
    assert (card.group, card.attributes) == ("7", {"Колір": "зелений"})
    assert (first.next_id, last.next_id) == ("41", None)
    assert first.as_of == "2026-12-24 09:55:00", "a long transaction may still be open in Odoo"
    assert [request.json["after_id"] for request in stub.requests] == [0, 41]


async def test_articles_delivery_and_orders(api: OdooApi, stub: HttpStub) -> None:
    odoo = Odoo(api)
    stub.reply({"rows": [{"id": 3, "title": "Оплата", "topic": "payment", "text": "…",
                          "active": True}], "as_of": "2026-12-24 10:00:00"})  # fmt: skip
    articles = await odoo.changed_articles(None)
    assert (articles.rows[0].id, articles.as_of) == ("3", "2026-12-24 09:55:00")
    stub.reply([{"ref": "lviv", "name": "Львів", "area": "Львівська", "kind": "місто"}])
    assert (await odoo.cities("льв"))[0].name == "Львів"
    stub.reply([{"ref": "l5", "number": "5", "name": "Відділення №5", "kind": "branch",
                 "max_weight": None}])  # fmt: skip
    assert (await odoo.branches("lviv", "5"))[0].number == "5"
    stub.reply({"available": True, "price": "85.00", "paid_by_shop": False,
                "arrives_on": "2026-12-26"})  # fmt: skip
    price = await odoo.delivery_price([("TENT-2", 1)], "lviv", None)
    assert (price.price, price.arrives_on) == (Decimal("85.00"), date(2026, 12, 26))
    stub.reply(None)
    assert await odoo.order_status("S00042", "+380671234567") is None


async def test_an_order_goes_out_with_text_for_money(api: OdooApi, stub: HttpStub) -> None:
    stub.reply({"order": "S00042", "total": "8400.00", "currency": "UAH"})
    branch = Branch(ref="l5", number="5", name="Відділення №5")
    placed = await Odoo(api).place_order(proposal(branch))
    assert (placed.number, placed.total) == ("S00042", Decimal("8400.00"))
    sent = stub.requests[0].json["proposal"]
    assert sent["lines"] == [{"sku": "TENT-2", "quantity": 2, "price": "4200.00"}]
    assert (sent["id"], sent["delivery"]) == (str(PROPOSAL), {"branch_ref": "l5"})
    with pytest.raises(Refused, match="needs the branch"):
        await Odoo(api).place_order(proposal(None))


async def test_a_conversation_that_waits_shows_why(api: OdooApi, stub: HttpStub) -> None:
    conversation = Conversation(
        id=CONVERSATION, channel=Channel.INSTAGRAM, chat_id="1", customer_name="О" * 200,
        customer_phone=None, handler=Handler.WAITING, revision=4,
        handoff_reason=HandoffReason.COMPLAINT, handoff_summary="Порвана стійка", handoff_at=NOW,
        episode_started_at=NOW, greeting=None, last_customer_seq=1, last_customer_at=NOW,
        answered_seq=0,
    )  # fmt: skip
    message = Message(
        id=PROPOSAL, seq=1, conversation_id=CONVERSATION, author=Author.OPERATOR, text="Вітаю",
        delivery=Delivery.FAILED, error="е" * 300, created_at=NOW,
    )  # fmt: skip
    stub.reply({"id": 1})
    await Odoo(api).mirror(conversation, [message], NOW)
    update: dict[str, Any] = stub.requests[0].json["update"]
    assert update["conversation"]["handoff"] == {
        "reason": "complaint", "summary": "Порвана стійка", "at": "2026-12-24 10:30:00",
    }  # fmt: skip
    assert len(update["conversation"]["customer_name"]) == 120
    assert (update["messages"][0]["delivery"], len(update["messages"][0]["error"])) == (
        "failed",
        200,
    )


async def test_marketplaces_and_1c(api: OdooApi, stub: HttpStub) -> None:
    exchange = OdooExchange(api)
    order = MarketplaceOrder(
        marketplace=Marketplace.PROM, id="77", phone="0671234567", total=Decimal("300"),
        payment_text="Частинами",
        lines=(MarketplaceLine(external_id="9", name="x", quantity=1, price=Decimal(300)),),
    )  # fmt: skip
    for state, needs_person in (("draft", True), ("sent", True), ("sale", False)):
        stub.reply({"order": "S00043", "state": state, "created": True})
        stored = StoredOrder(number="S00043", needs_person=needs_person)
        assert await exchange.import_marketplace_order(order) == stored
    sent = stub.requests[-1].json["order"]
    assert (sent["delivery"]["cash_on_delivery"], sent["total"]) == (None, "300.00")
    for state, needs_person in (("cancel", False), ("sale", True)):
        stub.reply({"order": "S00043", "state": state})
        stored = StoredOrder(number="S00043", needs_person=needs_person)
        assert await exchange.cancel_marketplace_order(Marketplace.PROM, "77") == stored
    assert stub.requests[-1].json == {"marketplace": "prom", "ref": "77"}
    stub.reply({"order": None, "state": None})
    assert await exchange.cancel_marketplace_order(Marketplace.PROM, "78") is None
    stub.reply([{"id": 1, "external_id": "9", "price": "4704.00", "quantity": 4}])
    (listing,) = await exchange.changed_listings(Marketplace.PROM)
    stub.reply(None)
    await exchange.report_listings(
        [ListingOutcome(listing=listing), ListingOutcome(listing=listing, problem="п" * 400)]
    )
    accepted, refused = stub.requests[-1].json["rows"]
    assert accepted == {"id": 1, "price": "4704.00", "quantity": 4}
    assert (refused["id"], len(refused["problem"])) == (1, 300)
    stub.reply({"received": 2, "created": 0, "changed": 1, "problems": ["X-1: no price"]})
    assert await exchange.import_products("s1", [{"ref": "1"}]) == ["X-1: no price"]
    assert Listing.model_validate(listing) == listing
