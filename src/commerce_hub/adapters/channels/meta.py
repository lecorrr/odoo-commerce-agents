"""Instagram and Messenger. Both go through a Facebook Page and the Send API of Meta."""

from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from commerce_hub.adapters.http import json_of, request, retry_after
from commerce_hub.contracts import AnsweredElsewhere, Author, Channel, Incoming, Message
from commerce_hub.errors import BadExchange, Refused, Unavailable

_CHANNELS = {"page": Channel.MESSENGER, "instagram": Channel.INSTAGRAM}
type _Kind = Literal["photo", "voice", "video", "file", "other"]
_ATTACHMENTS: dict[str, _Kind] = {
    "image": "photo",
    "audio": "voice",
    "video": "video",
    "file": "file",
}
# https://developers.facebook.com/docs/messenger-platform/error-codes
_CUSTOMER_CODES = frozenset({551, 1545041})
_CUSTOMER_SUBCODES = frozenset({2534022, 2018278, 2018065, 2018108, 2018001, 1545041})
_BAD_REQUEST = 100
_LONGEST_TITLE = 20


class _Id(BaseModel):
    id: str


class _QuickReply(BaseModel):
    payload: str = ""


class _Attachment(BaseModel):
    type: str = ""


class _Message(BaseModel):
    mid: str = ""
    text: str = ""
    quick_reply: _QuickReply | None = None
    attachments: list[_Attachment] = Field(default_factory=list)
    is_echo: bool = False
    is_deleted: bool = False
    app_id: int | None = None


class _Postback(BaseModel):
    mid: str = ""
    title: str = ""
    payload: str = ""


class _Event(BaseModel):
    sender: _Id
    recipient: _Id
    timestamp: int
    message: _Message | None = None
    postback: _Postback | None = None


class _Entry(BaseModel):
    # Another list, "standby", holds what other apps are answering now. It is not for us.
    messaging: list[_Event] = Field(default_factory=list)


class _Notification(BaseModel):
    object: str
    entry: list[_Entry]


def parse(body: bytes, app_id: int) -> list[Incoming | AnsweredElsewhere]:
    """One notification can carry several events. Those that are not messages are left out."""
    try:
        notification = _Notification.model_validate_json(body)
    except ValidationError as error:
        raise BadExchange(f"not a notification of Meta: {error.error_count()} errors") from error
    channel = _CHANNELS.get(notification.object)
    if channel is None:
        return []
    events = (event for entry in notification.entry for event in entry.messaging)
    return [found for event in events if (found := _read(channel, event, app_id))]


def _read(channel: Channel, event: _Event, app_id: int) -> Incoming | AnsweredElsewhere | None:
    sent_at = datetime.fromtimestamp(event.timestamp / 1000, tz=UTC)
    if event.postback and event.postback.mid:
        return Incoming(
            channel=channel,
            chat_id=event.sender.id,
            event_id=event.postback.mid,
            text=event.postback.title,
            action=event.postback.payload or None,
            sent_at=sent_at,
        )
    message = event.message
    if message is None or not message.mid or message.is_deleted:
        return None
    if message.is_echo:
        if message.app_id == app_id:
            return None  # our own message comes back
        return AnsweredElsewhere(
            channel=channel,
            chat_id=event.recipient.id,
            event_id=message.mid,
            text=message.text or "[вкладення]",
            sent_at=sent_at,
        )
    kinds: list[_Kind] = [_ATTACHMENTS.get(item.type, "other") for item in message.attachments]
    return Incoming(
        channel=channel,
        chat_id=event.sender.id,
        event_id=message.mid,
        text=message.text,
        action=message.quick_reply.payload or None if message.quick_reply else None,
        attachment=kinds[0] if kinds else (None if message.text else "other"),
        sent_at=sent_at,
    )


class MetaSender:
    def __init__(self, client: httpx.AsyncClient, url: str, page_id: str, token: str) -> None:
        self._client = client
        self._page = f"{url}/{page_id}"
        # In a header and not in the address, which ends up in logs.
        self._headers = {"Authorization": f"Bearer {token}"}

    async def send(self, chat_id: str, message: Message, *, is_late: bool) -> None:
        content: dict[str, Any] = {"text": message.text}
        if message.buttons:
            content["quick_replies"] = [
                {
                    "content_type": "text",
                    "title": button.title[:_LONGEST_TITLE],
                    "payload": button.action,
                }
                for button in message.buttons
            ]
        body: dict[str, Any] = {"recipient": {"id": chat_id}, "message": content}
        if is_late and message.author is Author.OPERATOR:
            # A person may answer for a week. Meta gives this tag to apps that it has reviewed, so
            # it is not used on the first day, when everybody may answer.
            body |= {"messaging_type": "MESSAGE_TAG", "tag": "HUMAN_AGENT"}
        else:
            body["messaging_type"] = "RESPONSE"
        await self._post(body)

    async def show_typing(self, chat_id: str) -> None:
        await self._post({"recipient": {"id": chat_id}, "sender_action": "typing_on"})

    async def check(self) -> None:
        """Raise unless the token opens our page."""
        await self._ask("GET", self._page, params={"fields": "id"})

    async def _post(self, body: dict[str, Any]) -> None:
        await self._ask("POST", f"{self._page}/messages", json=body)

    async def _ask(self, method: str, url: str, **options: Any) -> None:
        response = await request(
            self._client, "Meta", method, url, headers=self._headers, **options
        )
        if response.is_success:
            return
        error = json_of("Meta", response).get("error", {})
        code, subcode = error.get("code"), error.get("error_subcode")
        text = f"Meta: {code}/{subcode or '-'} {error.get('message', '')}"
        about_the_customer = code in _CUSTOMER_CODES or subcode in _CUSTOMER_SUBCODES
        if about_the_customer or code == _BAD_REQUEST:
            raise Refused(text)
        # Limits, trouble at Meta, an expired token: the message can go out later.
        raise Unavailable(text, retry_after(response.headers))
