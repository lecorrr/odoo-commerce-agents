"""The hub's adapter and our modules in Odoo, talking to each other for real.

Both sides have their own tests, against a stub and against Odoo. Only here can it show that they
mean the same thing.
"""

import asyncio
import tomllib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from commerce_hub.adapters.backoffice.odoo import Odoo, OdooApi, OdooExchange
from commerce_hub.contracts import (
    Author,
    Branch,
    Channel,
    City,
    Conversation,
    Delivery,
    Handler,
    HandoffReason,
    ListingOutcome,
    Marketplace,
    MarketplaceLine,
    MarketplaceOrder,
    Message,
    OrderLine,
    Payment,
    Proposal,
)
from commerce_hub.errors import Refused, Unavailable
from tests.stack.conftest import ROOT, Shopkeeper, Stack, until

pytestmark = pytest.mark.stack

TENT = "TENT-K2-GRN"


@pytest.fixture
async def api(settings: dict[str, str]) -> AsyncIterator[OdooApi]:
    async with httpx.AsyncClient(timeout=60) as client:
        url = f"http://127.0.0.1:{settings['ODOO_PORT']}"
        yield OdooApi(client, url, "odoo", settings["ODOO_API_KEY"])


@pytest.fixture
def odoo(api: OdooApi) -> Odoo:
    return Odoo(api)


@pytest.fixture
def exchange(api: OdooApi) -> OdooExchange:
    return OdooExchange(api)


@pytest.fixture
def shopkeeper(stack: Stack) -> Shopkeeper:
    return stack.shopkeeper


async def lviv(odoo: Odoo) -> tuple[City, Branch]:
    (city,) = [c for c in await odoo.cities("Львів") if c.name == "Львів"]
    branch = next(b for b in await odoo.branches(city.ref, "5") if b.number == "5")
    return city, branch


async def proposal(odoo: Odoo, **changes: Any) -> Proposal:
    city, branch = await lviv(odoo)
    (offer,) = await odoo.offers([TENT])
    values = {
        "id": uuid4(),
        "conversation_id": uuid4(),
        "lines": (OrderLine(sku=TENT, name=offer.name, quantity=1, price=offer.price),),
        "first_name": "Олена",
        "last_name": "Коваленко",
        "phone": "+380670000001",
        "city": city,
        "branch": branch,
        "payment": Payment.CASH_ON_DELIVERY,
    }
    return Proposal.model_validate({**values, **changes})


# What the assistant reads


def now_in_odoo() -> str:
    """The time of a page itself lies a little back, and a shop can be younger than that."""
    return f"{datetime.now(UTC):%Y-%m-%d %H:%M:%S}"


async def test_the_catalogue_arrives_whole_and_page_by_page(odoo: Odoo) -> None:
    shop = tomllib.loads((ROOT / "demo" / "shop.toml").read_text(encoding="utf-8"))
    skus = {row["sku"] for product in shop["products"] for row in product["variants"]}
    page = await odoo.changed_cards(None, None)
    cards = {card.sku: card for card in page.rows if card.active}
    assert skus <= set(cards)
    green, orange = cards[TENT], cards["TENT-K2-ORG"]
    assert green.group == orange.group
    assert (green.name, green.category) == ("Намет «Карпати 2»", "Намети")
    assert (green.attributes["Колір"], orange.attributes["Колір"]) == ("зелений", "помаранчевий")
    assert green.attributes["Кількість місць"] == "2"
    assert (await odoo.changed_cards(now_in_odoo(), None)).rows == ()


async def test_articles_arrive_with_their_topics(odoo: Odoo) -> None:
    page = await odoo.changed_articles(None)
    delivery = next(article for article in page.rows if article.topic == "delivery")
    assert "3000 грн" in delivery.text
    assert (await odoo.changed_articles(now_in_odoo())).rows == ()


async def test_offers_have_the_price_and_the_stock(odoo: Odoo) -> None:
    offers = {offer.sku: offer for offer in await odoo.offers([TENT, "TENT-S4-BLU", "NOPE"])}
    assert set(offers) == {TENT, "TENT-S4-BLU"}
    assert offers[TENT].price == Decimal(4200)
    assert "зелений" in offers[TENT].name
    assert offers["TENT-S4-BLU"].available == 0


async def test_delivery_is_priced_and_free_from_a_sum(odoo: Odoo) -> None:
    city, branch = await lviv(odoo)
    cheap = await odoo.delivery_price([("LAMP-HEAD", 1)], city.ref, branch.ref)
    dear = await odoo.delivery_price([(TENT, 1)], city.ref, branch.ref)
    assert cheap.available
    assert (cheap.price or 0) > 0
    assert (cheap.paid_by_shop, dear.paid_by_shop) == (False, True)
    assert cheap.arrives_on


async def test_a_parcel_too_heavy_for_a_locker_is_refused_with_a_reason(odoo: Odoo) -> None:
    city, _ = await lviv(odoo)
    locker = next(b for b in await odoo.branches(city.ref, "поштомат") if b.kind == "locker")
    price = await odoo.delivery_price([(TENT, 20)], city.ref, locker.ref)
    assert not price.available
    assert "20" in (price.reason or "")


# Orders


async def test_an_order_is_placed_once_and_waits_for_a_person(
    odoo: Odoo, shopkeeper: Shopkeeper
) -> None:
    wanted = await proposal(odoo)
    first, second = await odoo.place_order(wanted), await odoo.place_order(wanted)
    assert first == second
    (order,) = await shopkeeper.find(
        "sale.order", [("name", "=", first.number)], "state", "assistant_review", "amount_total"
    )
    assert (order["state"], order["assistant_review"]) == ("draft", "to_review")
    assert Decimal(str(order["amount_total"])) == first.total == wanted.total
    status = await odoo.order_status(first.number, "0670000001")
    assert status is not None
    assert (status.state, status.total) == ("checking", first.total)
    assert await odoo.order_status(first.number, "0679999999") is None


async def test_requests_that_overlap_are_stored_once(odoo: Odoo, shopkeeper: Shopkeeper) -> None:
    """We repeat a request that ran out of time, and Odoo may still be busy with the first one."""
    wanted = await proposal(odoo)
    chat = conversation(Handler.ASSISTANT, 1, id=wanted.conversation_id)
    async with asyncio.TaskGroup() as group:
        placed = [group.create_task(odoo.place_order(wanted)) for _ in range(4)]
        for _ in range(4):
            group.create_task(odoo.mirror(chat, [], None))
    (number,) = {task.result().number for task in placed}
    await odoo.mirror(chat, [], None)
    (stored,) = await shopkeeper.find(
        "assistant.conversation", [("hub_ref", "=", str(chat.id))], "order_ids"
    )
    (order,) = await shopkeeper.find("sale.order", [("name", "=", number)], "id")
    assert stored["order_ids"] == [order["id"]]


async def test_an_order_to_a_branch_that_closed_is_refused(odoo: Odoo) -> None:
    gone = Branch(ref="gone", number="5", name="Відділення №5")
    with pytest.raises(Refused, match="422"):
        await odoo.place_order(await proposal(odoo, branch=gone))


async def test_a_wrong_key_is_trouble_and_not_a_refusal(settings: dict[str, str]) -> None:
    async with httpx.AsyncClient(timeout=30) as client:
        url = f"http://127.0.0.1:{settings['ODOO_PORT']}"
        with pytest.raises(Unavailable, match="401"):
            await Odoo(OdooApi(client, url, "odoo", "wrong")).check()


async def test_the_key_of_the_hub_opens_nothing_else(api: OdooApi, odoo: Odoo) -> None:
    await odoo.place_order(await proposal(odoo))  # so that there is something to see
    # The account is one of a customer without orders, and those see none.
    assert await api.call("sale.order", "search_read", fields=["name"]) == []
    for model in ("res.partner", "assistant.conversation", "ir.config_parameter"):
        with pytest.raises(Unavailable, match="403"):
            await api.call(model, "search_read")
    with pytest.raises(Unavailable, match="403"):
        await api.call(
            "sale.order", "automation_digest",
            since="2026-12-23 22:00:00", until="2026-12-24 22:00:00",
        )  # fmt: skip


# Conversations


def conversation(handler: Handler, revision: int, **changes: Any) -> Conversation:
    now = datetime.now(tz=UTC)
    waiting = handler is Handler.WAITING
    values = {
        "id": uuid4(), "channel": Channel.INSTAGRAM, "chat_id": "1", "customer_name": "Олена",
        "customer_phone": None, "handler": handler, "revision": revision,
        "handoff_reason": HandoffReason.COMPLAINT if waiting else None,
        "handoff_summary": "Намет протікає" if waiting else None,
        "handoff_at": now if waiting else None, "episode_started_at": now, "greeting": None,
        "last_customer_seq": 1, "last_customer_at": now, "answered_seq": 0,
    }  # fmt: skip
    return Conversation.model_validate({**values, **changes})


async def test_a_conversation_is_shown_to_the_operators(odoo: Odoo, shopkeeper: Shopkeeper) -> None:
    chat = conversation(Handler.WAITING, 2)
    message = Message(
        id=uuid4(), seq=1, conversation_id=chat.id, author=Author.CUSTOMER,
        text="Намет протікає!", delivery=Delivery.RECEIVED, created_at=datetime.now(tz=UTC),
    )  # fmt: skip
    await odoo.mirror(chat, [message], datetime.now(tz=UTC))
    await odoo.mirror(chat, [message], datetime.now(tz=UTC))  # a repeat changes nothing
    (row,) = await shopkeeper.find(
        "assistant.conversation", [("hub_ref", "=", str(chat.id))],
        "state", "handoff_reason", "handoff_summary", "channel", "line_ids",
    )  # fmt: skip
    assert (row["state"], row["channel"], len(row["line_ids"])) == ("waiting", "instagram", 1)
    assert (row["handoff_reason"], row["handoff_summary"]) == ("complaint", "Намет протікає")


# Marketplaces


@pytest.mark.parametrize("marketplace", list(Marketplace))
async def test_a_marketplace_order_is_written_once(
    stack: Stack, exchange: OdooExchange, marketplace: Marketplace
) -> None:
    order = await stack.bought(marketplace)
    # The worker of the demo brings it too, perhaps at this very moment.
    (stored,) = {await exchange.import_marketplace_order(order) for _ in range(2)}
    assert not stored.needs_person
    (row,) = await stack.shopkeeper.find(
        "sale.order", [("marketplace_order_ref", "=", order.id)], "name", "state", "amount_total"
    )
    assert row["name"] == stored.number
    assert (row["state"], Decimal(str(row["amount_total"]))) == ("sale", order.total)


async def test_an_order_that_the_customer_cancelled_is_cancelled(
    stack: Stack, exchange: OdooExchange
) -> None:
    order = await stack.bought(Marketplace.PROM)
    await exchange.import_marketplace_order(order)
    cancelled = await exchange.cancel_marketplace_order(order.marketplace, order.id)
    assert cancelled
    assert not cancelled.needs_person
    (row,) = await stack.shopkeeper.find(
        "sale.order", [("marketplace_order_ref", "=", order.id)], "state"
    )
    assert row["state"] == "cancel"
    assert await exchange.cancel_marketplace_order(order.marketplace, "0") is None


async def test_an_unclear_order_is_kept_for_a_person(
    exchange: OdooExchange, shopkeeper: Shopkeeper, ref: str
) -> None:
    line = MarketplaceLine(external_id="?", sku=TENT, name="Намет", quantity=1, price=Decimal(4452))
    unclear = MarketplaceOrder(
        marketplace=Marketplace.PROM, id=ref[:20], last_name="Мельник", delivery_text="самовивіз",
        cash_on_delivery=None, payment_text="Домовлюсь", lines=(line,), total=line.price,
    )  # fmt: skip
    stored = await exchange.import_marketplace_order(unclear)
    assert stored.needs_person
    (row,) = await shopkeeper.find(
        "sale.order", [("name", "=", stored.number)], "state", "marketplace_note"
    )
    assert row["state"] == "draft"
    assert row["marketplace_note"]


async def test_what_changed_is_listed_until_it_was_reported(exchange: OdooExchange) -> None:
    for marketplace in Marketplace:

        async def nothing_left(marketplace: Marketplace = marketplace) -> bool:
            return not await exchange.changed_listings(marketplace)

        # The hub of the running shop asks for them too, and may have been quicker.
        if rows := await exchange.changed_listings(marketplace):
            await exchange.report_listings([ListingOutcome(listing=row) for row in rows])
        await until(nothing_left, f"{marketplace} to be up to date")


# 1C


async def test_1c_owns_the_price_and_takes_orders_once(
    exchange: OdooExchange, odoo: Odoo, shopkeeper: Shopkeeper, ref: str
) -> None:
    session, sku = ref, f"NEW-{ref[:8]}"
    product = {"ref": ref, "sku": sku, "name": "СКЛАДАНИЙ СТІЛ", "category": "Меблі"}
    assert await exchange.import_products(session, [product]) == []
    offer = {"ref": ref, "price": "1500.00", "quantity": "3"}
    assert await exchange.import_offers(session, [offer]) == []
    assert await odoo.offers([sku]) == []  # nobody has looked at it yet
    ids = await shopkeeper.call("product.product", "search", [("default_code", "=", sku)])
    await shopkeeper.call("product.product", "write", ids, {"sale_ok": True, "weight": 5})
    (shown,) = await odoo.offers([sku])
    assert (shown.price, shown.available) == (Decimal(1500), 3)

    placed = await odoo.place_order(await proposal(odoo))
    (order,) = await shopkeeper.find("sale.order", [("name", "=", placed.number)], "id")
    await shopkeeper.approve(order["id"])
    documents = {document["number"]: document for document in await exchange.orders_for_1c()}
    assert documents[placed.number]["lines"][0]["sku"] == TENT
    await exchange.orders_taken_by_1c(session, [document["id"] for document in documents.values()])
    assert placed.number not in {row["number"] for row in await exchange.orders_for_1c()}


def test_every_method_of_the_adapter_is_called_here() -> None:
    """A new method without a line in this file is a contract that nobody has checked."""
    here = Path(__file__).read_text(encoding="utf-8")
    for adapter in (Odoo, OdooExchange):
        for name in vars(adapter):
            if not name.startswith("_") and callable(getattr(adapter, name)):
                assert f".{name}(" in here, f"{adapter.__name__}.{name}"
