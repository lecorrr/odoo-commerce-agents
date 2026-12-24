"""Prom.ua. Money comes as text, and the seller names the ways to pay as they like."""

import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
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
from commerce_hub.errors import Refused

_PAGE = 100
_FIRST_LOOK = timedelta(days=1)
_OVERLAP = timedelta(minutes=5)  # their clock and ours are not the same
_REASONS = {
    CancelReason.NO_STOCK: "not_available",
    CancelReason.CUSTOMER: "buyers_request",
    CancelReason.UNREACHABLE: "invalid_phone_number",
}
_CASH = re.compile(r"наклад|налож|при отриманн|при получен|післяплат", re.IGNORECASE)
_PAID = frozenset({"paid", "paid_out"})


class _Product(BaseModel):
    id: int
    external_id: str | None = None
    sku: str | None = None
    name: str = ""
    quantity: float
    price: str


class _Provider(BaseModel):
    provider: str | None = None
    recipient_warehouse_id: str | None = None
    declaration_number: str | None = None  # of the waybill


class _Named(BaseModel):
    name: str = ""


class _Payment(BaseModel):
    status: str | None = None


class _Order(BaseModel):
    id: int
    client_first_name: str | None = None
    client_last_name: str | None = None
    client_notes: str | None = None
    phone: str | None = None
    price: str
    products: list[_Product] = Field(default_factory=list)
    delivery_option: _Named | None = None
    delivery_provider_data: _Provider | None = None
    delivery_address: str | None = None
    payment_option: _Named | None = None
    payment_data: _Payment | None = None
    status: str


class Prom:
    marketplace = Marketplace.PROM

    def __init__(
        self, client: httpx.AsyncClient, url: str, token: str, *, now: Callable[[], datetime]
    ) -> None:
        self._client = client
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}", "X-LANGUAGE": "uk"}
        self._now = now

    async def orders(self, since: str | None, after: str | None) -> Page[MarketplaceOrder]:
        """Orders changed since the last round, the newest first, in pages by their id."""
        started = self._now()
        start = datetime.fromisoformat(since) if since else started - _FIRST_LOOK
        query = {
            "last_modified_from": f"{start.astimezone(UTC):%Y-%m-%dT%H:%M:%S}",
            "limit": _PAGE,
            **({"last_id": after} if after else {}),
        }
        found = (await self._ask("GET", "/orders/list", params=query))["orders"]
        is_last = len(found) < _PAGE
        rows, unreadable = read_all((o for o in found if o.get("status") != "draft"), _read)
        return Page[MarketplaceOrder](
            rows=rows,
            next_id=None if is_last else str(min(order["id"] for order in found) - 1),
            as_of=(started - _OVERLAP).isoformat(),
            unreadable=unreadable,
        )

    async def accept(self, order_id: str) -> None:
        await self._set_status(order_id, {"status": "received"})

    async def cancel(self, order_id: str, reason: CancelReason) -> None:
        await self._set_status(
            order_id, {"status": "canceled", "cancellation_reason": _REASONS[reason]}
        )

    async def ship(self, order_id: str, tracking: str) -> None:
        await self._ask(
            "POST",
            "/delivery/save_declaration_id",
            json={
                "order_id": int(order_id),
                "declaration_id": tracking,
                "delivery_type": "nova_poshta",
            },
        )

    async def _set_status(self, order_id: str, body: dict[str, Any]) -> None:
        answer = await self._ask(
            "POST", "/orders/set_status", json={"ids": [int(order_id)], **body}
        )
        # Not an error when the order has this status already, so the reason is only written down.
        if int(order_id) not in answer.get("processed_ids", []) and answer.get("warning_message"):
            raise Refused(f"Prom: order {order_id}: {answer['warning_message']}")

    async def update_listings(self, listings: Sequence[Listing]) -> list[ListingOutcome]:
        answer = await self._ask(
            "POST",
            "/products/edit_by_external_id",
            json=[
                {
                    "id": listing.external_id,
                    "price": float(listing.price),
                    "quantity_in_stock": listing.quantity,
                    "presence": "available" if listing.quantity else "not_available",
                }
                for listing in listings
            ],
        )
        problems = answer.get("errors") or {}
        return [
            ListingOutcome(
                listing=listing,
                problem=str(problems[listing.external_id])
                if listing.external_id in problems
                else None,
            )
            for listing in listings
        ]

    async def check(self) -> None:
        """Raise unless Prom knows our token."""
        await self._ask("GET", "/orders/list", params={"limit": 1})

    async def _ask(self, method: str, path: str, **options: Any) -> Any:
        response = await request(
            self._client, "Prom", method, f"{self._url}{path}", headers=self._headers, **options
        )
        reason = "" if response.is_success else str(json_of("Prom", response).get("error", ""))
        check("Prom", response, reason)
        return json_of("Prom", response)


def _read(data: dict[str, Any]) -> MarketplaceOrder:
    order = _Order.model_validate(data)
    provider = order.delivery_provider_data or _Provider()
    payment = (order.payment_option or _Named()).name
    return MarketplaceOrder(
        marketplace=Marketplace.PROM,
        id=str(order.id),
        first_name=order.client_first_name or "",
        last_name=order.client_last_name or "",
        phone=order.phone or "",
        branch_ref=provider.recipient_warehouse_id or ""
        if provider.provider == "nova_poshta"
        else "",
        delivery_text=", ".join(
            filter(None, ((order.delivery_option or _Named()).name, order.delivery_address))
        ),
        cash_on_delivery=_is_cash(payment, order.payment_data),
        payment_text=payment,
        lines=tuple(
            MarketplaceLine(
                external_id=line.external_id or str(line.id),
                sku=line.sku or "",
                name=line.name,
                quantity=line.quantity,
                price=_money(line.price),
            )
            for line in order.products
        ),
        total=_money(order.price),
        comment=order.client_notes or "",
        cancelled=order.status in {"canceled", "cancelled"},
        is_sent=order.status == "delivered" or bool(provider.declaration_number),
    )


def _is_cash(name: str, payment: _Payment | None) -> bool | None:
    if payment and payment.status in _PAID:
        return False
    return True if _CASH.search(name) else None


def _money(text: str) -> Decimal:
    """«4 704 грн.» or «4704,50»."""
    digits = re.sub(r"[^\d,.]", "", text).rstrip(".").replace(",", ".")
    return Decimal(digits)
