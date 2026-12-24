"""KeyCRM's open API: a page of at most 50, and 20 requests a minute with one key."""

from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from sandbox.shop import Shop

_REQUESTS_PER_MINUTE = 20
_LARGEST_PAGE = 50


@dataclass(slots=True)
class KeyCrm:
    shop: Shop
    key: str
    now: Callable[[], datetime]
    orders: list[dict[str, Any]] = field(default_factory=list)
    cards: list[dict[str, Any]] = field(default_factory=list)
    _requests: deque[datetime] = field(default_factory=deque)

    def is_too_fast(self) -> bool:
        now = self.now()
        while self._requests and now - self._requests[0] > timedelta(minutes=1):
            self._requests.popleft()
        self._requests.append(now)
        return len(self._requests) > _REQUESTS_PER_MINUTE

    def offers(self, query: Mapping[str, str]) -> dict[str, Any]:
        wanted = set(filter(None, query.get("filter[sku]", "").split(",")))
        products = _numbered(variant.product for variant in self.shop.variants)
        categories = _numbered(variant.category for variant in self.shop.variants)
        return _page(
            [
                {
                    "id": number,
                    "product_id": products[variant.product],
                    "sku": variant.sku,
                    "price": float(variant.price),
                    "quantity": variant.stock,
                    "in_reserve": 0,
                    "properties": [{"name": variant.option, "value": variant.value}]
                    if variant.option
                    else [],
                    "product": {
                        "id": products[variant.product],
                        "name": variant.product,
                        "description": variant.description,
                        "currency_code": "UAH",
                        "is_archived": False,
                        "category_id": categories[variant.category],
                    },
                }
                for number, variant in enumerate(self.shop.variants, 1)
                if not wanted or variant.sku in wanted
            ],
            query,
        )

    def categories(self, query: Mapping[str, str]) -> dict[str, Any]:
        wanted = set(filter(None, query.get("filter[category_id]", "").split(",")))
        return _page(
            [
                {"id": number, "name": name, "parent_id": None}
                for name, number in _numbered(v.category for v in self.shop.variants).items()
                if not wanted or str(number) in wanted
            ],
            query,
        )

    def create_order(self, body: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        missing = [name for name in ("source_id", "buyer") if not body.get(name)]
        if missing:
            errors = {name: [f"The {name} field is required."] for name in missing}
            return 422, {"message": "The given data was invalid.", "errors": errors}
        total = sum(line["price"] * line["quantity"] for line in body.get("products", []))
        order = {
            "id": 1001 + len(self.orders),
            "source_id": body["source_id"],
            "source_uuid": body.get("source_uuid"),
            "grand_total": total,
            "status": {"id": 1, "name": "Нове", "group_id": 1},
            "buyer": body["buyer"],
            "shipping": {
                **body.get("shipping", {}),
                "tracking_code": None,
                "shipping_status": None,
            },
            "products": body.get("products", []),
        }
        self.orders.append(order)
        return 201, order

    def find_orders(self, query: Mapping[str, str]) -> dict[str, Any]:
        phone = query.get("filter[buyer_phone]", "")
        return _page([o for o in self.orders if phone in ("", o["buyer"].get("phone"))], query)

    def create_card(self, body: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        card = {"id": 501 + len(self.cards), **body}
        self.cards.append(card)
        return 201, card


def routes(crm: KeyCrm) -> APIRouter:
    router = APIRouter(prefix="/keycrm/v1")

    def answer(request: Request, act: Callable[[], tuple[int, dict[str, Any]]]) -> Response:
        if request.headers.get("authorization") != f"Bearer {crm.key}":
            return JSONResponse({"message": "Unauthenticated."}, 401)
        if crm.is_too_fast():
            return JSONResponse({"message": "Too Many Attempts."}, 429, {"Retry-After": "60"})
        status, result = act()
        return JSONResponse(result, status)

    @router.get("/offers")
    async def offers(request: Request) -> Response:
        return answer(request, lambda: (200, crm.offers(request.query_params)))

    @router.get("/products/categories")
    async def categories(request: Request) -> Response:
        return answer(request, lambda: (200, crm.categories(request.query_params)))

    @router.post("/order")
    async def create_order(body: dict[str, Any], request: Request) -> Response:
        return answer(request, lambda: crm.create_order(body))

    @router.get("/order")
    async def find_orders(request: Request) -> Response:
        return answer(request, lambda: (200, crm.find_orders(request.query_params)))

    @router.post("/pipelines/cards")
    async def create_card(body: dict[str, Any], request: Request) -> Response:
        return answer(request, lambda: crm.create_card(body))

    return router


def _numbered(names: Iterable[str]) -> dict[str, int]:
    return {name: number for number, name in enumerate(dict.fromkeys(names), 1)}


def _page(rows: list[dict[str, Any]], query: Mapping[str, str]) -> dict[str, Any]:
    page = int(query.get("page", 1))
    limit = min(int(query.get("limit", 15)), _LARGEST_PAGE)
    return {
        "total": len(rows),
        "current_page": page,
        "per_page": limit,
        "data": rows[(page - 1) * limit : page * limit],
    }
