"""Telegram's Bot API, the part that the hub and n8n use, and the customer on the other side."""

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from sandbox.chats import Button, Chats, HubDoor

_LONGEST_TEXT = 4096
_LONGEST_ACTION_BYTES = 64
_TAGS = frozenset({"a", "b", "blockquote", "code", "em", "i", "pre", "s", "strong", "u"})


@dataclass(slots=True)
class Telegram:
    chats: Chats
    hub: HubDoor
    token: str
    secret: str
    numbers: Iterator[int]

    # The API

    def call(self, token: str, method: str, body: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        if token != self.token:
            return _refusal(401, "Unauthorized")
        match method:
            case "getMe":
                return 200, {
                    "ok": True,
                    "result": {"id": 1, "is_bot": True, "username": "nebokrai_bot"},
                }
            case "sendMessage":
                return self._send(body)
            case "setWebhook":
                self.secret = str(body.get("secret_token", ""))
                return 200, {"ok": True, "result": True, "description": "Webhook was set"}
            case "sendChatAction" | "answerCallbackQuery":
                return 200, {"ok": True, "result": True}
        return _refusal(404, "Not Found")

    def _send(self, body: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        chat, text = str(body.get("chat_id", "")), str(body.get("text", ""))
        rows = (body.get("reply_markup") or {}).get("inline_keyboard", [])
        buttons = tuple(Button(b["text"], b["callback_data"]) for row in rows for b in row)
        if ("telegram", chat) in self.chats.blocked:
            return _refusal(403, "Forbidden: bot was blocked by the user")
        if not text.strip():
            return _refusal(400, "Bad Request: message text is empty")
        try:
            text = _as_read(text, body.get("parse_mode"))
        except ValueError as error:
            return _refusal(400, f"Bad Request: can't parse entities: {error}")
        if len(text) > _LONGEST_TEXT:
            return _refusal(400, "Bad Request: message is too long")
        if any(len(button.action.encode()) > _LONGEST_ACTION_BYTES for button in buttons):
            return _refusal(400, "Bad Request: BUTTON_DATA_INVALID")
        line = self.chats.add("telegram", chat, "shop", text, buttons)
        sent = {
            "message_id": line.id,
            "date": int(line.at.timestamp()),
            "chat": {"id": body["chat_id"], "type": "private"},
            "text": text,
        }
        return 200, {"ok": True, "result": sent}

    # The customer

    async def write(self, chat: str, name: str, text: str) -> None:
        line = self.chats.add("telegram", chat, "customer", text)
        message = {
            "message_id": line.id,
            "from": _person(chat, name),
            "chat": {**_person(chat, name), "type": "private"},
            "date": int(line.at.timestamp()),
            "text": text,
        }
        await self._deliver({"message": message})

    async def press(self, chat: str, name: str, line_id: int, action: str) -> None:
        line = self.chats.line("telegram", chat, line_id)
        keyboard = [[{"text": b.title, "callback_data": b.action}] for b in line.buttons]
        message = {
            "message_id": line.id,
            "from": {"id": 1, "is_bot": True, "first_name": "Небокрай"},
            "chat": {**_person(chat, name), "type": "private"},
            "date": int(line.at.timestamp()),
            "text": line.text,
            "reply_markup": {"inline_keyboard": keyboard},
        }
        await self._deliver(
            {
                "callback_query": {
                    "id": str(next(self.numbers)),
                    "from": _person(chat, name),
                    "message": message,
                    "chat_instance": chat,
                    "data": action,
                }
            }
        )

    async def _deliver(self, update: dict[str, Any]) -> None:
        update_id = next(self.numbers)
        body = json.dumps({"update_id": update_id, **update}, ensure_ascii=False).encode()
        await self.hub.deliver(
            "/webhooks/telegram", body, {"X-Telegram-Bot-Api-Secret-Token": self.secret}
        )


def routes(telegram: Telegram) -> APIRouter:
    router = APIRouter()

    @router.api_route("/telegram/bot{token}/{method}", methods=["GET", "POST"])
    async def call(token: str, method: str, body: dict[str, Any] | None = None) -> Response:
        status, answer = telegram.call(token, method, body or {})
        return JSONResponse(answer, status)

    return router


def _person(chat: str, name: str) -> dict[str, Any]:
    first, _, last = name.partition(" ")
    return {"id": int(chat), "is_bot": False, "first_name": first, "last_name": last}


def _as_read(text: str, mode: object) -> str:
    """Telegram refuses a whole message for one tag or underscore that has no pair."""
    if mode == "HTML":
        reader = _Html()
        reader.feed(text)
        reader.close()
        if reader.open:
            raise ValueError(f'Can\'t find end tag corresponding to start tag "{reader.open[-1]}"')
        return "".join(reader.text)
    if mode in {"Markdown", "MarkdownV2"}:
        for sign in "*_`":
            if text.count(sign) % 2:
                raise ValueError(f"Can't find end of the entity starting with {sign}")
    return text


class _Html(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in _TAGS:
            raise ValueError(f'Unsupported start tag "{tag}"')
        self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.open or self.open.pop() != tag:
            raise ValueError(f'Unexpected end tag "{tag}"')

    def handle_data(self, data: str) -> None:
        self.text.append(data)


def _refusal(code: int, description: str) -> tuple[int, dict[str, Any]]:
    return code, {"ok": False, "error_code": code, "description": description}
