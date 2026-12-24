import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from commerce_hub.adapters.marketplaces.prom import Prom
from commerce_hub.adapters.marketplaces.rozetka import Rozetka
from commerce_hub.contracts import CancelReason, Listing
from commerce_hub.errors import Refused, Unavailable
from tests.http_stub import HttpStub

NOW = datetime(2026, 12, 24, 10, 30, tzinfo=UTC)
LISTINGS = [
    Listing(id=1, external_id="9001", price=Decimal("4704.00"), quantity=4),
    Listing(id=2, external_id="9002", price=Decimal("300.00"), quantity=0),
]


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=5) as connection:
        yield connection


# Rozetka


@pytest.fixture
def rozetka(client: httpx.AsyncClient, stub: HttpStub) -> Rozetka:
    return Rozetka(client, stub.url, "shop", "pass word", now=lambda: NOW)


def signed_in(stub: HttpStub, given: str = "t1") -> None:
    stub.reply({"success": True, "content": {"access_token": given}})


def rozetka_order(**changes: Any) -> dict[str, Any]:
    delivery = {
        "delivery_service_name": "Нова Пошта", "name_logo": "nova-pochta", "ref_id": "lviv-5",
        "recipient_title": "Мельник Іван Петрович", "place_street": "вул. Зелена",
        "place_number": "5", "city": {"title": "Львов", "name_ua": "Львів"},
    }  # fmt: skip
    purchase = {
        "item_id": 9001, "item_name": "Намет", "quantity": 1, "price": "4900.00",
        "price_with_discount": "4704.00", "item": {"article": "", "price_offer_id": "TENT-2"},
    }  # fmt: skip
    return {
        "id": 812345678, "amount": "4900.00", "amount_with_discount": "4704.00", "status": 1,
        "status_group": 1, "comment": "Без дзвінка", "user_phone": "380670000003",
        "payment_type": "cash", "payment_type_name": "Готівка", "delivery": delivery,
        "purchases": [purchase], **changes,
    }  # fmt: skip


def found(*orders: dict[str, Any], pages: int = 1) -> dict[str, Any]:
    return {"success": True, "content": {"orders": list(orders), "_meta": {"pageCount": pages}}}


async def test_an_order_of_rozetka(rozetka: Rozetka, stub: HttpStub) -> None:
    signed_in(stub)
    stub.reply(found(rozetka_order()))
    (order,) = (await rozetka.orders(None, None)).rows
    assert (order.first_name, order.last_name, order.phone) == ("Іван", "Мельник", "380670000003")
    assert (order.branch_ref, order.cash_on_delivery) == ("lviv-5", True)
    assert order.delivery_text == "Нова Пошта, Львів, вул. Зелена, №5"
    assert (order.lines[0].sku, order.lines[0].price, order.total) == (
        "TENT-2",
        Decimal("4704.00"),
        Decimal("4704.00"),
    )
    login, search = stub.requests
    assert base64.b64decode(login.json["password"]).decode() == "pass word"
    assert search.headers["authorization"] == "Bearer t1"


async def test_open_orders_first_then_the_cancelled_ones(rozetka: Rozetka, stub: HttpStub) -> None:
    signed_in(stub)
    stub.reply(found(rozetka_order(), pages=2))
    stub.reply(found(rozetka_order(), pages=2))
    stub.reply(found(rozetka_order(status_group=3)))
    pages = []
    after = None
    while True:
        page = await rozetka.orders(None, after)
        pages.append(page)
        if (after := page.next_id) is None:
            break
    assert [page.rows[0].cancelled for page in pages] == [False, False, True]
    _, to_send, _, cancelled = (request.query for request in stub.requests)
    assert (to_send["type"], to_send["ttn"]) == (["1"], ["0"])
    # An order of last month can be cancelled today.
    assert (cancelled["type"], cancelled["status_updated_from"]) == (["3"], ["2026-12-21"])
    assert not {"ttn", "created_from"} & cancelled.keys()


async def test_one_odd_order_does_not_hold_up_the_others(rozetka: Rozetka, stub: HttpStub) -> None:
    signed_in(stub)
    stub.reply(found(rozetka_order(id=1, amount="багато"), rozetka_order(id=2)))
    page = await rozetka.orders(None, None)
    assert [order.id for order in page.rows] == ["2"]
    assert page.unreadable == {"1": "unexpected: amount"}


async def test_a_waybill_says_that_an_order_is_sent(rozetka: Rozetka, stub: HttpStub) -> None:
    signed_in(stub)
    stub.reply(found(rozetka_order(ttn=""), rozetka_order(ttn="20450000000001")))
    assert [order.is_sent for order in (await rozetka.orders(None, None)).rows] == [False, True]


async def test_payment_that_is_not_clear_stays_not_clear(rozetka: Rozetka, stub: HttpStub) -> None:
    signed_in(stub)
    odd = rozetka_order(payment_type="installments", payment_type_name="Частинами")
    stub.reply(found(odd))
    (order,) = (await rozetka.orders(None, None)).rows
    assert (order.cash_on_delivery, order.payment_text) == (None, "Частинами")


async def test_an_expired_token_is_renewed_once(rozetka: Rozetka, stub: HttpStub) -> None:
    expired = {"success": False, "errors": {"message": "incorrect_access_token", "code": 1020}}
    signed_in(stub, "old")
    stub.reply(found())
    await rozetka.orders(None, None)
    stub.reply(expired)
    signed_in(stub, "new")
    stub.reply(found())
    await rozetka.orders(None, None)
    assert stub.requests[-1].headers["authorization"] == "Bearer new"
    stub.reply(expired)
    signed_in(stub, "newer")
    stub.reply(expired)
    with pytest.raises(Unavailable, match="a new token was refused"):
        await rozetka.orders(None, None)


async def test_a_wrong_password_can_be_repaired(rozetka: Rozetka, stub: HttpStub) -> None:
    stub.reply({"success": False, "errors": {"code": 1020}})
    with pytest.raises(Unavailable, match="login or the password"):
        await rozetka.orders(None, None)


def standing(status: int, *possible: int) -> dict[str, Any]:
    steps = [{"parent_id": status, "child_id": child} for child in possible]
    return {"success": True, "content": {"id": 5, "status": status, "status_available": steps}}


async def test_an_order_moves_only_where_rozetka_lets_it(rozetka: Rozetka, stub: HttpStub) -> None:
    signed_in(stub)
    stub.reply(standing(1, 26, 18))
    stub.reply({"success": True, "content": {}})
    await rozetka.accept("5")
    assert stub.requests[-1].json == {"status": 26}
    stub.reply(standing(2, 3, 42))
    stub.reply({"success": True, "content": {}})
    await rozetka.ship("5", "20450000000001")
    assert stub.requests[-1].json == {"status": 3, "ttn": "20450000000001"}
    stub.reply(standing(2, 3, 16))
    stub.reply({"success": True, "content": {}})
    await rozetka.cancel("5", CancelReason.NO_STOCK)
    assert stub.requests[-1].json == {"status": 16}
    stub.reply(standing(3))
    await rozetka.ship("5", "20450000000001")
    assert stub.requests[-1].method == "GET", "it is there already"
    stub.reply(standing(6))
    with pytest.raises(Refused, match="order 5 cannot go from 6"):
        await rozetka.accept("5")


async def test_prices_that_rozetka_refuses(rozetka: Rozetka, stub: HttpStub) -> None:
    signed_in(stub)
    reasons = {"9002": {"reason": [{"id": 1, "value": ["Ціна зросла занадто"]}]}}
    stub.reply({"success": False, "errors": reasons})
    outcomes = await rozetka.update_listings(LISTINGS)
    assert [outcome.problem for outcome in outcomes] == [None, "Ціна зросла занадто"]
    assert stub.requests[-1].json["items"][0] == {
        "item_rz_id": 9001,
        "price": 4704.0,
        "stock_quantity": 4,
    }
    stub.reply({"success": True, "content": None})
    assert all(not outcome.problem for outcome in await rozetka.update_listings(LISTINGS))
    stub.reply({"success": False, "errors": {"code": 1005, "description": "Забагато товарів"}})
    with pytest.raises(Refused, match="1005 Забагато товарів"):
        await rozetka.update_listings(LISTINGS)


async def test_a_code_that_cannot_be_rozetkas_holds_up_nobody(
    rozetka: Rozetka, stub: HttpStub
) -> None:
    odd = Listing(id=3, external_id="TENT-2", price=Decimal(1), quantity=1)
    outcomes = await rozetka.update_listings([odd])
    assert not stub.requests
    signed_in(stub)
    stub.reply({"success": True, "content": None})
    outcomes = await rozetka.update_listings([LISTINGS[0], odd])
    assert [outcome.problem for outcome in outcomes] == [
        None,
        "Код товару на Rozetka складається лише з цифр",
    ]
    assert [item["item_rz_id"] for item in stub.requests[-1].json["items"]] == [9001]


# Prom


@pytest.fixture
def prom(client: httpx.AsyncClient, stub: HttpStub) -> Prom:
    return Prom(client, stub.url, "token", now=lambda: NOW)


def prom_order(**changes: Any) -> dict[str, Any]:
    product = {"id": 5, "external_id": "9001", "sku": "TENT-2", "name": "Намет", "quantity": 1,
               "price": "4 704,50 грн."}  # fmt: skip
    return {
        "id": 77, "client_first_name": "Іван", "client_last_name": "Мельник", "client_notes": None,
        "phone": "+380670000003", "price": "4\u00a0704,50 грн.", "products": [product],
        "delivery_option": {"id": 1, "name": "Нова Пошта"},
        "delivery_provider_data": {"provider": "nova_poshta", "recipient_warehouse_id": "lviv-5"},
        "delivery_address": "Львів, №5", "payment_option": {"id": 1, "name": "Накладений платіж"},
        "payment_data": None, "status": "pending", **changes,
    }  # fmt: skip


async def test_an_order_of_prom(prom: Prom, stub: HttpStub) -> None:
    stub.reply({"orders": [prom_order(), prom_order(id=78, status="draft")]})
    page = await prom.orders("2026-12-24T12:00:00+02:00", None)
    (order,) = page.rows
    assert (order.total, order.lines[0].price) == (Decimal("4704.50"), Decimal("4704.50"))
    assert (order.branch_ref, order.cash_on_delivery) == ("lviv-5", True)
    assert stub.requests[0].query["last_modified_from"] == ["2026-12-24T10:00:00"]
    assert page.as_of == "2026-12-24T10:25:00+00:00"


@pytest.mark.parametrize(
    ("option", "status", "cash"),
    [
        ("Оплата при отриманні", None, True),
        ("Пром-оплата", "paid", False),
        ("Пром-оплата", "unpaid", None),
        ("Оплата на рахунок", None, None),
    ],
)
async def test_who_collects_the_money(
    prom: Prom, stub: HttpStub, option: str, status: str | None, cash: bool | None
) -> None:
    payment = {"type": "evopay", "status": status} if status else None
    stub.reply({"orders": [prom_order(payment_option={"name": option}, payment_data=payment)]})
    (order,) = (await prom.orders(None, None)).rows
    assert (order.cash_on_delivery, order.payment_text) == (cash, option)


async def test_what_prom_has_sent_or_delivered(prom: Prom, stub: HttpStub) -> None:
    waybill = {"provider": "nova_poshta", "declaration_number": "20450000000001"}
    orders = [
        prom_order(),
        prom_order(id=78, status="delivered"),
        prom_order(id=79, delivery_provider_data=waybill),
    ]
    stub.reply({"orders": orders})
    assert [order.is_sent for order in (await prom.orders(None, None)).rows] == [False, True, True]


async def test_many_orders_of_prom_come_in_pages(prom: Prom, stub: HttpStub) -> None:
    stub.reply({"orders": [prom_order(id=number) for number in range(300, 200, -1)]})
    stub.reply({"orders": [prom_order(id=150, status="canceled"), prom_order(id=9, price="?")]})
    first = await prom.orders(None, None)
    second = await prom.orders(None, first.next_id)
    assert (len(first.rows), first.next_id, second.next_id) == (100, "200", None)
    assert stub.requests[1].query["last_id"] == ["200"]
    assert (second.rows[0].cancelled, second.unreadable) == (True, {"9": "a price is not a number"})


async def test_what_prom_is_told(prom: Prom, stub: HttpStub) -> None:
    for _ in range(2):
        stub.reply({"processed_ids": [77]})
    stub.reply({"status": "success"})
    await prom.accept("77")
    await prom.cancel("77", CancelReason.UNREACHABLE)
    await prom.ship("77", "20450000000001")
    assert [request.json for request in stub.requests] == [
        {"ids": [77], "status": "received"},
        {"ids": [77], "status": "canceled", "cancellation_reason": "invalid_phone_number"},
        {"order_id": 77, "declaration_id": "20450000000001", "delivery_type": "nova_poshta"},
    ]
    stub.reply({"processed_ids": [], "warning_message": "Замовлення вже скасовано"})
    with pytest.raises(Refused, match="order 77: Замовлення вже скасовано"):
        await prom.accept("77")


async def test_prices_that_prom_refuses(prom: Prom, stub: HttpStub) -> None:
    stub.reply({"processed_ids": ["9001"], "errors": {"9002": "Not found"}})
    outcomes = await prom.update_listings(LISTINGS)
    assert [outcome.problem for outcome in outcomes] == [None, "Not found"]
    assert [item["presence"] for item in stub.requests[0].json] == ["available", "not_available"]


async def test_a_key_that_prom_refuses_is_ours_to_repair(prom: Prom, stub: HttpStub) -> None:
    stub.reply({"error": "Not authenticated"}, 401)
    with pytest.raises(Unavailable, match="Prom: 401 Not authenticated"):
        await prom.accept("77")
