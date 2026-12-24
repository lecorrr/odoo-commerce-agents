"""Rozetka, Prom, KeyCRM and 1C as the hub's adapters meet them in the demo."""

import tomllib
from decimal import Decimal
from pathlib import Path

import pytest

from commerce_hub.adapters.marketplaces.prom import Prom
from commerce_hub.adapters.marketplaces.rozetka import Rozetka
from commerce_hub.contracts import (
    CancelReason,
    Listing,
    MarketplaceOrder,
)
from commerce_hub.errors import Refused
from tests.sandbox.conftest import SHOP_FILE, World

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


def test_the_file_of_the_shop_is_complete() -> None:
    data = tomllib.loads(Path(SHOP_FILE).read_text(encoding="utf-8"))
    skus = [row["sku"] for product in data["products"] for row in product["variants"]]
    assert len(skus) == len(set(skus))
    for product in data["products"]:
        has_choice = len(product["variants"]) > 1
        assert has_choice == ("option" in product), product["name"]
        assert all(("value" in row) == has_choice for row in product["variants"]), product["name"]
