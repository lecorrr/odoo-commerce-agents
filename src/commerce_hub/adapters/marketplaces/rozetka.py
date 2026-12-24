"""Rozetka's seller API. Every answer is a 200; «success» says whether it worked."""

import base64
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from pydantic import BaseModel, Field

from commerce_hub.adapters.http import check, json_of, request
from commerce_hub.adapters.marketplaces.reading import read_all
from commerce_hub.contracts import (
    CancelReason,
    Listing,
    ListingOutcome,
    Marketplace,
    MarketplaceLine,
    MarketplaceOrder,
    Page,
)
from commerce_hub.errors import Refused, Unavailable

_WRONG_TOKEN = 1020
_OPEN, _CANCELLED = 1, 3  # groups of statuses
_WITHOUT_WAYBILL = 0
_CANCELLED_LATELY = timedelta(days=3)
_NOT_AN_ID = "Код товару на Rozetka складається лише з цифр"
# Statuses, the best first. Which of them an order may get next depends on where it stands.
_ACCEPTED = (2, 26)
_SHIPPED = (3,)
_REASONS = {
    CancelReason.NO_STOCK: (42, 16),
    CancelReason.CUSTOMER: (40, 45),
    CancelReason.UNREACHABLE: (18,),
}


class _Item(BaseModel):
    article: str | None = None
    price_offer_id: str | None = None


class _Purchase(BaseModel):
    item_id: int
    item_name: str
    quantity: float
    price: Decimal
    price_with_discount: Decimal | None = None
    item: _Item = Field(default_factory=_Item)


class _City(BaseModel):
    title: str = ""
    name_ua: str | None = None


class _Delivery(BaseModel):
    delivery_service_name: str | None = None
    name_logo: str | None = None
    recipient_title: str | None = None
    place_street: str | None = None
    place_number: str | None = None
    ref_id: str | None = None
    city: _City = Field(default_factory=_City)


class _Order(BaseModel):
    id: int
    amount: Decimal
    amount_with_discount: Decimal | None = None
    status_group: int
    comment: str | None = None
    user_phone: str = ""
    payment_type: str | None = None
    payment_type_name: str | None = None
    ttn: str | None = None
    delivery: _Delivery = Field(default_factory=_Delivery)
    purchases: list[_Purchase] = Field(default_factory=list)


class Rozetka:
    marketplace = Marketplace.ROZETKA

    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str,
        username: str,
        password: str,
        *,
        now: Callable[[], datetime],
    ) -> None:
        self._client = client
        self._url = url
        self._username = username
        self._password = password
        self._now = now
        self._token = ""

    async def orders(self, since: str | None, after: str | None) -> Page[MarketplaceOrder]:
        """All open orders that are still to be sent, then those cancelled within a few days,
        however old they are.
        """
        group, _, number = (after or f"{_OPEN}:1").partition(":")
        query: dict[str, Any] = {"type": group, "page": number, "sort": "-id"}
        if int(group) == _CANCELLED:
            query["status_updated_from"] = f"{self._now() - _CANCELLED_LATELY:%Y-%m-%d}"
        else:
            query["ttn"] = _WITHOUT_WAYBILL
        content = await self._ask("GET", "/orders/search", expand="delivery,purchases", **query)
        following = None
        if int(number) < content["_meta"]["pageCount"]:
            following = f"{group}:{int(number) + 1}"
        elif int(group) == _OPEN:
            following = f"{_CANCELLED}:1"
        rows, unreadable = read_all(content["orders"], _read)
        return Page[MarketplaceOrder](rows=rows, next_id=following, unreadable=unreadable)

    async def accept(self, order_id: str) -> None:
        await self._move(order_id, _ACCEPTED)

    async def cancel(self, order_id: str, reason: CancelReason) -> None:
        await self._move(order_id, _REASONS[reason])

    async def ship(self, order_id: str, tracking: str) -> None:
        await self._move(order_id, _SHIPPED, ttn=tracking)

    async def _move(self, order_id: str, wanted: Sequence[int], **more: str) -> None:
        order = await self._ask("GET", f"/orders/{order_id}", expand="status_available")
        if order["status"] in wanted:
            return
        allowed = {step["child_id"] for step in order["status_available"]}
        status = next((status for status in wanted if status in allowed), None)
        if status is None:
            raise Refused(f"Rozetka: order {order_id} cannot go from {order['status']} to {wanted}")
        await self._ask("PUT", f"/orders/{order_id}", body={"status": status, **more})

    async def update_listings(self, listings: Sequence[Listing]) -> list[ListingOutcome]:
        items = [
            {
                "item_rz_id": int(listing.external_id),
                "price": float(listing.price),
                "stock_quantity": listing.quantity,
            }
            for listing in listings
            if _is_item_id(listing.external_id)
        ]
        problems = await self._update_items(items) if items else {}
        if problems and not any(listing.external_id in problems for listing in listings):
            raise _refusal(problems)
        return [
            ListingOutcome(
                listing=listing,
                problem=_words(problems.get(listing.external_id))
                if _is_item_id(listing.external_id)
                else _NOT_AN_ID,
            )
            for listing in listings
        ]

    async def _update_items(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        """What Rozetka did not take, by the id of the item."""
        answer = await self._try("PUT", "/items/mass-update", body={"items": items})
        problems: dict[str, Any] = {} if answer.get("success") else answer.get("errors", {})
        return problems

    async def _ask(
        self, method: str, path: str, *, body: dict[str, Any] | None = None, **query: Any
    ) -> Any:
        answer = await self._try(method, path, body=body, **query)
        if not answer.get("success"):
            raise _refusal(answer.get("errors", {}))
        return answer["content"]

    async def _try(
        self, method: str, path: str, *, body: dict[str, Any] | None = None, **query: Any
    ) -> dict[str, Any]:
        """One request, with a new token when the old one has run out."""
        for token in (self._token, ""):
            if not token:
                await self._sign_in()
            response = await request(
                self._client,
                "Rozetka",
                method,
                f"{self._url}{path}",
                params=query,
                json=body,
                headers={"Authorization": f"Bearer {self._token}", "Content-Language": "uk"},
            )
            check("Rozetka", response)
            answer: dict[str, Any] = json_of("Rozetka", response)
            if _code(answer) != _WRONG_TOKEN:
                return answer
        raise Unavailable("Rozetka: a new token was refused")

    async def check(self) -> None:
        """Raise unless Rozetka takes our login."""
        await self._sign_in()

    async def _sign_in(self) -> None:
        password = base64.b64encode(self._password.encode()).decode()
        response = await request(
            self._client,
            "Rozetka",
            "POST",
            f"{self._url}/sites",
            json={"username": self._username, "password": password},
        )
        check("Rozetka", response)
        answer = json_of("Rozetka", response)
        if not answer.get("success"):
            raise Unavailable("Rozetka: the login or the password was refused")
        self._token = answer["content"]["access_token"]


def _read(data: dict[str, Any]) -> MarketplaceOrder:
    order = _Order.model_validate(data)
    # Rozetka writes the surname first.
    surname, _, first_name = (order.delivery.recipient_title or "").partition(" ")
    place = order.delivery
    is_nova_poshta = place.name_logo == "nova-pochta"
    return MarketplaceOrder(
        marketplace=Marketplace.ROZETKA,
        id=str(order.id),
        first_name=first_name.split(" ")[0],
        last_name=surname,
        phone=order.user_phone,
        branch_ref=(place.ref_id or "") if is_nova_poshta else "",
        delivery_text=", ".join(
            filter(
                None,
                (place.delivery_service_name, place.city.name_ua or place.city.title,
                 place.place_street, place.place_number and f"№{place.place_number}"),
            )
        ),
        cash_on_delivery={"cash": True, "card": False}.get(order.payment_type or ""),
        payment_text=order.payment_type_name or order.payment_type or "",
        lines=tuple(
            MarketplaceLine(
                external_id=str(line.item_id),
                sku=line.item.price_offer_id or line.item.article or "",
                name=line.item_name,
                quantity=line.quantity,
                price=line.price if line.price_with_discount is None else line.price_with_discount,
            )
            for line in order.purchases
        ),
        total=order.amount if order.amount_with_discount is None else order.amount_with_discount,
        comment=order.comment or "",
        cancelled=order.status_group == _CANCELLED,
        is_sent=bool(order.ttn),
    )  # fmt: skip


def _is_item_id(text: str) -> bool:
    """A person types it into Odoo, and one that is wrong must not hold up all the others."""
    return text.isascii() and text.isdigit()


def _code(answer: Mapping[str, Any]) -> int | None:
    errors = answer.get("errors")
    return errors.get("code") if isinstance(errors, dict) else None


def _refusal(errors: Mapping[str, Any]) -> Refused:
    return Refused(f"Rozetka: {errors.get('code')} {errors.get('description') or errors}")


def _words(problem: Any) -> str | None:
    """Reasons come as [{"id": 1, "value": ["the price grew too much"]}]."""
    if not problem:
        return None
    texts = [str(text) for reason in problem.get("reason", []) for text in reason.get("value", [])]
    return "; ".join(texts) or str(problem)
