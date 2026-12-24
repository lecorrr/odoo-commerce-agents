"""Prom.ua. Money is text with a currency in it, and the seller names the ways to pay."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from sandbox.places import Branch
from sandbox.shop import Shop

_NEXT = {
    "pending": ("received", "paid", "canceled"),
    "received": ("paid", "delivered", "canceled"),
    "paid": ("delivered", "canceled"),
}
_REASONS = {
    "not_available", "price_changed", "buyers_request", "not_enough_fields", "duplicate",
    "invalid_phone_number", "less_than_minimal_price", "another", "payment_not_received",
    "no_product_variants",
}  # fmt: skip


@dataclass(slots=True)
class Order:
    id: int
    first_name: str
    last_name: str
    phone: str
    branch: Branch
    is_cash: bool
    products: list[tuple[str, str, str, Decimal]]  # the id of the seller, the code, name, price
    changed_at: datetime
    status: str = "pending"
    declaration: str = ""


@dataclass(slots=True)
class Item:
    price: Decimal
    stock: int


@dataclass(slots=True)
class Prom:
    shop: Shop
    token: str
    now: Callable[[], datetime]
    numbers: Iterator[int]
    orders: dict[int, Order] = field(default_factory=dict)
    items: dict[str, Item] = field(init=False)

    def __post_init__(self) -> None:
        self.items = {
            item_id: Item(self.shop.price_on("prom", variant), variant.stock)
            for item_id, variant in self.shop.sold_on("prom").items()
        }

    def buy(self, item_ids: list[str], name: str, phone: str, branch: Branch, *, cash: bool) -> int:
        last_name, _, first_name = name.partition(" ")
        known = self.shop.sold_on("prom")
        order = Order(
            id=next(self.numbers),
            first_name=first_name,
            last_name=last_name,
            phone=f"+{phone}",
            branch=branch,
            is_cash=cash,
            products=[
                (item_id, known[item_id].sku, known[item_id].name, self.items[item_id].price)
                for item_id in item_ids
            ],
            changed_at=self.now(),
        )
        self.orders[order.id] = order
        return order.id

    def cancel(self, order_id: int) -> None:
        order = self.orders[order_id]
        order.status, order.changed_at = "canceled", self.now()

    def list_orders(self, query: Mapping[str, str]) -> dict[str, Any]:
        start = query.get("last_modified_from")
        since = datetime.fromisoformat(start).replace(tzinfo=UTC) if start else None
        last_id = int(query.get("last_id") or 2**62)
        found = [
            order
            for order in sorted(self.orders.values(), key=lambda o: -o.id)
            if order.id <= last_id and (since is None or order.changed_at >= since)
        ]
        return {
            "orders": [_show(order) for order in found[: min(int(query.get("limit", 20)), 100)]]
        }

    def set_status(self, body: Mapping[str, Any]) -> dict[str, Any]:
        status, done, warning = body.get("status"), [], ""
        if status == "canceled" and body.get("cancellation_reason") not in _REASONS:
            return {"error": "cancellation_reason is required"}
        for order_id in body.get("ids", []):
            order = self.orders.get(order_id)
            if order and status in _NEXT.get(order.status, ()):
                order.status, order.changed_at = str(status), self.now()
                done.append(order_id)
            else:
                warning = f"Замовлення {order_id} не може перейти в статус {status}"
        return {"processed_ids": done, **({"warning_message": warning} if warning else {})}

    def save_declaration(self, body: Mapping[str, Any]) -> dict[str, Any]:
        order = self.orders.get(int(body.get("order_id", 0)))
        if order is None or not body.get("declaration_id"):
            return {"error": "order or declaration is not found"}
        order.declaration, order.changed_at = str(body["declaration_id"]), self.now()
        return {"status": "success"}

    def edit_products(self, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        done, errors = [], {}
        for row in rows:
            item = self.items.get(str(row["id"]))
            if item is None:
                errors[str(row["id"])] = "Товар з таким external_id не знайдено"
                continue
            item.price, item.stock = Decimal(str(row["price"])), int(row["quantity_in_stock"])
            done.append(row["id"])
        return {"processed_ids": done, "errors": errors}


def routes(prom: Prom) -> APIRouter:
    router = APIRouter(prefix="/prom/api/v1")

    def answer(request: Request, act: Callable[[], dict[str, Any]]) -> Response:
        if request.headers.get("authorization") != f"Bearer {prom.token}":
            return JSONResponse({"error": "Not authenticated"}, 401)
        result = act()
        return JSONResponse(result, 400 if "error" in result else 200)

    @router.get("/orders/list")
    async def list_orders(request: Request) -> Response:
        return answer(request, lambda: prom.list_orders(request.query_params))

    @router.post("/orders/set_status")
    async def set_status(body: dict[str, Any], request: Request) -> Response:
        return answer(request, lambda: prom.set_status(body))

    @router.post("/delivery/save_declaration_id")
    async def save_declaration(body: dict[str, Any], request: Request) -> Response:
        return answer(request, lambda: prom.save_declaration(body))

    @router.post("/products/edit_by_external_id")
    async def edit_products(body: list[dict[str, Any]], request: Request) -> Response:
        return answer(request, lambda: prom.edit_products(body))

    return router


def _show(order: Order) -> dict[str, Any]:
    total = sum((price for *_, price in order.products), Decimal(0))
    branch = order.branch
    return {
        "id": order.id,
        "date_created": f"{order.changed_at.astimezone(UTC):%Y-%m-%dT%H:%M:%S+00:00}",
        "client_first_name": order.first_name,
        "client_last_name": order.last_name,
        "client_notes": "",
        "phone": order.phone,
        "email": None,
        "price": _money(total),
        "full_price": _money(total),
        "products": [
            {
                "id": 1_500_000_000 + index,
                "external_id": item_id,
                "sku": sku,
                "name": name,
                "quantity": 1,
                "price": _money(price),
                "total_price": _money(price),
            }
            for index, (item_id, sku, name, price) in enumerate(order.products)
        ],
        "delivery_option": {"id": 1, "name": "Нова Пошта"},
        "delivery_address": f"{branch.city.name}, {branch.name}",
        "delivery_provider_data": {
            "provider": "nova_poshta",
            "recipient_warehouse_id": branch.ref,
            "declaration_number": order.declaration or None,
        },
        "payment_option": {
            "id": 2,
            "name": "Накладений платіж" if order.is_cash else "Пром-оплата",
        },
        "payment_data": None if order.is_cash else {"type": "evopay", "status": "paid"},
        "status": order.status,
    }


def _money(value: Decimal) -> str:
    """«4 452 грн.», with the spaces that do not break a line."""
    return f"{value:,.0f}".replace(",", "\u00a0") + "\u00a0грн."
