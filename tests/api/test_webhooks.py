"""What messengers and Odoo send, and what is not from them."""

import hashlib
import hmac
import json
import time
from typing import Any
from uuid import uuid4

import httpx
import pytest

from commerce_hub.contracts import Channel, Handler
from commerce_hub.core import signing
from tests.api.conftest import Door, serve
from tests.house import SECRETS, House

TELEGRAM = {"X-Telegram-Bot-Api-Secret-Token": SECRETS["telegram_webhook_secret"]}


def update(text: str = "Привіт", **more: Any) -> dict[str, Any]:
    message = {
        "message_id": 1, "date": int(time.time()), "chat": {"id": 42, "type": "private"},
        "from": {"id": 42, "first_name": "Олена"}, "text": text,
    }  # fmt: skip
    return {"update_id": 1001, "message": message, **more}


async def test_a_message_from_telegram_is_answered(door: Door) -> None:
    for _ in range(2):  # Telegram repeats what it is not sure about
        response = await door.http.post("/webhooks/telegram", json=update(), headers=TELEGRAM)
        assert (response.status_code, response.json()) == (200, {})
    door.house.model.says("Вітаю, Олено!")
    await door.house.work()
    assert door.house.sender.texts[1:] == ["Вітаю, Олено!"]
    assert (await door.house.chat()).customer_name == "Олена"


async def test_a_pressed_button_stops_spinning(door: Door) -> None:
    pressed = {
        "id": "777", "from": {"id": 42, "first_name": "Олена"}, "data": "start",
        "message": update()["message"],
    }  # fmt: skip
    response = await door.http.post(
        "/webhooks/telegram", json={"update_id": 5, "callback_query": pressed}, headers=TELEGRAM
    )
    assert response.json() == {"method": "answerCallbackQuery", "callback_query_id": "777"}


async def test_an_update_that_cannot_be_read_does_not_hold_back_the_next(door: Door) -> None:
    response = await door.http.post("/webhooks/telegram", json={"update_id": "x"}, headers=TELEGRAM)
    assert response.status_code == 200
    async with door.house.database.transaction() as tx:
        assert await tx.conversations.find(Channel.TELEGRAM, "42") is None


@pytest.mark.parametrize("headers", [{}, {"X-Telegram-Bot-Api-Secret-Token": "guess"}])
async def test_only_telegram_can_say_what_came_from_telegram(
    door: Door, headers: dict[str, str]
) -> None:
    response = await door.http.post("/webhooks/telegram", json=update(), headers=headers)
    assert response.status_code == 401


async def test_a_body_without_an_end_is_not_read_to_the_end(door: Door) -> None:
    response = await door.http.post(
        "/webhooks/telegram", content=b"x" * (1024 * 1024 + 1), headers=TELEGRAM
    )
    assert response.status_code == 413


# Meta


def notification(**message: Any) -> bytes:
    event = {
        "sender": {"id": "user-1"}, "recipient": {"id": "shop"},
        "timestamp": int(time.time() * 1000), "message": {"mid": "m1", "text": "Привіт", **message},
    }  # fmt: skip
    return json.dumps(
        {"object": "instagram", "entry": [{"id": "1", "messaging": [event]}]}
    ).encode()


async def post_to_meta(door: Door, body: bytes, secret: str) -> httpx.Response:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    headers = {"X-Hub-Signature-256": f"sha256={digest}"}
    return await door.http.post("/webhooks/meta", content=body, headers=headers)


async def test_a_message_from_instagram_is_stored(door: Door) -> None:
    response = await post_to_meta(door, notification(), SECRETS["meta_app_secret"])
    assert response.status_code == 200
    (first, *_) = await door.house.messages("user-1", Channel.INSTAGRAM)
    assert first.text == "Привіт"


async def test_a_person_who_answers_in_instagram_takes_over(door: Door) -> None:
    await post_to_meta(door, notification(), SECRETS["meta_app_secret"])
    echo = json.loads(notification(mid="m2", is_echo=True, text="Пише Марія"))
    event = echo["entry"][0]["messaging"][0]
    event["sender"], event["recipient"] = event["recipient"], event["sender"]
    await post_to_meta(door, json.dumps(echo).encode(), SECRETS["meta_app_secret"])
    assert (await door.house.chat("user-1", Channel.INSTAGRAM)).handler is Handler.OPERATOR


async def test_a_false_signature_of_meta(door: Door) -> None:
    assert (await post_to_meta(door, notification(), "another secret")).status_code == 401
    response = await door.http.post("/webhooks/meta", content=notification())
    assert response.status_code == 401


async def test_meta_verifies_the_address(door: Door) -> None:
    query = {"hub.mode": "subscribe", "hub.verify_token": "meta-verify", "hub.challenge": "123"}
    response = await door.http.get("/webhooks/meta", params=query)
    assert (response.status_code, response.text) == (200, "123")
    query["hub.verify_token"] = "guess"
    assert (await door.http.get("/webhooks/meta", params=query)).status_code == 403


# Odoo


async def post_to_hook(
    door: Door, event: Any, *, secret: str = SECRETS["odoo_webhook_secret"], age: int = 0
) -> httpx.Response:
    body = json.dumps(event).encode()
    signature = signing.sign(secret, body, int(time.time()) - age)
    return await door.http.post(
        "/hooks/odoo", content=body, headers={"X-Commerce-Signature": signature}
    )


async def test_a_person_takes_a_chat_over_in_odoo(door: Door) -> None:
    await door.house.customer("Привіт")
    chat = await door.house.chat()
    event = {
        "id": str(uuid4()),
        "kind": "take_over",
        "payload": {"conversation": str(chat.id), "operator": "Марія"},
    }
    assert (await post_to_hook(door, event)).json() == {"ok": True}
    assert (await door.house.chat()).handler is Handler.OPERATOR


async def test_news_that_are_not_from_odoo(door: Door) -> None:
    event = {"id": str(uuid4()), "kind": "take_over", "payload": {"conversation": str(uuid4())}}
    assert (await post_to_hook(door, event, secret="x" * 32)).status_code == 401
    assert (await post_to_hook(door, event, age=600)).status_code == 401  # recorded and replayed
    assert (await door.http.post("/hooks/odoo", json=event)).status_code == 401


async def test_odoo_hears_what_was_wrong_with_its_news(door: Door) -> None:
    unknown = {"id": str(uuid4()), "kind": "party", "payload": {}}
    response = await post_to_hook(door, unknown)
    assert (response.status_code, response.json()) == (
        422,
        {"detail": "unknown kind of event: party"},
    )
    assert (await post_to_hook(door, {"kind": "party"})).status_code == 422


async def test_a_channel_that_is_not_connected_has_no_door(house: House) -> None:
    nothing: dict[str, Any] = {
        name: None
        for name in (
            "telegram_bot_token", "meta_page_id", "meta_page_token", "meta_app_id",
            "meta_app_secret", "meta_verify_token", "onec_user", "onec_password",
        )
    }  # fmt: skip
    async with serve(house, **nothing) as door:
        for method, path in (
            ("POST", "/webhooks/telegram"),
            ("GET", "/webhooks/meta"),
            ("POST", "/webhooks/meta"),
            ("GET", "/1c/exchange?type=catalog&mode=checkauth"),
        ):
            assert (await door.http.request(method, path, headers=TELEGRAM)).status_code == 404
