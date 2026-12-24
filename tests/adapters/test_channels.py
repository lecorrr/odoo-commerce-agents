import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest

from commerce_hub.adapters.channels import meta, telegram
from commerce_hub.adapters.channels.meta import MetaSender
from commerce_hub.adapters.channels.telegram import TelegramSender
from commerce_hub.contracts import (
    AnsweredElsewhere,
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
APP = 777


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


# Instagram and Messenger


def notification(kind: str, *events: dict[str, Any]) -> bytes:
    base = {"sender": {"id": "customer"}, "recipient": {"id": "page"}, "timestamp": SENT * 1000}
    entry = {"id": "page", "time": 1, "messaging": [{**base, **event} for event in events]}
    return json.dumps({"object": kind, "entry": [entry]}).encode()


def test_messages_from_instagram_and_messenger() -> None:
    body = notification(
        "instagram",
        {"message": {"mid": "m1", "text": "Є намет?"}},
        {"message": {"mid": "m2", "attachments": [{"type": "image", "payload": {"url": "u"}}]}},
        {"message": {"mid": "m3", "text": "Так", "quick_reply": {"payload": "confirm:1"}}},
    )
    first, second, third = meta.parse(body, APP)
    assert first == Incoming(
        channel=Channel.INSTAGRAM, chat_id="customer", event_id="m1", text="Є намет?",
        sent_at=datetime.fromtimestamp(SENT, tz=UTC),
    )  # fmt: skip
    assert isinstance(second, Incoming)
    assert isinstance(third, Incoming)
    assert (second.text, second.attachment) == ("", "photo")
    assert (third.text, third.action) == ("Так", "confirm:1")
    postback = {"postback": {"mid": "m4", "title": "Почати", "payload": "start"}}
    (started,) = meta.parse(notification("page", postback), APP)
    assert isinstance(started, Incoming)
    assert (started.channel, started.action) == (Channel.MESSENGER, "start")


def test_a_person_who_answers_in_the_inbox_of_meta_is_noticed() -> None:
    ends = {"sender": {"id": "page"}, "recipient": {"id": "customer"}}
    ours = {**ends, "message": {"mid": "m1", "text": "Є", "is_echo": True, "app_id": APP}}
    theirs = {**ends, "message": {"mid": "m2", "text": "Зараз гляну", "is_echo": True}}
    (found,) = meta.parse(notification("page", ours, theirs), APP)
    assert found == AnsweredElsewhere(
        channel=Channel.MESSENGER, chat_id="customer", event_id="m2", text="Зараз гляну",
        sent_at=datetime.fromtimestamp(SENT, tz=UTC),
    )  # fmt: skip


def test_other_events_of_meta_are_left_out() -> None:
    events = (
        {"read": {"watermark": 1}},
        {"reaction": {"mid": "m1", "action": "react"}},
        {"message": {"mid": "m1", "is_deleted": True}},
        {"message": {"admin_text": "The conversation was handed over"}},
    )
    assert meta.parse(notification("page", *events), APP) == []
    assert meta.parse(notification("user", {"message": {"mid": "m1", "text": "x"}}), APP) == []
    with pytest.raises(BadExchange, match="not a notification of Meta"):
        meta.parse(b'{"object": "page"}', APP)


async def test_messages_to_meta(stub: HttpStub, client: httpx.AsyncClient) -> None:
    sender = MetaSender(client, stub.url, "page", "secret-token")
    for _ in range(2):
        stub.reply({"recipient_id": "customer", "message_id": "m9"})
    message = outgoing(Author.ASSISTANT, Button(title="Т" * 30, action="a"))
    await sender.send("customer", message, is_late=False)
    await sender.show_typing("customer")
    answer, typing = (request.json for request in stub.requests)
    assert answer["message"]["quick_replies"] == [
        {"content_type": "text", "title": "Т" * 20, "payload": "a"}
    ]
    assert typing == {"recipient": {"id": "customer"}, "sender_action": "typing_on"}
    assert all("secret-token" not in request.path for request in stub.requests)
    assert stub.requests[0].headers["authorization"] == "Bearer secret-token"


@pytest.mark.parametrize(
    ("author", "is_late", "kind", "tag"),
    [
        (Author.ASSISTANT, False, "RESPONSE", None),
        # The tag needs an approval of Meta, so it is not used while anybody may answer.
        (Author.OPERATOR, False, "RESPONSE", None),
        (Author.OPERATOR, True, "MESSAGE_TAG", "HUMAN_AGENT"),
        # Meta refuses this one, and rightly: the tag is for people only.
        (Author.ASSISTANT, True, "RESPONSE", None),
    ],
)
async def test_only_a_late_reply_of_a_person_is_marked_as_one(
    stub: HttpStub,
    client: httpx.AsyncClient,
    author: Author,
    is_late: bool,
    kind: str,
    tag: str | None,
) -> None:
    stub.reply({"recipient_id": "customer", "message_id": "m9"})
    sender = MetaSender(client, stub.url, "page", "t")
    await sender.send("customer", outgoing(author), is_late=is_late)
    sent = stub.requests[0].json
    assert (sent["messaging_type"], sent.get("tag")) == (kind, tag)


@pytest.mark.parametrize(
    ("status", "error", "expected"),
    [
        (400, {"code": 10, "error_subcode": 2534022, "message": "outside of window"}, Refused),
        (400, {"code": 551, "message": "not available"}, Refused),
        (400, {"code": 100, "message": "bad parameter"}, Refused),
        (400, {"code": 190, "message": "token expired"}, Unavailable),
        (400, {"code": 613, "message": "rate limit"}, Unavailable),
        (500, {"code": 2, "message": "retry later"}, Unavailable),
    ],
)
async def test_what_meta_says_no_to(
    stub: HttpStub,
    client: httpx.AsyncClient,
    status: int,
    error: dict[str, Any],
    expected: type[Exception],
) -> None:
    stub.reply({"error": error}, status)
    with pytest.raises(expected, match=f"Meta: {error['code']}/.* {error['message']}"):
        await MetaSender(client, stub.url, "page", "t").send("customer", outgoing(), is_late=False)


async def test_a_page_of_html_from_a_gateway_is_trouble_that_passes(
    stub: HttpStub, client: httpx.AsyncClient
) -> None:
    stub.reply(b"<html>502</html>", 502, content_type="text/html")
    with pytest.raises(Unavailable, match="502 with text/html in place of JSON"):
        await MetaSender(client, stub.url, "page", "t").send("customer", outgoing(), is_late=False)
