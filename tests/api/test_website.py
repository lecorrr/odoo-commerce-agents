"""The shop's website: goods, articles and the chat of a visitor."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx

from commerce_hub.contracts import Author, Channel
from commerce_hub.errors import Unavailable
from tests.api.conftest import Door, serve
from tests.house import House


async def visitor(door: Door) -> dict[str, str]:
    response = await door.http.post("/chat/sessions")
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['token']}"}


async def write(door: Door, who: dict[str, str], text: str = "Привіт", **more: Any) -> int:
    body = {"id": str(uuid4()), "text": text, **more}
    return (await door.http.post("/chat/messages", json=body, headers=who)).status_code


async def events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    event: dict[str, Any] = {}
    async for line in response.aiter_lines():
        name, _, value = line.partition(": ")
        if name in {"id", "data"}:
            event[name] = json.loads(value)
        elif not line and event:
            yield event
            event = {}


async def test_a_visitor_writes_and_reads_the_answer(door: Door) -> None:
    who = await visitor(door)
    assert (await door.http.get("/chat/messages", headers=who)).json() == {
        "messages": [],
        "answering": False,
        "with_person": False,
    }
    assert await write(door, who) == 202
    assert (await door.http.get("/chat/messages", headers=who)).json()["answering"] is True
    door.house.model.says("Вітаю! Що шукаєте?")
    await door.house.work()
    chat = (await door.http.get("/chat/messages", headers=who)).json()
    assert [message["author"] for message in chat["messages"]] == [
        "customer",
        "assistant",
        "assistant",
    ]
    assert chat["answering"] is False
    newest = chat["messages"][-1]
    assert newest["text"] == "Вітаю! Що шукаєте?"
    later = await door.http.get(f"/chat/messages?after={newest['seq']}", headers=who)
    assert later.json()["messages"] == []


async def test_new_messages_come_by_themselves(door: Door) -> None:
    who = await visitor(door)
    async with asyncio.timeout(10), door.http.stream("GET", "/chat/stream", headers=who) as open_:
        assert open_.headers["content-type"].startswith("text/event-stream")
        news = events(open_)
        await write(door, who)
        first = await anext(news)
        assert first["data"]["messages"][0]["text"] == "Привіт"
        assert first["data"]["answering"] is True
        door.house.model.says("Вітаю!")
        await door.house.work()
        seen: list[str] = []
        while "Вітаю!" not in seen:
            event = await anext(news)
            seen += [message["text"] for message in event["data"]["messages"]]
    # After a break the browser names the last event, and what came before it is not repeated.
    again = {**who, "Last-Event-ID": str(first["id"])}
    async with asyncio.timeout(10), door.http.stream("GET", "/chat/stream", headers=again) as open_:
        event = await anext(events(open_))
        texts = [message["text"] for message in event["data"]["messages"]]
    assert "Привіт" not in texts
    assert "Вітаю!" in texts


async def test_the_window_says_that_a_person_answers_now(door: Door) -> None:
    who = await visitor(door)
    await write(door, who)
    async with asyncio.timeout(10), door.http.stream("GET", "/chat/stream", headers=who) as open_:
        news = events(open_)
        assert (await anext(news))["data"]["with_person"] is False
        async with door.house.database.transaction() as tx:
            cursor = await tx.connection.execute("SELECT id FROM conversations")
            (row,) = await cursor.fetchall()
        await door.house.odoo("take_over", conversation=row["id"])
        assert (await anext(news))["data"]["with_person"] is True


async def test_visitors_do_not_see_each_other(door: Door) -> None:
    one, other = await visitor(door), await visitor(door)
    same_id = str(uuid4())
    for who, text in ((one, "Це я"), (other, "А це я")):
        body = {"id": same_id, "text": text}
        assert (await door.http.post("/chat/messages", json=body, headers=who)).status_code == 202
    seen = (await door.http.get("/chat/messages", headers=other)).json()["messages"]
    assert [m["text"] for m in seen if m["author"] == "customer"] == ["А це я"]


async def test_a_token_that_we_did_not_make_opens_nothing(door: Door) -> None:
    good = (await visitor(door))["Authorization"]
    for token in ("", "Bearer", "Bearer x", good[:-1], f"Bearer other.{good.split('.')[1]}"):
        headers = {"Authorization": token}
        assert (await door.http.get("/chat/messages", headers=headers)).status_code == 401
        assert (await door.http.get("/chat/stream", headers=headers)).status_code == 401
        assert await write(door, headers) == 401


async def test_what_is_not_a_message_is_refused(door: Door) -> None:
    who = await visitor(door)
    assert await write(door, who, "") == 422
    assert await write(door, who, "x" * 2001) == 422
    assert await write(door, who, chat_id="somebody else") == 422


async def test_one_address_cannot_open_chats_without_end(door: Door) -> None:
    statuses = [(await door.http.post("/chat/sessions")).status_code for _ in range(21)]
    assert statuses == [201] * 20 + [429]


async def test_visitors_behind_our_proxy_are_told_apart(house: House) -> None:
    async def statuses(door: Door) -> set[int]:
        visitors = [{"X-Forwarded-For": f"203.0.113.{n}"} for n in range(21)]
        return {
            (await door.http.post("/chat/sessions", headers=who)).status_code for who in visitors
        }

    async with serve(house) as door:
        assert await statuses(door) == {201}
    # The same header from anybody else is a claim, and it changes nothing.
    async with serve(house, trusted_proxies="10.0.0.1") as door:
        assert await statuses(door) == {201, 429}


async def test_one_address_cannot_write_without_end(door: Door) -> None:
    who = await visitor(door)
    statuses = [await write(door, who) for _ in range(61)]
    assert statuses == [202] * 60 + [429]


async def test_one_visitor_cannot_hold_every_connection(door: Door) -> None:
    who = await visitor(door)
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        opened = asyncio.Semaphore(0)
        close = asyncio.Event()

        async def hold() -> None:
            async with door.http.stream("GET", "/chat/stream", headers=who) as response:
                assert response.status_code == 200
                opened.release()
                await close.wait()

        for _ in range(5):
            group.create_task(hold())
        for _ in range(5):
            await opened.acquire()
        assert (await door.http.get("/chat/stream", headers=who)).status_code == 429
        close.set()


async def test_the_catalogue_has_live_prices(door: Door) -> None:
    products = (await door.http.get("/shop/products")).json()
    names = [product["name"] for product in products]
    assert names == ["Намет «Край 2»", "Намет «Край 4»", "Газовий балон 230 г"]
    tent = products[0]
    assert [(v["sku"], v["price"], v["available"]) for v in tent["variants"]] == [
        ("TENT-2-GR", "4200.00", 5),
        ("TENT-2-OR", "4200.00", 1),
    ]
    assert (await door.http.get(f"/shop/products/{tent['id']}")).json() == tent
    assert (await door.http.get("/shop/products/999")).status_code == 404


async def test_a_product_that_is_not_sold_is_not_shown(door: Door) -> None:
    del door.house.office.offered["GAS-230"]
    names = [product["name"] for product in (await door.http.get("/shop/products")).json()]
    assert "Газовий балон 230 г" not in names


async def test_without_odoo_there_are_no_prices_to_show(door: Door) -> None:
    door.house.office.trouble.append(Unavailable("Odoo: 502 http://odoo:8069", retry_after=7))
    response = await door.http.get("/shop/products")
    assert (response.status_code, response.json()) == (503, {"detail": "try again later"})
    assert response.headers["retry-after"] == "7"
    assert (await door.http.get("/shop/products")).status_code == 200


async def test_articles(door: Door) -> None:
    articles = (await door.http.get("/shop/articles")).json()
    assert [article["title"] for article in articles] == ["Оплата", "Повернення"]


async def test_the_buttons_of_an_offer_work_on_the_website(door: Door) -> None:
    who = await visitor(door)
    door.house.model.calls("find_branch", city="Львів", branch="5")
    door.house.model.calls(
        "propose_order", items=[{"sku": "TENT-2-GR", "quantity": 1}], first_name="Олена",
        last_name="Коваль", phone="0671112233", branch_ref="branch-5", payment="prepaid",
    )  # fmt: skip
    await write(door, who, "Беру TENT-2-GR, Олена Коваль, 0671112233, Львів, 5, наперед")
    await door.house.work()
    chat = (await door.http.get("/chat/messages", headers=who)).json()
    confirm = chat["messages"][-1]["buttons"][0]
    assert await write(door, who, confirm["title"], action=confirm["action"]) == 202
    await door.house.work()
    assert len(door.house.office.proposals) == 1
    async with door.house.database.transaction() as tx:
        cursor = await tx.connection.execute("SELECT author, text FROM messages ORDER BY seq")
        rows = await cursor.fetchall()
    assert rows[-1]["author"] == Author.ASSISTANT
    assert "S00001" in rows[-1]["text"]
    assert Channel.WEB in door.house.outside["senders"]  # type: ignore[operator]
