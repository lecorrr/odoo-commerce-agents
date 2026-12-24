"""What the page of the sandbox does: writes as a customer, buys on a marketplace, moves parcels."""

from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from sandbox.chats import Chats
from sandbox.keycrm import KeyCrm
from sandbox.meta import Meta
from sandbox.novaposhta import STATUSES, NovaPoshta
from sandbox.places import Branch
from sandbox.prom import Prom
from sandbox.rozetka import STATUSES as ROZETKA_STATUSES
from sandbox.rozetka import Rozetka
from sandbox.telegram import Telegram

type Channel = Literal["telegram", "instagram", "messenger"]
type Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]
type Marketplace = Literal["rozetka", "prom"]


class Written(BaseModel):
    name: str = "Олена Коваленко"
    text: Text


class Pressed(BaseModel):
    name: str = "Олена Коваленко"
    line: int
    action: str
    title: str = ""


class Bought(BaseModel):
    items: list[str] = Field(min_length=1)
    name: str = "Мельник Іван"  # the surname first, as the marketplaces have it
    phone: str = "380670000003"
    city: str = "Львів"
    branch: str = "5"
    cash: bool = True


class Moved(BaseModel):
    code: str


@dataclass(slots=True)
class Play:
    chats: Chats
    telegram: Telegram
    meta: Meta
    post: NovaPoshta
    # Only where the shop is
    rozetka: Rozetka | None = None
    prom: Prom | None = None
    keycrm: KeyCrm | None = None

    @property
    def marketplaces(self) -> dict[str, Rozetka | Prom]:
        both = {"rozetka": self.rozetka, "prom": self.prom}
        return {name: shop for name, shop in both.items() if shop}

    def marketplace(self, name: Marketplace) -> Rozetka | Prom:
        if shop := self.marketplaces.get(name):
            return shop
        raise HTTPException(404, f"the shop is not on {name}")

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
            "orders": [
                *(
                    {"marketplace": "rozetka", "id": o.id, "ttn": o.ttn, "status": o.status,
                     "title": ROZETKA_STATUSES[o.status], "total": f"{o.total:.0f}"}
                    for o in (self.rozetka.orders.values() if self.rozetka else ())
                ),
                *(
                    {"marketplace": "prom", "id": o.id, "ttn": o.declaration, "status": o.status,
                     "title": o.status, "total": f"{sum(p for *_, p in o.products):.0f}"}
                    for o in (self.prom.orders.values() if self.prom else ())
                ),
            ],
            "items": {
                name: {
                    item_id: {"name": variant.name, "price": f"{shop.items[item_id].price:.0f}",
                              "stock": shop.items[item_id].stock}
                    for item_id, variant in shop.shop.sold_on(name).items()
                }
                for name, shop in self.marketplaces.items()
            },
            "keycrm": self.keycrm
            and {"orders": self.keycrm.orders, "cards": self.keycrm.cards},
        }  # fmt: skip

    def branch(self, city: str, number: str) -> Branch:
        for branch in self.post.branches():
            if branch.city.name == city and branch.number == number:
                return branch
        raise HTTPException(404, f"no branch {number} in {city}")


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

    @router.post("/orders/{marketplace}")
    async def buy(marketplace: Marketplace, bought: Bought) -> dict[str, int]:
        shop = play.marketplace(marketplace)
        if unknown := set(bought.items) - set(shop.items):
            raise HTTPException(404, f"not on {marketplace}: {', '.join(sorted(unknown))}")
        branch = play.branch(bought.city, bought.branch)
        order = shop.buy(bought.items, bought.name, bought.phone, branch, cash=bought.cash)
        return {"id": order}

    @router.post("/orders/{marketplace}/{order_id}/cancel", status_code=204)
    async def cancel(marketplace: Marketplace, order_id: int) -> None:
        shop = play.marketplace(marketplace)
        if order_id not in shop.orders:
            raise HTTPException(404, f"{marketplace} has no order {order_id}")
        shop.cancel(order_id)

    @router.post("/parcels/{number}", status_code=204)
    async def move(number: str, moved: Moved) -> None:
        try:
            play.post.move(number, moved.code)
        except KeyError as error:
            raise HTTPException(404, f"no parcel or status {error}") from error

    return router
