"""What the page of the sandbox does: writes as a customer, buys on a marketplace, moves parcels."""

from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from sandbox.chats import Chats
from sandbox.meta import Meta
from sandbox.novaposhta import STATUSES, NovaPoshta
from sandbox.telegram import Telegram

type Channel = Literal["telegram", "instagram", "messenger"]
type Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]


class Written(BaseModel):
    name: str = "Олена Коваленко"
    text: Text


class Pressed(BaseModel):
    name: str = "Олена Коваленко"
    line: int
    action: str
    title: str = ""


class Moved(BaseModel):
    code: str


@dataclass(slots=True)
class Play:
    chats: Chats
    telegram: Telegram
    meta: Meta
    post: NovaPoshta

    def state(self) -> dict[str, Any]:
        """Everything that is not a chat."""
        return {
            "chats": [{"channel": channel, "chat": chat} for channel, chat in self.chats.all()],
            "parcels": [
                {
                    "number": parcel.number,
                    "recipient": parcel.recipient,
                    "to": f"{parcel.branch.city.name}, {parcel.branch.name}",
                    "code": parcel.code,
                    "status": STATUSES[parcel.code],
                    "cash_on_delivery": parcel.cash_on_delivery,
                }
                for parcel in reversed(self.post.parcels.values())
            ],
        }  # fmt: skip


def chat_routes(play: Play) -> APIRouter:
    """The phone of a customer."""
    router = APIRouter(prefix="/play")

    @router.get("/chats/{channel}/{chat}")
    async def look(channel: Channel, chat: str) -> dict[str, Any]:
        return {"lines": [line.shown() for line in play.chats.of(channel, chat)]}

    @router.post("/chats/{channel}/{chat}", status_code=204)
    async def write(channel: Channel, chat: str, written: Written) -> None:
        if channel == "telegram":
            await play.telegram.write(chat, written.name, written.text)
        else:
            await play.meta.write(channel, chat, written.text)

    @router.post("/chats/{channel}/{chat}/press", status_code=204)
    async def press(channel: Channel, chat: str, pressed: Pressed) -> None:
        if channel == "telegram":
            await play.telegram.press(chat, pressed.name, pressed.line, pressed.action)
        else:
            await play.meta.write(channel, chat, pressed.title, pressed.action)

    @router.post("/chats/{channel}/{chat}/elsewhere", status_code=204)
    async def answer_elsewhere(
        channel: Literal["instagram", "messenger"], chat: str, written: Written
    ) -> None:
        await play.meta.answer_elsewhere(channel, chat, written.text)

    @router.post("/chats/{channel}/{chat}/block", status_code=204)
    async def block(channel: Channel, chat: str) -> None:
        play.chats.blocked.add((channel, chat))

    return router


def other_routes(play: Play) -> APIRouter:
    """Everything that happens away from the chat."""
    router = APIRouter(prefix="/play")

    @router.get("/state")
    async def state() -> dict[str, Any]:
        return play.state()

    @router.post("/parcels/{number}", status_code=204)
    async def move(number: str, moved: Moved) -> None:
        try:
            play.post.move(number, moved.code)
        except KeyError as error:
            raise HTTPException(404, f"no parcel or status {error}") from error

    return router
