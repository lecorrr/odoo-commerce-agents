"""Telegram's Bot API: updates that arrive by webhook, and messages that go out."""

from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from commerce_hub.adapters.http import json_of, request
from commerce_hub.contracts import Channel, Incoming, Message
from commerce_hub.errors import BadExchange, Refused, Unavailable

ALLOWED_UPDATES = ("message", "callback_query")

_ATTACHMENTS: dict[str, Literal["photo", "voice", "video", "file", "other"]] = {
    "photo": "photo",
    "voice": "voice",
    "audio": "voice",
    "video": "video",
    "video_note": "video",
    "document": "file",
}


class _Person(BaseModel):
    first_name: str = ""
    last_name: str = ""


class _Chat(BaseModel):
    id: int
    type: str


class _Contact(BaseModel):
    phone_number: str


class _Message(BaseModel, extra="allow"):
    date: int
    chat: _Chat
    sender: _Person = Field(default_factory=_Person, alias="from")
    text: str = ""
    caption: str = ""
    contact: _Contact | None = None


class _Pressed(BaseModel):
    id: str
    sender: _Person = Field(alias="from")
    message: _Message | None = None
    data: str = ""


class _Update(BaseModel):
    update_id: int
    message: _Message | None = None
    callback_query: _Pressed | None = None


def parse(body: bytes, now: datetime) -> Incoming | None:
    """None for what is not a message of a customer: a group, a channel, a joined member."""
    try:
        update = _Update.model_validate_json(body)
    except ValidationError as error:
        raise BadExchange(f"not an update of Telegram: {error.error_count()} errors") from error
    pressed = update.callback_query
    message = pressed.message if pressed else update.message
    if message is None or message.chat.type != "private":
        return None
    sender = pressed.sender if pressed else message.sender
    text = message.text or message.caption
    if message.contact:
        text = f"Мій телефон: {message.contact.phone_number}"
    if pressed:
        text = _title_of(message, pressed.data)
    return Incoming(
        channel=Channel.TELEGRAM,
        chat_id=str(message.chat.id),
        event_id=str(update.update_id),
        text="" if text == "/start" else text,
        action=pressed.data if pressed else ("start" if text == "/start" else None),
        attachment=None if pressed else _attachment(message),
        customer_name=" ".join(filter(None, (sender.first_name, sender.last_name))) or None,
        # The time of a message with buttons is the time when we sent it, not when one was pressed.
        sent_at=now if pressed else datetime.fromtimestamp(message.date, tz=UTC),
    )


def stop_the_spinner(body: bytes) -> dict[str, str] | None:
    """A pressed button spins until it is answered. Telegram takes the answer to a webhook as a
    call of one method, which saves a request.
    """
    pressed = _Update.model_validate_json(body).callback_query
    if pressed is None:
        return None
    return {"method": "answerCallbackQuery", "callback_query_id": pressed.id}


def _attachment(
    message: _Message,
) -> Literal["photo", "voice", "video", "file", "other"] | None:
    extra = message.model_extra or {}
    for name, kind in _ATTACHMENTS.items():
        if name in extra:
            return kind
    has_words = message.text or message.caption or message.contact
    return None if has_words else "other"


def _title_of(message: _Message, action: str) -> str:
    keyboard = (message.model_extra or {}).get("reply_markup", {}).get("inline_keyboard", [])
    titles = [
        str(button.get("text", ""))
        for row in keyboard
        for button in row
        if button.get("callback_data") == action
    ]
    return titles[0] if titles else ""


class TelegramSender:
    def __init__(self, client: httpx.AsyncClient, url: str, token: str) -> None:
        self._client = client
        self._base = f"{url}/bot{token}"

    async def send(self, chat_id: str, message: Message, *, is_late: bool) -> None:
        body: dict[str, Any] = {"chat_id": int(chat_id), "text": message.text}
        if message.buttons:
            body["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": button.title, "callback_data": button.action}]
                    for button in message.buttons
                ]
            }
        await self.call("sendMessage", body)

    async def show_typing(self, chat_id: str) -> None:
        await self.call("sendChatAction", {"chat_id": int(chat_id), "action": "typing"})

    async def check(self) -> None:
        """Raise unless Telegram knows our bot."""
        await self.call("getMe", {})

    async def call(self, method: str, body: dict[str, Any]) -> Any:
        response = await request(
            self._client, "Telegram", "POST", f"{self._base}/{method}", json=body
        )
        answer = json_of("Telegram", response)
        if answer.get("ok") is True:
            return answer.get("result")
        text = f"Telegram: {response.status_code} {answer.get('description', '')}"
        # 400 and 403 are about this customer: a deleted chat, a blocked bot. Everything else, a
        # wrong token too, is trouble on our side, and the message can go out once it is over.
        if response.status_code in {400, 403}:
            raise Refused(text)
        wait = answer.get("parameters", {}).get("retry_after")
        raise Unavailable(text, float(wait) if wait else None)
