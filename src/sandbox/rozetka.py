"""Rozetka's API for sellers. Every answer is HTTP 200, and "success" says what happened."""

import base64
import binascii
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Request

from sandbox.places import Branch
from sandbox.shop import Shop

_NEXT = {
    1: (2, 26, 16, 18, 40, 42, 45),
    26: (2, 16, 18, 40, 42),
    2: (3, 16, 18, 40, 42),
    3: (4, 5),
    4: (5,),
    5: (6, 12),
}
STATUSES = {
    1: "Нове замовлення", 2: "Комплектується", 3: "Передано в службу доставки", 4: "Доставляється",
    5: "Чекає в пункті самовивозу", 6: "Посилку отримано", 12: "Клієнт не забрав",
    16: "Немає в наявності", 18: "Не вдалося зв'язатися", 26: "Обробляється менеджером",
    40: "Покупець передумав", 42: "Немає в наявності", 45: "Скасовано покупцем",
}  # fmt: skip
_OPEN, _DONE, _CANCELLED = 1, 2, 3
_PER_PAGE = 20
_TOKEN_LIVES = timedelta(hours=24)


@dataclass(slots=True)
class Purchase:
    item_id: str
    name: str
    sku: str
    quantity: int
    price: Decimal


@dataclass(slots=True)
class Order:
    id: int
    name: str  # the surname first
    phone: str
    branch: Branch
    is_cash: bool
    purchases: list[Purchase]
    created_at: datetime
    status_updated_at: datetime
    status: int = 1
    ttn: str = ""

    @property
    def group(self) -> int:
        if self.status == 6:
            return _DONE
        return _OPEN if self.status in _NEXT else _CANCELLED

    @property
    def total(self) -> Decimal:
        return sum((p.price * p.quantity for p in self.purchases), Decimal(0))


@dataclass(slots=True)
class Item:
    price: Decimal
    stock: int


@dataclass(slots=True)
class Rozetka:
    shop: Shop
    username: str
    password: str
    now: Callable[[], datetime]
    numbers: Iterator[int]
    orders: dict[int, Order] = field(default_factory=dict)
    items: dict[str, Item] = field(init=False)
    _tokens: dict[str, datetime] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Not yet what the shop has now: the first round of the hub puts that right.
        self.items = {
            item_id: Item(self.shop.price_on("rozetka", variant), stock=variant.stock)
            for item_id, variant in self.shop.sold_on("rozetka").items()
        }

    def buy(self, item_ids: list[str], name: str, phone: str, branch: Branch, *, cash: bool) -> int:
        """A customer orders on Rozetka."""
        known = self.shop.sold_on("rozetka")
        order = Order(
            id=next(self.numbers),
            name=name,
            phone=phone,
            branch=branch,
            is_cash=cash,
            purchases=[
                Purchase(
                    item_id, known[item_id].name, known[item_id].sku, 1, self.items[item_id].price
                )
                for item_id in item_ids
            ],
            created_at=self.now(),
            status_updated_at=self.now(),
        )
        self.orders[order.id] = order
        return order.id

    def cancel(self, order_id: int) -> None:
        """The customer changes their mind."""
        order = self.orders[order_id]
        order.status, order.status_updated_at = 45, self.now()

    def sign_in(self, body: Mapping[str, Any]) -> dict[str, Any]:
        try:
            password = base64.b64decode(str(body.get("password")), validate=True).decode()
        except (binascii.Error, UnicodeDecodeError):
            password = ""
        if (body.get("username"), password) != (self.username, self.password):
            return _error(1002, "incorrect_username_or_password")
        token = uuid4().hex
        self._tokens[token] = self.now()
        return {"success": True, "content": {"id": 1, "access_token": token}}

    def knows(self, token: str) -> bool:
        given = self._tokens.get(token)
        return given is not None and self.now() - given < _TOKEN_LIVES

    def search(self, query: Mapping[str, str]) -> dict[str, Any]:
        group, page = int(query.get("type", _OPEN)), int(query.get("page", 1))
        start, with_ttn = query.get("status_updated_from", ""), query.get("ttn")
        found = [
            order
            for order in sorted(self.orders.values(), key=lambda o: -o.id)
            if order.group == group
            and f"{order.status_updated_at:%Y-%m-%d}" >= start
            and with_ttn in {None, str(int(bool(order.ttn)))}
        ]
        shown = found[(page - 1) * _PER_PAGE : page * _PER_PAGE]
        pages = max(1, -(-len(found) // _PER_PAGE))
        meta = {
            "totalCount": len(found),
            "pageCount": pages,
            "currentPage": page,
            "perPage": _PER_PAGE,
        }
        expand = set(query.get("expand", "").split(","))
        orders = [_show(order, expand) for order in shown]
        return {"success": True, "content": {"orders": orders, "_meta": meta}}

    def show(self, order_id: int, query: Mapping[str, str]) -> dict[str, Any]:
        order = self.orders.get(order_id)
        if order is None:
            return _error(1001, "order_not_found")
        return {"success": True, "content": _show(order, set(query.get("expand", "").split(",")))}

    def change(self, order_id: int, body: Mapping[str, Any]) -> dict[str, Any]:
        order = self.orders.get(order_id)
        if order is None:
            return _error(1001, "order_not_found")
        status = int(body.get("status", 0))
        if status not in _NEXT.get(order.status, ()):
            return _error(1003, "status_is_not_available")
        if status == 3 and not body.get("ttn"):
            return _error(1004, "ttn_is_required")
        order.status, order.status_updated_at = status, self.now()
        order.ttn = str(body.get("ttn") or order.ttn)
        return {"success": True, "content": _show(order, set())}

    def update_items(self, body: Mapping[str, Any]) -> dict[str, Any]:
        rows = body.get("items", [])
        if len(rows) > 1000:
            return _error(1005, "too_many_items")
        problems = {}
        for row in rows:
            item_id = str(row["item_rz_id"])
            if problem := self._update(item_id, Decimal(str(row["price"])), row["stock_quantity"]):
                problems[item_id] = {"reason": [{"id": 1, "value": [problem]}]}
        return (
            {"success": False, "errors": problems} if problems else {"success": True, "content": {}}
        )

    def _update(self, item_id: str, price: Decimal, stock: int) -> str:
        item = self.items.get(item_id)
        if item is None:
            return "Товар не знайдено"
        if not item.price / 2 < price < item.price * Decimal("1.5"):
            return "Ціна змінилася занадто різко, її перевірить менеджер"
        item.price, item.stock = price, stock
        return ""


def routes(rozetka: Rozetka) -> APIRouter:
    router = APIRouter(prefix="/rozetka")

    def refused(request: Request) -> dict[str, Any] | None:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        return None if rozetka.knows(token) else _error(1020, "incorrect_access_token")

    @router.post("/sites")
    async def sign_in(body: dict[str, Any]) -> dict[str, Any]:
        return rozetka.sign_in(body)

    @router.get("/orders/search")
    async def search(request: Request) -> dict[str, Any]:
        return refused(request) or rozetka.search(request.query_params)

    @router.get("/orders/{order_id}")
    async def show(order_id: int, request: Request) -> dict[str, Any]:
        return refused(request) or rozetka.show(order_id, request.query_params)

    @router.put("/orders/{order_id}")
    async def change(order_id: int, body: dict[str, Any], request: Request) -> dict[str, Any]:
        return refused(request) or rozetka.change(order_id, body)

    @router.put("/items/mass-update")
    async def update_items(body: dict[str, Any], request: Request) -> dict[str, Any]:
        return refused(request) or rozetka.update_items(body)

    return router


def _show(order: Order, expand: set[str]) -> dict[str, Any]:
    shown: dict[str, Any] = {
        "id": order.id,
        "created": f"{order.created_at:%Y-%m-%d %H:%M:%S}",
        "amount": f"{order.total:.2f}",
        "amount_with_discount": f"{order.total:.2f}",
        "status": order.status,
        "status_group": order.group,
        "comment": "",
        "user_phone": order.phone,
        "ttn": order.ttn,
        "payment_type": "cash" if order.is_cash else "card",
        "payment_type_name": "Оплата під час отримання" if order.is_cash else "Карткою онлайн",
    }
    if "delivery" in expand:
        city = order.branch.city
        shown["delivery"] = {
            "delivery_service_name": "Нова Пошта",
            "name_logo": "nova-pochta",
            "ref_id": order.branch.ref,
            "recipient_title": order.name,
            "place_street": order.branch.street,
            "place_number": order.branch.number,
            "city": {"title": city.name, "name_ua": city.name},
        }
    if "purchases" in expand:
        shown["purchases"] = [
            {
                "item_id": int(line.item_id),
                "item_name": line.name,
                "quantity": line.quantity,
                "price": f"{line.price:.2f}",
                "price_with_discount": f"{line.price:.2f}",
                "item": {"article": line.sku, "price_offer_id": line.sku},
            }
            for line in order.purchases
        ]
    if "status_available" in expand:
        shown["status_available"] = [
            {"parent_id": order.status, "child_id": status}
            for status in _NEXT.get(order.status, ())
        ]
    return shown


def _error(code: int, message: str) -> dict[str, Any]:
    return {
        "success": False,
        "errors": {"message": message, "code": code, "description": message.replace("_", " ")},
    }
