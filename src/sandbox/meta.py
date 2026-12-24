"""The Send API of Meta for Messenger and Instagram, and the customer on the other side.

It keeps the rule that hurts most in real life: a day after the customer's last message the shop's
program may not write, and a week after it nobody from the shop may.
"""

import hashlib
import hmac
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Request, Response
from fastapi.responses import JSONResponse

from sandbox.chats import Button, Chats, HubDoor, NotDeliveredError

log = logging.getLogger(__name__)
_OBJECTS = {"messenger": "page", "instagram": "instagram"}
_LONGEST_TEXT = 2000
_MOST_REPLIES, _LONGEST_TITLE = 13, 20
_WINDOW, _WINDOW_OF_A_PERSON = timedelta(days=1), timedelta(days=7)


@dataclass(slots=True)
class Meta:
    chats: Chats
    hub: HubDoor
    page_id: str
    page_token: str
    app_id: int
    app_secret: str

    # The API

    def send(self, body: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        chat = str(body.get("recipient", {}).get("id", ""))
        channel = self.channel_of(chat)
        if channel is None or (channel, chat) in self.chats.blocked:
            return _refusal(551, "This person isn't available right now.", 1545041)
        if body.get("sender_action"):
            return 200, {"recipient_id": chat}
        message = body.get("message", {})
        text, replies = str(message.get("text", "")), message.get("quick_replies", [])
        if not text or len(text) > _LONGEST_TEXT:
            return _refusal(100, "Length of param message[text] must be 1 to 2000")
        if len(replies) > _MOST_REPLIES or any(len(r["title"]) > _LONGEST_TITLE for r in replies):
            return _refusal(100, "Too many quick replies, or a title is too long")
        if problem := self._too_late(channel, chat, body):
            return problem
        buttons = tuple(Button(reply["title"], reply["payload"]) for reply in replies)
        self.chats.add(channel, chat, "shop", text, buttons)
        return 200, {"recipient_id": chat, "message_id": f"m_{uuid4().hex}"}

    def _too_late(
        self, channel: str, chat: str, body: Mapping[str, Any]
    ) -> tuple[int, dict[str, Any]] | None:
        kind, tag = body.get("messaging_type"), body.get("tag")
        if kind not in {"RESPONSE", "MESSAGE_TAG"}:
            return _refusal(100, "Param messaging_type is required")
        if kind == "MESSAGE_TAG" and tag != "HUMAN_AGENT":
            return _refusal(100, f"Param tag: {tag} is not allowed")
        last = self.chats.last_from_customer(channel, chat)
        window = _WINDOW_OF_A_PERSON if tag else _WINDOW
        if last is None or self.chats.now() - last > window:
            text = "This message is sent outside of allowed window."
            return _refusal(10, text, 2018278 if channel == "messenger" else 2534022)
        return None

    def channel_of(self, chat: str) -> str | None:
        known = (channel for channel, name in self.chats.all() if name == chat)
        return next((channel for channel in known if channel in _OBJECTS), None)

    # The customer

    async def write(self, channel: str, chat: str, text: str, payload: str = "") -> None:
        self.chats.add(channel, chat, "customer", text)
        message: dict[str, Any] = {"mid": f"m_{uuid4().hex}", "text": text}
        if payload:
            message["quick_reply"] = {"payload": payload}
        await self._deliver(channel, sender=chat, recipient=self.page_id, message=message)

    async def answer_elsewhere(self, channel: str, chat: str, text: str) -> None:
        """Somebody at the shop answers in Instagram's own app, past the hub."""
        self.chats.add(channel, chat, "shop", text)
        message = {"mid": f"m_{uuid4().hex}", "text": text, "is_echo": True}
        await self._deliver(channel, sender=self.page_id, recipient=chat, message=message)

    async def echo_ours(self, chat: str, text: str) -> None:
        """Meta tells the hub about every message of the page, those of the hub itself too. Only
        Messenger says which app has written it.
        """
        channel = self.channel_of(chat) or "messenger"
        message = {"mid": f"m_{uuid4().hex}", "text": text, "is_echo": True}
        if channel == "messenger":
            message["app_id"] = self.app_id
        try:
            await self._deliver(channel, sender=self.page_id, recipient=chat, message=message)
        except NotDeliveredError as error:
            log.warning("an echo was not delivered: %s", error)

    async def _deliver(
        self, channel: str, *, sender: str, recipient: str, message: dict[str, Any]
    ) -> None:
        moment = int(self.chats.now().timestamp() * 1000)
        event = {
            "sender": {"id": sender},
            "recipient": {"id": recipient},
            "timestamp": moment,
            "message": message,
        }
        entry = {"id": self.page_id, "time": moment, "messaging": [event]}
        body = json.dumps({"object": _OBJECTS[channel], "entry": [entry]}).encode()
        signature = hmac.new(self.app_secret.encode(), body, hashlib.sha256).hexdigest()
        await self.hub.deliver(
            "/webhooks/meta", body, {"X-Hub-Signature-256": f"sha256={signature}"}
        )


def routes(meta: Meta) -> APIRouter:
    router = APIRouter(prefix="/meta")

    def is_known(request: Request) -> bool:
        return request.headers.get("authorization") == f"Bearer {meta.page_token}"

    @router.get("/{page_id}")
    async def show_page(page_id: str, request: Request) -> Response:
        if not is_known(request) or page_id != meta.page_id:
            return _response(_refusal(190, "Invalid OAuth access token."))
        return JSONResponse({"id": page_id})

    @router.post("/{page_id}/messages")
    async def send(
        page_id: str, body: dict[str, Any], request: Request, later: BackgroundTasks
    ) -> Response:
        if not is_known(request) or page_id != meta.page_id:
            return _response(_refusal(190, "Invalid OAuth access token."))
        status, answer = meta.send(body)
        if status == 200 and "message_id" in answer:
            later.add_task(meta.echo_ours, answer["recipient_id"], body["message"]["text"])
        return _response((status, answer))

    return router


def _response(answer: tuple[int, dict[str, Any]]) -> Response:
    return JSONResponse(answer[1], answer[0])


def _refusal(code: int, message: str, subcode: int | None = None) -> tuple[int, dict[str, Any]]:
    error = {"message": message, "type": "OAuthException", "code": code}
    if subcode:
        error["error_subcode"] = subcode
    return 400, {"error": error}
