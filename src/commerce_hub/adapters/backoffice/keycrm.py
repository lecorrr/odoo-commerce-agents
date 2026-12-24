"""KeyCRM, for a shop that runs on it instead of Odoo.

Its API takes 20 requests a minute with one key, has no search over branches of Nova Poshta and no
place where a person could answer a chat. So the address travels as text, and a hand-over becomes a
card in a pipeline with everything a manager needs to call back.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from itertools import batched
from typing import Any

import httpx

from commerce_hub.adapters.http import check, json_of, request
from commerce_hub.adapters.pace import Pace
from commerce_hub.contracts import (
    Author,
    Card,
    Conversation,
    Message,
    Offer,
    OrderStatus,
    Page,
    Parcel,
    Payment,
    PlacedOrder,
    Proposal,
)
from commerce_hub.core import phone as phones

_PAGE = 50  # the most that KeyCRM gives at once
_PAYMENTS = {Payment.CASH_ON_DELIVERY: "Накладений платіж", Payment.PREPAID: "Передоплата"}
_AUTHORS = {Author.CUSTOMER: "Клієнт", Author.ASSISTANT: "Помічник", Author.OPERATOR: "Менеджер"}


class KeyCrm:
    name = "keycrm"

    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str,
        key: str,
        *,
        source_id: int,
        pipeline_id: int | None,
        pace: Pace,
    ) -> None:
        self._client = client
        self._url = url
        self._headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
        self._source_id = source_id
        self._pipeline_id = pipeline_id
        self._pace = pace
        self._categories: dict[int, str] = {}  # those that this round over the catalogue has met

    async def changed_cards(self, since: str | None, after: str | None) -> Page[Card]:
        """Always all cards: KeyCRM has no filter by the time of a change."""
        number = int(after or 1)
        page = await self._get("/offers", {"include": "product", "page": number}, background=True)
        offers = [offer for offer in page["data"] if offer.get("sku")]
        if after is None:
            self._categories.clear()  # one of them may have a new name
        await self._learn_categories({offer["product"].get("category_id") for offer in offers})
        is_last = page["current_page"] * page["per_page"] >= page["total"]
        return Page[Card](
            rows=tuple(_card(offer, self._categories) for offer in offers),
            next_id=None if is_last else str(number + 1),
        )

    async def _learn_categories(self, ids: set[int | None]) -> None:
        """An offer has only the number of its category. A page of offers has 50 at most."""
        if new := sorted(number for number in ids if number and number not in self._categories):
            query = {"filter[category_id]": ",".join(map(str, new))}
            page = await self._get("/products/categories", query, background=True)
            self._categories |= {row["id"]: row["name"] for row in page["data"]}

    async def offers(self, skus: Sequence[str]) -> list[Offer]:
        found: list[dict[str, Any]] = []
        for batch in batched(skus, _PAGE, strict=False):
            query = {"include": "product", "filter[sku]": ",".join(batch)}
            found += (await self._get("/offers", query))["data"]
        return [
            Offer(
                sku=offer["sku"],
                name=_name(offer),
                price=_money(offer["price"]),
                currency=offer["product"].get("currency_code") or "UAH",
                available=max(0, int(offer["quantity"] - (offer.get("in_reserve") or 0))),
            )
            for offer in found
            # What has no price yet is not offered for nothing.
            if offer["price"] and not offer["product"].get("is_archived")
        ]

    async def check(self) -> None:
        """Raise unless KeyCRM answers and knows our key."""
        await self.offers(["-"])

    async def place_order(self, proposal: Proposal) -> PlacedOrder:
        # KeyCRM would take the same order twice, so a repeated attempt looks for the first one.
        for order in await self._orders_of(proposal.phone):
            if order.get("source_uuid") == str(proposal.id):
                return PlacedOrder(order=str(order["id"]), total=_money(order["grand_total"]))
        full_name = f"{proposal.first_name} {proposal.last_name}"
        created = await self._post(
            "/order",
            {
                "source_id": self._source_id,
                "source_uuid": str(proposal.id),
                "buyer": {"full_name": full_name, "phone": proposal.phone},
                "manager_comment": "Замовлення з чату. Клієнт підтвердив склад і суму кнопкою.",
                "shipping": {
                    "shipping_service": "Нова Пошта",
                    "shipping_receive_point": proposal.address,
                    "recipient_full_name": full_name,
                    "recipient_phone": proposal.phone,
                },
                "products": [
                    {
                        "sku": line.sku,
                        "name": line.name,
                        "price": float(line.price),
                        "quantity": line.quantity,
                    }
                    for line in proposal.lines
                ],
                "payments": [
                    {
                        "payment_method": _PAYMENTS[proposal.payment],
                        "amount": float(proposal.total),
                        "status": "not_paid",
                    }
                ],
            },
        )
        return PlacedOrder(order=str(created["id"]), total=_money(created["grand_total"]))

    async def order_status(self, number: str, phone: str) -> OrderStatus | None:
        for order in await self._orders_of(phone):
            if str(order["id"]) == number.strip().lstrip("№#"):
                return _status(order)
        return None

    async def ask_to_contact(self, conversation: Conversation, messages: Sequence[Message]) -> None:
        name = conversation.customer_name or "Клієнт із чату"
        dialogue = "\n".join(f"{_AUTHORS[item.author]}: {item.text}" for item in messages)
        about = [conversation.handoff_summary or "", f"Канал: {conversation.channel}", dialogue]
        card: dict[str, Any] = {
            "title": f"Чат: {name}"[:190],
            "source_id": self._source_id,
            "manager_comment": "\n\n".join(filter(None, about))[-4000:],
            "contact": {"full_name": name, "phone": conversation.customer_phone},
            "communicate_at": _moment(conversation.handoff_at),
        }
        if self._pipeline_id:
            card["pipeline_id"] = self._pipeline_id
        await self._post("/pipelines/cards", card)

    async def _orders_of(self, phone: str) -> list[dict[str, Any]]:
        number = phones.parse(phone)
        if number is None:
            return []
        page = await self._get(
            "/order", {"include": "status,shipping", "filter[buyer_phone]": number}
        )
        orders: list[dict[str, Any]] = page["data"]
        return orders

    async def _get(self, path: str, query: dict[str, Any], *, background: bool = False) -> Any:
        await self._pace.turn(background=background)
        return await self._ask("GET", path, params={"limit": _PAGE, **query})

    async def _post(self, path: str, body: dict[str, Any]) -> Any:
        await self._pace.turn()
        return await self._ask("POST", path, json=body)

    async def _ask(self, method: str, path: str, **options: Any) -> Any:
        response = await request(
            self._client, "KeyCRM", method, f"{self._url}{path}", headers=self._headers, **options
        )
        reason = "" if response.is_success else str(json_of("KeyCRM", response).get("message", ""))
        check("KeyCRM", response, reason)
        return json_of("KeyCRM", response)


def _card(offer: dict[str, Any], categories: Mapping[int, str]) -> Card:
    product = offer["product"]
    return Card(
        sku=offer["sku"],
        group=str(offer["product_id"]),
        name=_name(offer),
        category=categories.get(product.get("category_id"), ""),
        description=product.get("description") or "",
        attributes=_properties(offer),
        active=not product.get("is_archived"),
    )


def _name(offer: dict[str, Any]) -> str:
    variant = ", ".join(_properties(offer).values())
    return f"{offer['product']['name']} ({variant})" if variant else str(offer["product"]["name"])


def _properties(offer: dict[str, Any]) -> dict[str, str]:
    return {str(item["name"]): str(item["value"]) for item in offer.get("properties") or []}


def _status(order: dict[str, Any]) -> OrderStatus:
    shipping = order.get("shipping") or {}
    tracking = shipping.get("tracking_code")
    parcel = Parcel(
        number=tracking,
        state=shipping.get("shipping_status") or "",
        city=shipping.get("shipping_address_city") or "",
        branch=shipping.get("shipping_receive_point") or "",
    ) if tracking else None  # fmt: skip
    return OrderStatus(
        number=str(order["id"]),
        state=(order.get("status") or {}).get("name") or "",
        total=_money(order["grand_total"]),
        parcel=parcel,
    )


def _money(value: float | str) -> Decimal:
    """KeyCRM writes money as JSON numbers. Through text, so that 0.1 does not grow a tail."""
    return Decimal(str(value))


def _moment(value: datetime | None) -> str | None:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S") if value else None
