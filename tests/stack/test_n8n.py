"""n8n at work: what the team reads in its chat, and what customers are reminded of."""

import asyncio
import subprocess
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from tests.stack.conftest import ROOT, Customer, Stack, fill_the_shelves, until

pytestmark = pytest.mark.stack

FORM = {"name": "Іван <b>_Петрук_", "message": "Чи є намети оптом?", "page": "/products/1"}


async def run(workflow: str) -> None:
    """What the button «Run by hand» does, in a container of its own."""
    command = [
        "docker", "compose", "--progress=quiet", "run", "--rm", "--no-deps", "-T",
        "--entrypoint", "n8n", "n8n-setup", "execute", f"--id={workflow}",
    ]  # fmt: skip

    def execute() -> None:
        done = subprocess.run(  # noqa: S603  # our own words
            command, check=False, cwd=ROOT, capture_output=True, text=True, timeout=120
        )
        assert done.returncode == 0, done.stdout + done.stderr

    await asyncio.to_thread(execute)


@pytest.fixture
async def team(stack: Stack) -> Customer:
    """The chat of the team, from now on."""
    chat = stack.customer(chat=stack.settings["TEAM_CHAT_ID"])
    await chat.catch_up()
    return chat


@pytest.fixture(scope="module")
async def n8n(stack: Stack) -> AsyncIterator[httpx.AsyncClient]:
    url = f"http://127.0.0.1:{stack.settings['N8N_PORT']}/webhook"
    async with httpx.AsyncClient(base_url=url, timeout=60) as client:
        yield client


def with_token(stack: Stack, name: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {stack.settings[name]}"}


@dataclass
class Parcel:
    order: str
    order_id: int
    picking: int
    number: str


async def parcel_for(stack: Stack, customer: Customer, sku: str = "TENT-K2-GRN") -> Parcel:
    shop = stack.shopkeeper
    await customer.writes(
        f"Беру {sku}. Олена Коваленко, {customer.phone}, Львів, відділення 5, при отриманні"
    )
    await customer.hears("Перевірте, будь ласка, замовлення")
    await customer.presses("Підтвердити")
    await customer.hears("записано")

    async def placed() -> int | None:
        rows = await shop.find("sale.order", [("partner_id.phone_sanitized", "=", customer.phone)])
        return rows[-1]["id"] if rows else None

    order_id = await until(placed, "the order in Odoo")
    await shop.approve(order_id)
    (order,) = await shop.find("sale.order", [("id", "=", order_id)], "name", "picking_ids")
    (picking,) = order["picking_ids"]
    await shop.call("stock.picking", "button_validate", [picking])
    (row,) = await shop.find("stock.picking", [("id", "=", picking)], "carrier_tracking_ref")
    return Parcel(order["name"], order_id, picking, row["carrier_tracking_ref"])


async def make_it(stack: Stack, parcel: Parcel, code: str, days_ago: int, since: str) -> None:
    """Nova Poshta says so now, and in Odoo it is so for some days already."""
    await stack.play(f"/parcels/{parcel.number}", code=code)
    await stack.shopkeeper.call("stock.picking", "action_novaposhta_track", [parcel.picking])
    then = f"{datetime.now(tz=UTC) - timedelta(days=days_ago):%Y-%m-%d %H:%M:%S}"
    await stack.shopkeeper.call("stock.picking", "write", [parcel.picking], {since: then})


@pytest.mark.parametrize("path", ["team-notice", "lead"])
async def test_nobody_gets_in_without_the_token(n8n: httpx.AsyncClient, path: str) -> None:
    for headers in ({}, {"Authorization": "Bearer guess"}):
        assert (await n8n.post(f"/{path}", json={}, headers=headers)).status_code == 403


async def test_the_team_hears_that_a_customer_waits_too_long(stack: Stack, team: Customer) -> None:
    customer, shop = stack.customer("instagram"), stack.shopkeeper
    asked = f"Покличте менеджера, будь ласка ({customer.phone})"
    await customer.writes(asked)
    await customer.hears("Передаю розмову")

    async def waiting() -> int | None:
        mine = [("state", "=", "waiting"), ("line_ids.text", "=", asked)]
        rows = await shop.find("assistant.conversation", mine)
        return rows[0]["id"] if rows else None

    chat = await until(waiting, "the conversation in Odoo")
    hour_ago = f"{datetime.now(tz=UTC) - timedelta(hours=1):%Y-%m-%d %H:%M:%S}"
    await shop.call("assistant.conversation", "write", [chat], {"answer_before": hour_ago})
    notice = await team.hears("Клієнт чекає", seconds=90)  # Odoo looks every minute
    assert "Канал: Instagram" in notice
    assert "Причина: просить людину" in notice
    assert "Відповісти в Odoo" in notice


@pytest.mark.parametrize(
    ("kind", "details", "expected"),
    [
        ("order_failed", {"channel": "telegram", "goods": "Намет × 1", "error": "Odoo: 422 <a_b>"},
         ["Канал: Telegram", "Товари: Намет × 1", "Помилка: Odoo: 422 <a_b>", "чати в Odoo"]),
        ("news_not_delivered", {"channel": "instagram", "text": "Замовлення S7 підтверджено"},
         ["Текст: Замовлення S7 підтверджено", "зателефонуйте"]),
        ("order_to_check", {"marketplace": "prom", "id": "77", "order": "S00042"},
         ["Маркетплейс: Prom", "Номер замовлення там: 77", "S00042", "Перевірити в Odoo"]),
        ("cancelled_too_late", {"marketplace": "rozetka", "id": "8", "order": "S00043"},
         ["Rozetka", "S00043", "Поверніть посилку"]),
        ("routine_failed:orders_prom", {"error": "Prom: ConnectTimeout"}, ["make status"]),
        ("job_failed:marketplace_action",
         {"marketplace": "rozetka", "id": "77", "action": "ship", "job": 12, "attempts": 40},
         ["Rozetka", "77", "передати номер накладної", "docker compose exec api hub retry 12"]),
        ("onec_problems", {"problems": ["T-1: ціна <0>"]}, ["• T-1: ціна <0>"]),
        ("something_new", {"what": "x_y", "nothing": None}, ["what: x_y"]),
    ],
)  # fmt: skip
async def test_a_notice_says_what_happened_and_what_to_do(
    stack: Stack, n8n: httpx.AsyncClient, team: Customer, kind: str, details: dict[str, object],
    expected: list[str],
) -> None:  # fmt: skip
    title = f"Перевірка {team.phone}: {kind}"
    answer = await n8n.post(
        "/team-notice", json={"kind": kind, "title": title, "details": details},
        headers=with_token(stack, "TEAM_WEBHOOK_TOKEN"),
    )  # fmt: skip
    assert answer.status_code == 200
    notice = await team.hears(title)
    assert [words for words in expected if words not in notice] == []
    assert "null" not in notice


async def test_a_form_of_the_website_becomes_a_lead(
    stack: Stack, n8n: httpx.AsyncClient, team: Customer
) -> None:
    phone = stack.customer().phone
    for created, news in ((True, "Нова заявка з сайту"), (False, "Клієнт пише з сайту ще раз")):
        answer = await n8n.post(
            "/lead", json={**FORM, "phone": phone}, headers=with_token(stack, "LEAD_FORM_TOKEN")
        )
        assert (answer.status_code, answer.json()) == (201, {"created": created})
        assert f"Іван <b>_Петрук_, {phone}" in await team.hears(news)
    leads = await stack.shopkeeper.find("crm.lead", [("phone", "=", phone)], "contact_name")
    assert [lead["contact_name"] for lead in leads] == ["Іван <b>_Петрук_"]


async def test_a_visitor_can_correct_a_wrong_phone(stack: Stack, n8n: httpx.AsyncClient) -> None:
    answer = await n8n.post(
        "/lead", json={**FORM, "phone": "123"}, headers=with_token(stack, "LEAD_FORM_TOKEN")
    )
    assert answer.status_code == 422
    assert answer.json() == {"error": "123 не схоже на номер телефону."}


async def test_the_team_hears_that_an_automation_broke(
    stack: Stack, n8n: httpx.AsyncClient, team: Customer
) -> None:
    answer = await n8n.post(
        "/team-notice", json={"title": "?"}, headers=with_token(stack, "TEAM_WEBHOOK_TOKEN")
    )
    assert answer.status_code == 500
    assert "Крок: Write the message" in await team.hears("Автоматизація зламалася")


async def test_a_parcel_that_is_not_collected_is_reminded_of_once(stack: Stack) -> None:
    customer = stack.customer("telegram")
    parcel = await parcel_for(stack, customer)
    await make_it(stack, parcel, "7", 4, "novaposhta_arrived_at")
    await customer.hears("уже чекає на вас")
    await run("UncollectedParc1")
    assert parcel.number in await customer.hears("досі чекає")
    await run("UncollectedParc1")
    await customer.hears_nothing()


async def test_a_customer_without_a_chat_is_called_by_a_person(stack: Stack) -> None:
    shop = stack.shopkeeper
    parcel = await parcel_for(stack, stack.customer("telegram"))
    no_chat = {"assistant_conversation_ref": False}
    await shop.call("sale.order", "write", [parcel.order_id], no_chat)
    await make_it(stack, parcel, "7", 4, "novaposhta_arrived_at")
    for _ in range(2):
        await run("UncollectedParc1")
    about = [("res_model", "=", "stock.picking"), ("res_id", "=", parcel.picking)]
    assert len(await shop.find("mail.activity", about)) == 1


async def test_a_customer_is_asked_for_a_review_a_week_later(stack: Stack) -> None:
    customer = stack.customer("telegram")
    parcel = await parcel_for(stack, customer)
    await make_it(stack, parcel, "9", 8, "novaposhta_checked_at")
    await run("ReviewRequest001")
    await customer.hears("відгук")
    (order,) = await stack.shopkeeper.find(
        "sale.order", [("id", "=", parcel.order_id)], "assistant_review_asked_at"
    )
    assert order["assistant_review_asked_at"]


async def test_the_team_reads_about_yesterday(team: Customer) -> None:
    await run("MorningDigest001")
    digest = await team.hears("Учора, ")
    assert "Замовлень: " in digest
    assert "Помічник коштував $" in digest


def let_the_keys_age(days: int) -> None:
    """Odoo gives nobody a way to change the last day of a key."""
    change = (
        "UPDATE res_users_apikeys"
        " SET expiration_date = expiration_date - make_interval(days => :'days'::int)"
    )
    command = [
        "docker", "compose", "exec", "-T", "postgres",
        "psql", "--username", "postgres", "--set", f"days={days}", "odoo",
    ]  # fmt: skip
    subprocess.run(  # noqa: S603  # our own words
        command, input=change, check=True, cwd=ROOT, capture_output=True, text=True, timeout=60
    )


async def test_the_team_reads_that_a_key_is_about_to_end(stack: Stack, team: Customer) -> None:
    keys = await stack.shopkeeper.find("res.users.apikeys", [], "expiration_date")
    first = min(datetime.fromisoformat(key["expiration_date"]) for key in keys)
    age = (first.replace(tzinfo=UTC) - datetime.now(UTC)).days - 5
    let_the_keys_age(age)
    try:
        await run("MorningDigest001")
        assert "днів лишилося: 5. На сервері: make keys" in await team.hears("Учора, ")
    finally:
        let_the_keys_age(-age)


async def test_the_team_reads_what_runs_out(stack: Stack, team: Customer) -> None:
    await fill_the_shelves()
    await parcel_for(stack, stack.customer("telegram"), "HAMMOCK-NET 4 шт")
    await run("LowStock00000001")
    assert "Гамак" in await team.hears("Час замовляти в постачальника")
