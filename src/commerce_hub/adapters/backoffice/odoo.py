"""Odoo over JSON-2. The hub's account may call only the hub_* methods of our modules."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import Any

import httpx

from commerce_hub.adapters.http import json_of, request, retry_after
from commerce_hub.contracts import (
    Article,
    Branch,
    Card,
    City,
    Conversation,
    DeliveryPrice,
    Handler,
    Listing,
    ListingOutcome,
    Marketplace,
    MarketplaceOrder,
    Message,
    Offer,
    OrderStatus,
    Page,
    PlacedOrder,
    Proposal,
    StoredOrder,
)
from commerce_hub.errors import Refused, Unavailable

_SKUS_AT_ONCE = 100  # the limit of Odoo's method
# Odoo dates a change with the start of its transaction, and we see it after the end. An exchange
# with 1C takes minutes, so every round looks back a little further than to the last one.
_LOOK_BACK = timedelta(minutes=5)


class OdooApi:
    def __init__(self, client: httpx.AsyncClient, url: str, database: str, key: str) -> None:
        self._client = client
        self._url = f"{url}/json/2"
        self._headers = {"Authorization": f"bearer {key}", "X-Odoo-Database": database}

    async def call(self, model: str, method: str, **arguments: Any) -> Any:
        response = await request(
            self._client,
            "Odoo",
            "POST",
            f"{self._url}/{model}/{method}",
            json=arguments,
            headers=self._headers,
        )
        answer = json_of("Odoo", response)
        if response.is_success:
            return answer
        reason = answer.get("message", "") if isinstance(answer, dict) else ""
        text = f"Odoo: {method}: {response.status_code} {reason}"
        if response.status_code == httpx.codes.UNPROCESSABLE_ENTITY:
            raise Refused(text)
        # A key that ran out, a module that is not installed, a crash: ours to repair. The work
        # waits in the queue meanwhile.
        raise Unavailable(text, retry_after(response.headers))


class Odoo:
    """What the assistant needs: goods, articles, delivery, orders and the operators' inbox."""

    name = "odoo"

    def __init__(self, api: OdooApi) -> None:
        self._api = api

    async def changed_cards(self, since: str | None, after: str | None) -> Page[Card]:
        page = await self._api.call(
            "product.product",
            "hub_catalogue",
            changed_since=since,
            after_id=int(after or 0),
        )
        return Page[Card](
            rows=tuple(
                Card.model_validate({**row, "group": str(row["group"])}) for row in page["rows"]
            ),
            next_id=str(page["next_id"]) if page["next_id"] else None,
            as_of=_a_little_before(page["as_of"]),
        )

    async def changed_articles(self, since: str | None) -> Page[Article]:
        page = await self._api.call("assistant.article", "hub_articles", changed_since=since)
        rows = [{**row, "id": str(row["id"])} for row in page["rows"]]
        return Page[Article](
            rows=tuple(map(Article.model_validate, rows)), as_of=_a_little_before(page["as_of"])
        )

    async def offers(self, skus: Sequence[str]) -> list[Offer]:
        rows: list[Any] = []
        for batch in batched(skus, _SKUS_AT_ONCE, strict=False):
            rows += await self._api.call("product.product", "hub_offers", skus=list(batch))
        return [Offer.model_validate(row) for row in rows]

    async def check(self) -> None:
        """Raise unless Odoo answers and knows our key."""
        await self.offers(["-"])

    async def cities(self, query: str) -> list[City]:
        rows = await self._api.call("delivery.carrier", "hub_cities", query=query)
        return [City.model_validate(row) for row in rows]

    async def branches(self, city_ref: str, query: str) -> list[Branch]:
        rows = await self._api.call(
            "delivery.carrier", "hub_branches", city_ref=city_ref, query=query
        )
        return [Branch.model_validate(row) for row in rows]

    async def delivery_price(
        self, items: Sequence[tuple[str, int]], city_ref: str, branch_ref: str | None
    ) -> DeliveryPrice:
        lines = [{"sku": sku, "quantity": quantity} for sku, quantity in items]
        answer = await self._api.call(
            "delivery.carrier",
            "hub_delivery_price",
            request={"city_ref": city_ref, "branch_ref": branch_ref, "lines": lines},
        )
        return DeliveryPrice.model_validate(answer)

    async def place_order(self, proposal: Proposal) -> PlacedOrder:
        if proposal.branch is None:
            raise Refused("Odoo needs the branch where the parcel goes")
        answer = await self._api.call(
            "sale.order",
            "hub_create_quotation",
            proposal={
                "id": str(proposal.id),
                "conversation": str(proposal.conversation_id),
                "customer": {
                    "first_name": proposal.first_name,
                    "last_name": proposal.last_name,
                    "phone": proposal.phone,
                },
                "delivery": {"branch_ref": proposal.branch.ref},
                "payment": proposal.payment,
                "lines": [
                    line.model_dump(mode="json", include={"sku", "quantity", "price"})
                    for line in proposal.lines
                ],
            },
        )
        return PlacedOrder.model_validate(answer)

    async def order_status(self, number: str, phone: str) -> OrderStatus | None:
        answer = await self._api.call("sale.order", "hub_order_status", number=number, phone=phone)
        return OrderStatus.model_validate(answer) if answer else None

    async def mirror(
        self,
        conversation: Conversation,
        messages: Sequence[Message],
        reply_until: datetime | None,
    ) -> None:
        about: dict[str, Any] = {
            "id": str(conversation.id),
            "channel": conversation.channel,
            "customer_name": (conversation.customer_name or "")[:120] or None,
            "customer_phone": conversation.customer_phone,
            "state": conversation.handler,
            "revision": conversation.revision,
            "reply_until": _moment(reply_until),
        }
        if conversation.handler is Handler.WAITING:
            about["handoff"] = {
                "reason": conversation.handoff_reason,
                "summary": conversation.handoff_summary,
                "at": _moment(conversation.handoff_at),
            }
        await self._api.call(
            "assistant.conversation",
            "hub_sync",
            update={
                "conversation": about,
                "messages": [
                    {
                        "id": str(message.id),
                        "author": message.author,
                        "text": message.text,
                        "at": _moment(message.created_at),
                        "delivery": message.delivery,
                        "error": (message.error or "")[:200] or None,
                    }
                    for message in messages
                ],
            },
        )


class OdooExchange:
    """What marketplaces and 1C need from Odoo."""

    def __init__(self, api: OdooApi) -> None:
        self._api = api

    async def import_marketplace_order(self, order: MarketplaceOrder) -> StoredOrder:
        answer = await self._api.call(
            "sale.order",
            "hub_import_marketplace_order",
            order={
                "marketplace": order.marketplace,
                "id": order.id,
                "customer": {
                    "first_name": order.first_name,
                    "last_name": order.last_name,
                    "phone": order.phone,
                },
                "delivery": {
                    "branch_ref": order.branch_ref or None,
                    "text": order.delivery_text,
                    "cash_on_delivery": order.cash_on_delivery,
                    "payment": order.payment_text,
                },
                "lines": [line.model_dump(mode="json") for line in order.lines],
                "total": f"{order.total:.2f}",
                "comment": order.comment,
            },
        )
        return StoredOrder(
            number=answer["order"], needs_person=answer["state"] in {"draft", "sent"}
        )

    async def cancel_marketplace_order(
        self, marketplace: Marketplace, order_id: str
    ) -> StoredOrder | None:
        answer = await self._api.call(
            "sale.order", "hub_cancel_marketplace_order", marketplace=marketplace, ref=order_id
        )
        if answer["order"] is None:
            return None
        return StoredOrder(number=answer["order"], needs_person=answer["state"] != "cancel")

    async def changed_listings(self, marketplace: Marketplace) -> list[Listing]:
        rows = await self._api.call(
            "marketplace.listing", "hub_listings_changed", marketplace=marketplace
        )
        return [Listing.model_validate(row) for row in rows]

    async def report_listings(self, outcomes: Sequence[ListingOutcome]) -> None:
        rows = [
            {"id": outcome.listing.id, "problem": outcome.problem[:300]}
            if outcome.problem
            else outcome.listing.model_dump(mode="json", include={"id", "price", "quantity"})
            for outcome in outcomes
        ]
        await self._api.call("marketplace.listing", "hub_listings_sent", rows=rows)

    async def import_products(self, session: str, rows: list[dict[str, Any]]) -> list[str]:
        return await self._import("hub_import_products", session, rows)

    async def import_offers(self, session: str, rows: list[dict[str, Any]]) -> list[str]:
        return await self._import("hub_import_offers", session, rows)

    async def _import(self, method: str, session: str, rows: list[dict[str, Any]]) -> list[str]:
        answer = await self._api.call("onec.import", method, session=session, rows=rows)
        return [str(problem) for problem in answer["problems"]]

    async def orders_for_1c(self) -> list[dict[str, Any]]:
        documents: list[dict[str, Any]] = await self._api.call("sale.order", "hub_onec_orders")
        return documents

    async def orders_taken_by_1c(self, session: str, ids: list[int]) -> None:
        # Not "ids": Odoo keeps this name for the records that a method is called on.
        await self._api.call("sale.order", "hub_onec_orders_taken", session=session, order_ids=ids)


def _a_little_before(moment: str) -> str:
    return f"{datetime.fromisoformat(moment) - _LOOK_BACK:%Y-%m-%d %H:%M:%S}"


def _moment(value: datetime | None) -> str | None:
    """A time as Odoo keeps it: UTC without a zone."""
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S") if value else None
