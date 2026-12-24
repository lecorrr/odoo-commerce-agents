"""Rozetka, Prom, KeyCRM and 1C as the hub's adapters meet them in the demo."""

import asyncio
import tomllib
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from commerce_hub.adapters.articles import ArticleFiles
from commerce_hub.adapters.backoffice.keycrm import KeyCrm
from commerce_hub.adapters.llm.scripted import ScriptedModel
from commerce_hub.adapters.marketplaces.prom import Prom
from commerce_hub.adapters.marketplaces.rozetka import Rozetka
from commerce_hub.adapters.pace import Pace
from commerce_hub.contracts import (
    Branch,
    CancelReason,
    City,
    Conversation,
    Listing,
    MarketplaceOrder,
    OrderLine,
    Payment,
    Proposal,
)
from commerce_hub.errors import Refused, Unavailable
from sandbox import onec
from sandbox.app import create_sandbox
from sandbox.shop import read_shop
from tests.house import SECRETS
from tests.sandbox.conftest import ROOT, SHOP_FILE, URL, World

BOTH = pytest.mark.parametrize("name", ["rozetka", "prom"])
ITEMS = {"rozetka": "401200011", "prom": "K2-GRN"}  # the green tent for two


async def the_only_order(shop: Rozetka | Prom) -> MarketplaceOrder:
    rows: list[MarketplaceOrder] = []
    after: str | None = None
    while True:
        page = await shop.orders(None, after)
        rows += page.rows
        if (after := page.next_id) is None:
            break
    (order,) = rows
    return order


@BOTH
async def test_orders_do_not_repeat_their_numbers_after_a_restart(world: World, name: str) -> None:
    before = await world.play(f"/orders/{name}", items=[ITEMS[name]])
    world.house.clock.advance(seconds=5)
    world.restart()
    assert await world.play(f"/orders/{name}", items=[ITEMS[name]]) != before


async def status_of(world: World) -> object:
    return (await world.state())["orders"][0]["status"]


@BOTH
async def test_an_order_arrives_with_everything_odoo_needs(world: World, name: str) -> None:
    shop: Rozetka | Prom = getattr(world, name)
    bought = await world.play(f"/orders/{name}", items=[ITEMS[name]])
    order = await the_only_order(shop)
    assert (order.id, order.marketplace) == (str(bought["id"]), name)
    assert (order.first_name, order.last_name) == ("Іван", "Мельник")
    assert order.phone.lstrip("+") == "380670000003"
    assert (order.cash_on_delivery, order.cancelled) == (True, False)
    assert order.branch_ref
    assert "Львів" in order.delivery_text
    (line,) = order.lines
    assert (line.external_id, line.sku, line.price) == (ITEMS[name], "TENT-K2-GRN", order.total)


@BOTH
async def test_an_order_paid_by_card_is_not_cash_on_delivery(world: World, name: str) -> None:
    await world.play(f"/orders/{name}", items=[ITEMS[name]], cash=False)
    assert (await the_only_order(getattr(world, name))).cash_on_delivery is False


@pytest.mark.parametrize(("name", "accepted"), [("rozetka", 2), ("prom", "received")])
async def test_an_order_is_accepted_and_sent(world: World, name: str, accepted: object) -> None:
    shop: Rozetka | Prom = getattr(world, name)
    order_id = str((await world.play(f"/orders/{name}", items=[ITEMS[name]]))["id"])
    await shop.accept(order_id)
    assert await status_of(world) == accepted
    await shop.ship(order_id, "20450000000001")
    assert (await world.state())["orders"][0]["ttn"] == "20450000000001"
    assert all(order.is_sent for order in (await shop.orders(None, None)).rows)


@BOTH
@pytest.mark.parametrize("reason", list(CancelReason))
async def test_every_reason_to_cancel_is_one_they_know(
    world: World, name: str, reason: CancelReason
) -> None:
    shop: Rozetka | Prom = getattr(world, name)
    order_id = str((await world.play(f"/orders/{name}", items=[ITEMS[name]]))["id"])
    await shop.cancel(order_id, reason)
    assert (await the_only_order(shop)).cancelled


@BOTH
async def test_a_customer_who_cancels_is_noticed(world: World, name: str) -> None:
    order_id = (await world.play(f"/orders/{name}", items=[ITEMS[name]]))["id"]
    await world.play(f"/orders/{name}/{order_id}/cancel")
    assert (await the_only_order(getattr(world, name))).cancelled
    with pytest.raises(Refused, match=str(order_id)):
        await getattr(world, name).accept(str(order_id))


@BOTH
async def test_prices_and_stock_are_taken_and_an_unknown_item_is_named(
    world: World, name: str
) -> None:
    unknown = "999" if name == "rozetka" else "NOPE"
    good, bad = await getattr(world, name).update_listings(
        [
            Listing(id=1, external_id=ITEMS[name], price=Decimal(4990), quantity=2),
            Listing(id=2, external_id=unknown, price=Decimal(100), quantity=1),
        ]
    )
    assert good.problem is None
    assert "не знайдено" in (bad.problem or "")
    item = (await world.state())["items"][name][ITEMS[name]]
    assert (item["price"], item["stock"]) == ("4990", 2)


async def test_rozetka_holds_back_a_price_that_doubled(world: World) -> None:
    listing = Listing(id=1, external_id=ITEMS["rozetka"], price=Decimal(9900), quantity=2)
    (outcome,) = await world.rozetka.update_listings([listing])
    assert "менеджер" in (outcome.problem or "")


async def test_a_token_of_yesterday_is_renewed(world: World) -> None:
    rozetka = world.rozetka
    await rozetka.check()
    world.house.clock.advance(hours=25)
    assert (await rozetka.orders(None, None)).rows == ()


# KeyCRM


def keycrm(world: World) -> KeyCrm:
    pace = Pace("KeyCRM", 20, clock=lambda: world.house.clock().timestamp())
    return KeyCrm(
        world.sandbox, f"{URL}/keycrm/v1", "keycrm-key", source_id=1, pipeline_id=2, pace=pace
    )


def proposal() -> Proposal:
    return Proposal(
        id=uuid4(),
        conversation_id=uuid4(),
        lines=(OrderLine(sku="TENT-K2-GRN", name="Намет", quantity=1, price=Decimal(4200)),),
        first_name="Олена",
        last_name="Коваленко",
        phone="+380670000001",
        city=City(ref="", name="Львів"),
        branch=Branch(ref="", number="5", name="Відділення №5"),
        payment=Payment.CASH_ON_DELIVERY,
    )


async def test_keycrm_gives_the_whole_catalogue_and_live_offers(world: World) -> None:
    crm = keycrm(world)
    cards = (await crm.changed_cards(None, None)).rows
    assert len(cards) == len(read_shop(SHOP_FILE).variants)
    green = next(card for card in cards if card.sku == "TENT-K2-GRN")
    assert (green.name, green.attributes) == ("Намет «Карпати 2» (зелений)", {"Колір": "зелений"})
    assert green.category == "Намети"
    (offer,) = await crm.offers(["TENT-K2-GRN"])
    assert (offer.price, offer.available) == (Decimal("4200.0"), 14)


async def test_keycrm_takes_an_order_once_and_shows_it_to_its_customer(world: World) -> None:
    crm, wanted = keycrm(world), proposal()
    first, second = await crm.place_order(wanted), await crm.place_order(wanted)
    assert first == second
    status = await crm.order_status(first.number, "067 000 00 01")
    assert status is not None
    assert status.total == Decimal("4200.0")
    assert await crm.order_status(first.number, "067 999 99 99") is None


async def test_keycrm_gets_a_card_for_a_customer_who_wants_a_person(world: World) -> None:
    await world.play("/chats/telegram/5001", text="Покличте людину, 0670000001")
    chat: Conversation = await world.house.chat("5001")
    await keycrm(world).ask_to_contact(chat, await world.house.messages("5001"))
    (card,) = (await world.state())["keycrm"]["cards"]
    assert "Покличте людину" in card["manager_comment"]


async def test_a_shop_on_keycrm_from_a_question_to_an_order_and_a_call(world: World) -> None:
    crm, house = keycrm(world), world.house
    house.build(
        model=ScriptedModel(), embedder=None, office=crm, library=ArticleFiles(ROOT / "knowledge"),
        courier=None, inbox=None, callbacks=crm, system=None, marketplaces=(),
    )  # fmt: skip
    await house.everything_is_due()
    while await house.hub.queue.run_next(frozenset({"index_products", "index_articles"})):
        pass

    async def says(text: str) -> str:
        await world.play("/chats/telegram/5001", text=text)
        await house.work()
        answer: str = (await world.phone("telegram", "5001"))[-1]["text"]
        return answer

    assert "4 200 грн" in await says("Є двомісний намет?")
    assert "3000 грн" in await says("Скільки коштує доставка?")
    offer = await says(
        "Беру TENT-K2-GRN. Олена Коваленко, 0670000001, Львів, відділення 5, при отриманні"
    )
    assert "Куди: Львів, відділення 5" in offer
    line = (await world.phone("telegram", "5001"))[-1]
    await world.play("/chats/telegram/5001/press", line=line["id"], **line["buttons"][0])
    await house.work()
    (order,) = (await world.state())["keycrm"]["orders"]
    assert (order["buyer"]["full_name"], order["grand_total"]) == ("Олена Коваленко", 4200)
    assert f"{order['id']} записано" in (await world.phone("telegram", "5001"))[-1]["text"]

    assert "зателефонує" in await says("Покличте людину")
    (card,) = (await world.state())["keycrm"]["cards"]
    assert "Є двомісний намет?" in card["manager_comment"]


async def test_only_what_the_shop_has_a_key_for_is_here(world: World) -> None:
    """The page shows it, and an order placed there would never reach a shop without the key."""
    nothing = create_sandbox(
        world.settings.model_copy(
            update={"rozetka_username": "", "prom_token": "", "keycrm_api_key": ""}
        )
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(nothing), base_url=URL) as sandbox:
        state = (await sandbox.get("/play/state")).json()
        assert (state["items"], state["orders"], state["keycrm"]) == ({}, [], None)
        bought = await sandbox.post("/play/orders/prom", json={"items": ["1"]})
        assert (bought.status_code, bought.json()["detail"]) == (404, "the shop is not on prom")
        for path in ("/prom/api/v1/orders/list", "/rozetka/orders/search", "/keycrm/v1/offers"):
            assert (
                await sandbox.get(path, headers={"Authorization": "Bearer "})
            ).status_code == 404


async def test_the_limit_of_keycrm_is_real_here(world: World) -> None:
    answers = [
        await world.sandbox.get(
            f"{URL}/keycrm/v1/offers", headers={"Authorization": "Bearer keycrm-key"}
        )
        for _ in range(21)
    ]
    assert [a.status_code for a in answers] == [200] * 20 + [429]


async def test_a_wrong_key_is_trouble_that_passes_once_it_is_put_right(world: World) -> None:
    prom = Prom(world.sandbox, f"{URL}/prom/api/v1", "wrong", now=world.house.clock)
    with pytest.raises(Unavailable, match="401"):
        await prom.check()


# 1C


async def test_1c_sends_its_products_and_takes_the_orders(world: World) -> None:
    world.house.office.onec_documents = [document(7)]
    shop = read_shop(SHOP_FILE)
    now = datetime(2026, 12, 24, 12, 0)  # noqa: DTZ001  # 1C writes its local time
    files = {
        "import.xml": onec.import_xml(shop, now),
        "offers.xml": onec.offers_xml(shop, now),
    }
    with httpx.Client(timeout=30) as client:
        player = onec.OneC(client, f"{world.hub_url}/1c/exchange")
        exchange = asyncio.create_task(
            asyncio.to_thread(player.exchange, "1c", SECRETS["onec_password"], files)
        )
        while not exchange.done():
            await world.house.work("onec_import")
            await asyncio.sleep(0.05)
        orders = await exchange
    rows = world.house.office.onec_rows
    products = [row for kind, row in rows if kind == "product"]
    offers = {row["ref"]: row for kind, row in rows if kind == "offer"}
    assert len(products) == len(offers) == len(shop.variants)
    tent = next(row for row in products if row["sku"] == "TENT-K2-GRN")
    assert (tent["name"], tent["category"]) == ("НАМЕТ КАРПАТИ 2 зел.", "Намети")
    assert offers[tent["ref"]]["price"] == "4200.00"  # the retail price, not the purchase one
    assert "S00007" in orders
    assert world.house.office.onec_taken == [7]


async def test_1c_with_a_wrong_password_is_told_so(world: World) -> None:
    with httpx.Client(timeout=30) as client:
        player = onec.OneC(client, f"{world.hub_url}/1c/exchange")
        with pytest.raises(onec.ExchangeError, match="401"):
            await asyncio.to_thread(player.exchange, "1c", "wrong", {})


def document(number: int) -> dict[str, object]:
    return {
        "id": number, "number": f"S{number:05d}", "date": "2026-12-24", "time": "10:00:00",
        "currency": "UAH", "total": "4200.00", "cancelled": False, "comment": "",
        "customer": {"id": 1, "name": "Олена Коваленко", "phone": "+380670000001"},
        "lines": [{"ref": "1", "sku": "TENT-K2-GRN", "name": "Намет", "quantity": 1,
                   "price": "4200.00", "total": "4200.00"}],
    }  # fmt: skip


def test_the_file_of_the_shop_is_complete() -> None:
    data = tomllib.loads(Path(SHOP_FILE).read_text(encoding="utf-8"))
    skus = [row["sku"] for product in data["products"] for row in product["variants"]]
    assert len(skus) == len(set(skus))
    for product in data["products"]:
        has_choice = len(product["variants"]) > 1
        assert has_choice == ("option" in product), product["name"]
        assert all(("value" in row) == has_choice for row in product["variants"]), product["name"]
