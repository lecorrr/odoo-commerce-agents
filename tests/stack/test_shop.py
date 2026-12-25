"""The whole shop at work: customers on their phones, people in Odoo, parcels, marketplaces, 1C."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import psycopg
import pytest

from tests.stack.conftest import OdooError, Stack, fill_the_shelves, until

pytestmark = pytest.mark.stack

SOLD_THERE = {"rozetka": "401200011", "prom": "K2-GRN"}


@pytest.fixture(scope="module", autouse=True)
async def nothing_is_given_up(stack: Stack) -> AsyncIterator[None]:
    before = await stack.failures()
    yield
    assert await stack.failures() == before


@pytest.fixture(scope="module", autouse=True)
async def report_of_1c(stack: Stack) -> str:
    return await fill_the_shelves()


@pytest.fixture(scope="module", autouse=True)
async def bought(stack: Stack, report_of_1c: str) -> dict[str, str]:
    """Orders on the marketplaces, placed at once: the hub asks for new ones every minute."""
    return {
        marketplace: str((await stack.play(f"/orders/{marketplace}", items=[item]))["id"])
        for marketplace, item in SOLD_THERE.items()
    }


async def order_of(stack: Stack, phone: str) -> dict[str, Any]:
    async def look() -> dict[str, Any] | None:
        rows = await stack.shopkeeper.find(
            "sale.order",
            [("partner_id.phone_sanitized", "=", phone)],
            "name", "state", "assistant_review", "assistant_conversation_id", "picking_ids",
        )  # fmt: skip
        return rows[-1] if rows else None

    return await until(look, f"an order of {phone}")


async def test_from_a_question_to_a_parcel_in_the_customers_hands(stack: Stack) -> None:
    customer, shop = stack.customer("telegram"), stack.shopkeeper
    await customer.writes("Є двомісний намет?")
    assert "4 200 грн" in await customer.hears("TENT-K2")
    await customer.writes(
        f"Беру TENT-K2-GRN. Олена Коваленко, {customer.phone}, Львів, відділення 5, "
        "оплата при отриманні"
    )
    offer = await customer.hears("Перевірте, будь ласка, замовлення")
    assert "Доставка: коштом магазину" in offer
    await customer.presses("Підтвердити")
    await customer.hears("записано")

    order = await order_of(stack, customer.phone)
    assert (order["state"], order["assistant_review"]) == ("draft", "to_review")
    with pytest.raises(OdooError):  # not past the button «Approve»
        await shop.call("sale.order", "action_confirm", [order["id"]])
    await shop.approve(order["id"])
    await customer.hears(f"{order['name']} підтверджено")

    (picking,) = (await order_of(stack, customer.phone))["picking_ids"]
    assert await shop.call("stock.picking", "button_validate", [picking]) is True
    (parcel,) = await shop.find("stock.picking", [("id", "=", picking)], "carrier_tracking_ref")
    number = parcel["carrier_tracking_ref"]
    assert number in await customer.hears("накладна Нової пошти")

    await stack.play(f"/parcels/{number}", code="7")
    await shop.call("stock.picking", "action_novaposhta_track", [picking])
    assert "Безкоштовно зберігається до" in await customer.hears("уже чекає на вас")

    await customer.writes(f"Де моє замовлення {order['name']}? {customer.phone}")
    assert number in await customer.hears(f"Замовлення {order['name']}")

    await stack.play(f"/parcels/{number}", code="9")
    await shop.call("stock.picking", "action_novaposhta_track", [picking])
    (parcel,) = await shop.find("stock.picking", [("id", "=", picking)], "novaposhta_state")
    assert parcel["novaposhta_state"] == "received"

    async def chat_beside_it() -> bool:
        return bool((await order_of(stack, customer.phone))["assistant_conversation_id"])

    await until(chat_beside_it, "the chat to stand beside the order")


@pytest.mark.parametrize("channel", ["telegram", "instagram", "messenger"])
async def test_a_person_takes_over_and_gives_back(stack: Stack, channel: str) -> None:
    customer, shop = stack.customer(channel), stack.shopkeeper
    mark = f"порваний {customer.chat}"
    await customer.writes(f"Намет прийшов {mark}!")
    await customer.hears("Передаю розмову менеджеру")

    async def waiting() -> dict[str, Any] | None:
        rows = await shop.find(
            "assistant.conversation",
            [("state", "=", "waiting"), ("channel", "=", channel)],
            "handoff_reason", "handoff_summary",
        )  # fmt: skip
        return next((row for row in rows if mark in row["handoff_summary"]), None)

    chat = await until(waiting, "the conversation in Odoo")
    assert chat["handoff_reason"] == "complaint"
    await shop.call("assistant.conversation", "write", [chat["id"]], {"draft_reply": "Це Андрій."})
    await shop.call("assistant.conversation", "action_send", [chat["id"]])
    await customer.hears("Це Андрій.")

    await customer.writes("Дякую! А спальники є?")  # the assistant keeps out of it
    await asyncio.sleep(3)
    await shop.call("assistant.conversation", "action_give_back", [chat["id"]])
    await customer.hears("Далі з вами знову помічник-програма")
    await customer.hears("BAG-")


async def test_the_chat_of_the_website(stack: Stack) -> None:
    created = await stack.hub.post("/chat/sessions")
    headers = {"Authorization": f"Bearer {created.json()['token']}"}
    message = {"id": str(uuid4()), "text": "Яка гарантія на намети?"}
    sent = await stack.hub.post("/chat/messages", json=message, headers=headers)
    assert sent.status_code == 202

    async def answer() -> str | None:
        shown = (await stack.hub.get("/chat/messages", headers=headers)).json()
        texts = [m["text"] for m in shown["messages"] if m["author"] == "assistant"]
        return next((text for text in texts if "24 місяці" in text), None)

    await until(answer, "an answer from the articles")


async def test_the_website_shows_goods_with_live_prices(stack: Stack) -> None:
    goods = (await stack.hub.get("/shop/products")).json()
    variants = {variant["sku"]: variant for product in goods for variant in product["variants"]}
    assert variants["TENT-K2-GRN"]["price"] == "4200.00"
    assert variants["TENT-S4-BLU"]["available"] == 0


async def test_1c_exchanges_with_the_shop(report_of_1c: str) -> None:
    assert "1C sent 36 products and their prices." in report_of_1c


async def test_the_hub_can_change_rows_and_not_tables(settings: dict[str, str]) -> None:
    def connect(user: str, password: str, database: str) -> psycopg.Connection[Any]:
        return psycopg.connect(
            host="127.0.0.1", port=settings["POSTGRES_PORT"], dbname=database,
            user=user, password=settings[password],
        )  # fmt: skip

    with connect("hub_app", "HUB_APP_PASSWORD", "hub") as connection:
        assert connection.execute("SELECT count(*) FROM conversations").fetchone()
        for forbidden in ("CREATE TABLE mine (id int)", "DROP TABLE messages"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                connection.execute(forbidden)
    for user, password in (("hub_app", "HUB_APP_PASSWORD"), ("n8n", "N8N_DB_PASSWORD")):
        with pytest.raises(psycopg.OperationalError, match="permission denied"):
            connect(user, password, "odoo")


@pytest.mark.parametrize("marketplace", SOLD_THERE)
async def test_a_marketplace_order_goes_all_the_way(
    stack: Stack, marketplace: str, bought: dict[str, str]
) -> None:
    ref, shop = bought[marketplace], stack.shopkeeper

    async def in_odoo() -> dict[str, Any] | None:
        rows = await shop.find(
            "sale.order", [("marketplace_order_ref", "=", ref)], "state", "picking_ids"
        )
        return rows[0] if rows else None

    async def there() -> dict[str, Any]:
        orders = (await stack.world())["orders"]
        found: dict[str, Any] = next(row for row in orders if str(row["id"]) == ref)
        return found

    async def accepted() -> bool:
        return (await there())["status"] in {2, "received"}

    async def number() -> str:
        return str((await there())["ttn"] or "")

    order = await until(in_odoo, f"order {ref} in Odoo", 90)
    assert order["state"] == "sale"
    await until(accepted, "the marketplace to hear that it was accepted")
    assert await shop.call("stock.picking", "button_validate", order["picking_ids"]) is True
    assert (await until(number, "the number of the parcel")).startswith("2045")
