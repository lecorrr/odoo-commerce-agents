import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest

from commerce_hub.adapters.channels import telegram
from commerce_hub.adapters.channels.telegram import TelegramSender
from commerce_hub.contracts import (
    Author,
    Button,
    Channel,
    Delivery,
    Incoming,
    Message,
)
from commerce_hub.errors import BadExchange, Refused, Unavailable
from tests.http_stub import HttpStub

NOW = datetime(2026, 12, 24, 10, tzinfo=UTC)
SENT = 1_798_100_000


def outgoing(author: Author = Author.ASSISTANT, *buttons: Button) -> Message:
    return Message(
        id=uuid4(), seq=1, conversation_id=uuid4(), author=author, text="Є намет",
        buttons=buttons, delivery=Delivery.QUEUED, created_at=NOW,
    )  # fmt: skip


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=5) as connection:
        yield connection


# Telegram


def update(**message: Any) -> bytes:
    body = {
        "update_id": 1001,
        "message": {
            "message_id": 5, "date": SENT, "chat": {"id": 42, "type": "private"},
            "from": {"id": 42, "is_bot": False, "first_name": "Олена", "last_name": "К"},
            **message,
        },
    }  # fmt: skip
    return json.dumps(body).encode()


def test_a_message_from_telegram() -> None:
    assert telegram.parse(update(text="Є намет?"), NOW) == Incoming(
        channel=Channel.TELEGRAM, chat_id="42", event_id="1001", text="Є намет?",
        customer_name="Олена К", sent_at=datetime.fromtimestamp(SENT, tz=UTC),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("message", "text", "action", "attachment"),
    [
        ({"text": "/start"}, "", "start", None),
        ({"photo": [{"file_id": "1"}], "caption": "Такий є?"}, "Такий є?", None, "photo"),
        ({"voice": {"file_id": "1"}}, "", None, "voice"),
        ({"sticker": {"file_id": "1"}}, "", None, "other"),
        ({"contact": {"phone_number": "+380671234567", "first_name": "О"}},
         "Мій телефон: +380671234567", None, None),
    ],
)  # fmt: skip
def test_what_is_not_plain_text(
    message: dict[str, Any], text: str, action: str | None, attachment: str | None
) -> None:
    found = telegram.parse(update(**message), NOW)
    assert found is not None
    assert (found.text, found.action, found.attachment) == (text, action, attachment)


def pressed(data: str) -> bytes:
    keyboard = [[{"text": "Підтвердити", "callback_data": "confirm:1"}]]
    message = json.loads(update(text="Усе правильно?"))["message"]
    message["reply_markup"] = {"inline_keyboard": keyboard}
    query = {"id": "cb7", "from": {"id": 42, "first_name": "Олена"}, "message": message,
             "chat_instance": "1", "data": data}  # fmt: skip
    return json.dumps({"update_id": 1002, "callback_query": query}).encode()


def test_a_pressed_button_has_the_words_that_were_on_it() -> None:
    found = telegram.parse(pressed("confirm:1"), NOW)
    assert found is not None
    assert (found.text, found.action, found.sent_at) == ("Підтвердити", "confirm:1", NOW)
    assert telegram.stop_the_spinner(pressed("confirm:1")) == {
        "method": "answerCallbackQuery",
        "callback_query_id": "cb7",
    }
    assert telegram.stop_the_spinner(update(text="Є намет?")) is None


def test_groups_are_left_alone_and_nonsense_is_refused() -> None:
    assert telegram.parse(update(text="Привіт", chat={"id": -1, "type": "group"}), NOW) is None
    assert telegram.parse(b'{"update_id": 1, "poll": {}}', NOW) is None
    with pytest.raises(BadExchange, match="not an update of Telegram"):
        telegram.parse(b"[]", NOW)


async def test_sending_through_telegram(stub: HttpStub, client: httpx.AsyncClient) -> None:
    sender = TelegramSender(client, stub.url, "123:abc")
    stub.reply({"ok": True, "result": {"message_id": 6}})
    stub.reply({"ok": True, "result": True})
    await sender.send(
        "42", outgoing(Author.ASSISTANT, Button(title="Так", action="confirm:1")), is_late=False
    )
    await sender.show_typing("42")
    assert [request.path for request in stub.requests] == [
        "/bot123:abc/sendMessage",
        "/bot123:abc/sendChatAction",
    ]
    assert stub.requests[0].json == {
        "chat_id": 42,
        "text": "Є намет",
        "reply_markup": {"inline_keyboard": [[{"text": "Так", "callback_data": "confirm:1"}]]},
    }


@pytest.mark.parametrize(
    ("status", "expected", "wait"),
    [(403, Refused, None), (400, Refused, None), (429, Unavailable, 5.0), (401, Unavailable, None)],
)
async def test_what_telegram_says_no_to(
    stub: HttpStub,
    client: httpx.AsyncClient,
    status: int,
    expected: type[Exception],
    wait: float | None,
) -> None:
    answer: dict[str, Any] = {"ok": False, "error_code": status, "description": "why"}
    if wait:
        answer["parameters"] = {"retry_after": 5}
    stub.reply(answer, status)
    with pytest.raises(expected, match=f"Telegram: {status} why") as caught:
        await TelegramSender(client, stub.url, "123:abc").send("42", outgoing(), is_late=False)
    assert getattr(caught.value, "retry_after", None) == wait


async def test_the_token_is_not_in_the_error(client: httpx.AsyncClient) -> None:
    sender = TelegramSender(client, "http://127.0.0.1:9", "123:abc")
    with pytest.raises(Unavailable) as caught:
        await sender.send("42", outgoing(), is_late=False)
    assert "123:abc" not in str(caught.value)
    assert caught.value.__cause__ is None
