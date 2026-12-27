"""What the assistant can do: look things up, show an order to confirm, call a person.

Everything a model passes in is checked here as if a stranger had sent it. Prices and stock come
from the back office at the moment of the question. Nothing here changes the shop's data: an order
begins only when the customer presses the button under what `propose_order` shows them.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError

from commerce_hub.contracts import (
    Branch,
    Card,
    City,
    HandoffReason,
    Offer,
    OrderLine,
    Proposal,
)
from commerce_hub.core import letters, phone
from commerce_hub.core.guard import Evidence
from commerce_hub.core.links import linked_groups, product_link
from commerce_hub.core.toolbox import (
    TOOLS,
    TOOLS_WITHOUT_BRANCHES,
    Arguments,
    CalculateGoods,
    CalculateOrder,
    CheckOrder,
    FindBranch,
    GetProduct,
    HandOff,
    Item,
    Purchase,
    PurchaseToAddress,
    PurchaseToBranch,
    SearchKnowledge,
    SearchProducts,
    description,
    schema,
)
from commerce_hub.errors import Refused, Unavailable
from commerce_hub.ports import BackOffice, Courier, ToolCall, ToolResult, ToolSpec
from commerce_hub.services.search import Search

log = logging.getLogger(__name__)
# What one search brings to the model. The evals measure the search at these depths.
PRODUCTS_SHOWN = 5
SECTIONS_SHOWN = 6
_VARIANTS = 8
_ABOVE_MAX_PRICE = 3
_LINKED = 5
_BRANCHES = 8
_LONGEST_DESCRIPTION = 1500
_SECOND_TRY_AFTER = 1.0

_STATES = {
    "checking": "перевіряє менеджер",
    "packing": "збираємо посилку",
    "created": "посилку зібрано, їде до перевізника",
    "in_transit": "у дорозі",
    "arrived": "чекає у відділенні",
    "received": "отримано",
    "refused": "не забрали, повертається до магазину",
    "handed_over": "видано клієнтові або іншому перевізникові",
    "cancelled": "скасовано",
}


@dataclass(frozen=True, slots=True)
class HandOver:
    reason: HandoffReason
    summary: str


class Correction(Exception):
    """What was wrong with a call, in words that help the model to repair it."""


@dataclass(slots=True)
class Desktop:
    """What one answer has found so far. Refs from an earlier answer are not known any more."""

    conversation_id: UUID
    phones: frozenset[str]  # those the customer wrote in this conversation
    evidence: Evidence
    outcome: Proposal | HandOver | None = None
    branches: dict[str, tuple[City, Branch]] = field(default_factory=dict)


class Tools:
    def __init__(
        self, office: BackOffice, courier: Courier | None, search: Search, product_page: str = ""
    ) -> None:
        self._office = office
        self._courier = courier
        self._search = search
        self._product_page = product_page
        self._arguments = TOOLS if courier else TOOLS_WITHOUT_BRANCHES
        self._run: dict[str, Callable[[Any, Desktop], Awaitable[Any]]] = {
            "search_products": self._search_products,
            "get_product": self._get_product,
            "search_knowledge": self._search_knowledge,
            "calculate_order": self._calculate,
            "find_branch": self._find_branch,
            "order_status": self._order_status,
            "propose_order": self._propose,
            "handoff_to_operator": self._hand_over,
        }
        self.specs: tuple[ToolSpec, ...] = tuple(
            ToolSpec(name, description(tool), schema(tool))
            for name, tool in self._arguments.items()
        )

    async def linked(self, texts: Iterable[str]) -> list[str]:
        """The products that a conversation links to, those of the last links first.

        Customers paste the address of a page, and our own earlier answers carry them. What the
        tools returned for those answers is not kept, so without this «беру його» would need a
        second search.
        """
        found = [group for text in texts for group in linked_groups(self._product_page, text)]
        last = list(dict.fromkeys(reversed(found)))[:_LINKED]
        return [self._described(group) for group in await self._search.groups(last)] if last else []

    def _described(self, variants: Sequence[Card]) -> str:
        link = product_link(self._product_page, variants[0].group)
        codes = ", ".join(_code(card, variants) for card in variants[:_VARIANTS])
        word = "артикул" if len(variants) == 1 else "артикули"
        return f"{link} це {variants[0].name}, {word} {codes}"

    async def run(self, call: ToolCall, desktop: Desktop) -> ToolResult:
        try:
            arguments = self._check(call)
            result = await _patiently(lambda: self._run[call.name](arguments, desktop))
        except Correction as problem:
            return ToolResult(call.id, str(problem), is_error=True)
        except Refused as error:
            log.info("%s was refused: %s", call.name, error)
            return ToolResult(call.id, f"Магазин відхилив запит: {error}", is_error=True)
        except Unavailable as error:
            log.warning("%s is not available: %s", call.name, error)
            return ToolResult(
                call.id,
                "Система магазину зараз не відповідає, перевірити неможливо. Скажи це клієнтові "
                "прямо й запропонуй зачекати кілька хвилин або менеджера.",
                is_error=True,
            )
        desktop.evidence.add_tool_result(result)
        return ToolResult(call.id, json.dumps(result, ensure_ascii=False))

    def _check(self, call: ToolCall) -> Arguments:
        tool = self._arguments.get(call.name)
        if tool is None:
            raise Correction(f"Інструмента {call.name} немає.")
        if call.arguments is None:
            raise Correction("Аргументи не є правильним JSON.")
        try:
            return tool.model_validate(call.arguments)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in error.errors()
            )
            raise Correction(f"Аргументи не підходять: {problems}") from error

    async def _search_products(self, wanted: SearchProducts, _: Desktop) -> Any:
        groups = await self._search.products(wanted.query, PRODUCTS_SHOWN * 2)
        offers = await self._offers([card.sku for group in groups for card in group])
        ceiling = None if wanted.max_price is None else Decimal(str(wanted.max_price))
        found: list[list[Card]] = []
        above: list[Offer] = []
        for group in groups:
            sold = [offers[card.sku] for card in group if card.sku in offers]
            above += [offer for offer in sold if ceiling is not None and offer.price > ceiling]
            too_dear = {offer.sku for offer in above}
            shown = [card for card in group if card.sku in offers and card.sku not in too_dear]
            if shown:
                found.append(shown)
        result: dict[str, Any] = {
            "products": [
                {
                    "category": cards[0].category,
                    "about": _short(cards[0].description, 300),
                    "variants": [_variant(card, offers) for card in cards[:_VARIANTS]],
                    **self._link(cards[0]),
                }
                for cards in found[:PRODUCTS_SHOWN]
            ]
        }
        if rest := found[PRODUCTS_SHOWN:]:
            # The cheapest of its kind may be here, and the customer may ask for just that.
            cheapest = [
                min((offers[card.sku] for card in cards), key=lambda offer: offer.price)
                for cards in rest
            ]
            result["also_found"] = [
                {**_named(offer), "stock": _stock(offer.available)} for offer in cheapest
            ]
        if above:
            # What fits best may cost a little more, and the customer should decide about that.
            result["above_max_price"] = [_named(offer) for offer in above[:_ABOVE_MAX_PRICE]]
        elif not found:
            result["note"] = "Нічого не знайдено. Спробуй інші слова."
        return result

    async def _get_product(self, wanted: GetProduct, _: Desktop) -> Any:
        cards = await self._search.variants(wanted.sku)
        offers = await self._offers([card.sku for card in cards])
        known = [card for card in cards if card.sku in offers]
        if not known:
            raise Correction(
                f"Товару з артикулом {wanted.sku} немає. Знайди через search_products."
            )
        return {
            "category": known[0].category,
            "description": _short(known[0].description, _LONGEST_DESCRIPTION),
            "variants": [_variant(card, offers) for card in known[:_VARIANTS]],
            **self._link(known[0]),
        }

    def _link(self, card: Card) -> dict[str, str]:
        page = product_link(self._product_page, card.group)
        return {"link": page} if page else {}

    async def _search_knowledge(self, wanted: SearchKnowledge, _: Desktop) -> Any:
        sections = await self._search.articles(wanted.question, SECTIONS_SHOWN)
        if not sections:
            return {"articles": [], "note": "У статтях магазину відповіді немає."}
        return {
            "articles": [
                {"title": section.title, "heading": section.heading, "text": section.text}
                for section in sections
            ]
        }

    async def _calculate(self, order: CalculateGoods, _: Desktop) -> Any:
        lines = await self._lines(order.items)
        total = sum((line.total for line in lines), Decimal(0))
        result: dict[str, Any] = {
            "lines": [
                {
                    "sku": line.sku,
                    "name": line.name,
                    "quantity": line.quantity,
                    "price": _money(line.price),
                    "total": _money(line.total),
                }
                for line in lines
            ],
            "goods_total": _money(total),
        }
        if isinstance(order, CalculateOrder) and self._courier and order.city_ref:
            quote = await self._courier.delivery_price(
                [(line.sku, line.quantity) for line in lines],
                order.city_ref,
                order.branch_ref or None,
            )
            if order.branch_ref and quote.available:
                result["note"] = (
                    "Якщо отримувач, телефон і оплата вже відомі, не відповідай сам: "
                    "виклич propose_order, він покаже клієнтові й суму."
                )
            result["delivery"] = {
                "possible": quote.available,
                "reason": quote.reason,
                "price": _money(quote.price) if quote.price is not None else None,
                "paid_by_shop": quote.paid_by_shop,
                "arrives_on": quote.arrives_on.isoformat() if quote.arrives_on else None,
            }
            price = Decimal(0) if quote.paid_by_shop else quote.price
            if quote.available and price is not None:
                result["total_with_delivery"] = _money(total + price)
        else:
            result["note"] = (
                "Доставки тут немає. Питають і про неї, а міста ще не назвали: "
                "умови є у статтях, виклич search_knowledge."
            )
        return result

    async def _find_branch(self, wanted: FindBranch, desktop: Desktop) -> Any:
        if self._courier is None:
            raise Correction("Довідника відділень немає.")
        cities = await self._courier.cities(wanted.city)
        if not cities:
            return {
                "cities": [],
                "note": "Такого міста немає. Спробуй його українську назву або перепитай.",
            }
        same_name = [c for c in cities if c.name.casefold() == wanted.city.casefold()]
        if len(same_name or cities) > 1:
            shown = (same_name or cities)[:_BRANCHES]
            return {
                "cities": [{"ref": c.ref, "name": c.name, "area": c.area} for c in shown],
                "note": "Таких міст кілька. Спитай область.",
            }
        city = (same_name or cities)[0]
        branches = (await self._courier.branches(city.ref, wanted.branch))[:_BRANCHES]
        desktop.branches.update({branch.ref: (city, branch) for branch in branches})
        return {
            "city": {"ref": city.ref, "name": city.name, "area": city.area},
            "branches": [
                {"ref": b.ref, "name": b.name, "max_weight_kg": b.max_weight} for b in branches
            ],
        }

    async def _order_status(self, wanted: CheckOrder, desktop: Desktop) -> Any:
        number = _phone(wanted.phone, desktop)
        # On a Ukrainian keyboard the S of «S00042» comes out as the Cyrillic С.
        order_number = wanted.number.strip().upper().replace("С", "S")
        order = await self._office.order_status(order_number, number)
        if order is None:
            return {"found": False, "note": "Замовлення з таким номером і телефоном немає."}
        desktop.evidence.order_seen = True
        parcel = order.parcel
        return {
            "found": True,
            "number": order.number,
            "state": _STATES.get(order.state, order.state),
            "total": _money(order.total),
            "parcel": {
                "number": parcel.number,
                "status": parcel.status or _STATES.get(parcel.state, parcel.state),
                "where": ", ".join(filter(None, (parcel.city, parcel.branch))),
                "free_until": parcel.free_until.isoformat() if parcel.free_until else None,
            }
            if parcel
            else None,
        }

    async def _propose(self, order: Purchase, desktop: Desktop) -> Any:
        number = _phone(order.phone, desktop)
        lines = await self._lines(order.items)
        proposal = Proposal(
            id=uuid4(),
            conversation_id=desktop.conversation_id,
            lines=tuple(lines),
            first_name=order.first_name,
            last_name=order.last_name,
            phone=number,
            payment=order.payment,
            address=order.address if isinstance(order, PurchaseToAddress) else "",
        )
        if isinstance(order, PurchaseToBranch):
            proposal = await self._with_branch(proposal, order.branch_ref, desktop)
        desktop.outcome = proposal
        return {"shown": True}

    async def _with_branch(self, proposal: Proposal, ref: str, desktop: Desktop) -> Proposal:
        if self._courier is None or ref not in desktop.branches:
            raise Correction("Спершу знайди відділення через find_branch і візьми ref звідти.")
        city, branch = desktop.branches[ref]
        items = [(line.sku, line.quantity) for line in proposal.lines]
        try:
            quote = await self._courier.delivery_price(items, city.ref, branch.ref)
        except Unavailable as error:
            # The courier sets the price anyway, so an order does not have to wait for a forecast.
            log.warning("a proposal without the price of its delivery: %s", error)
            return proposal.model_copy(update={"city": city, "branch": branch})
        if not quote.available:
            raise Correction(f"Туди відправити неможливо: {quote.reason}. Запропонуй інше місце.")
        return proposal.model_copy(
            update={
                "city": city,
                "branch": branch,
                "delivery_price": quote.price,
                "delivery_paid_by_shop": quote.paid_by_shop,
            }
        )

    async def _hand_over(self, wanted: HandOff, desktop: Desktop) -> Any:
        desktop.outcome = HandOver(HandoffReason(wanted.reason), wanted.summary)
        return {"done": True}

    async def _lines(self, items: Sequence[Item]) -> list[OrderLine]:
        """The items with live names and prices. One product asked for twice becomes one line."""
        wanted: dict[str, int] = {}
        for item in items:
            wanted[item.sku] = wanted.get(item.sku, 0) + item.quantity
        offers = await self._offers(list(wanted))
        problems = []
        for sku, quantity in wanted.items():
            offer = offers.get(sku)
            if offer is None:
                problems.append(
                    f"артикула {sku} немає: знайди товар через search_products і виклич знову"
                )
            elif offer.available is not None and offer.available < quantity:
                others = await self._other_variants(sku)
                problems.append(f"{offer.name}: є лише {offer.available} шт{others}")
            elif quantity > 99:
                problems.append(f"{offer.name}: більше 99 шт оформлює менеджер")
        if problems:
            raise Correction("Так замовити не можна: " + "; ".join(problems))
        return [
            OrderLine(
                sku=sku,
                name=offers[sku].name,
                quantity=quantity,
                price=offers[sku].price,
            )
            for sku, quantity in wanted.items()
        ]

    async def _other_variants(self, sku: str) -> str:
        """The other colours and sizes in stock, for the model to name them without a search."""
        cards = await self._search.variants(sku)
        offers = await self._offers([card.sku for card in cards[1:]])
        in_stock = [
            f"{_code(card, cards)}: {_stock(offers[card.sku].available)}"
            for card in cards[1:]
            if card.sku in offers and offers[card.sku].available != 0
        ]
        return f", крім нього {'; '.join(in_stock[:_VARIANTS])}" if in_stock else ""

    async def _offers(self, skus: Sequence[str]) -> dict[str, Offer]:
        if not skus:
            return {}
        return {offer.sku: offer for offer in await self._office.offers(skus)}


async def _patiently[Result](ask: Callable[[], Awaitable[Result]]) -> Result:
    """One more try after a moment: a restart of the back office should not cost a customer."""
    try:
        return await ask()
    except Unavailable:
        await asyncio.sleep(_SECOND_TRY_AFTER)
        return await ask()


def _phone(text: str, desktop: Desktop) -> str:
    """Only a number that the customer wrote. It opens their orders, and couriers call it."""
    number = phone.parse(text)
    if number is None:
        raise Correction("Це не схоже на український номер телефону. Перепитай клієнта.")
    if number not in desktop.phones:
        raise Correction("Цього телефону клієнт у розмові не називав. Спитай його номер.")
    return number


def _code(card: Card, variants: Sequence[Card]) -> str:
    """With what tells this variant from the others."""
    differs = [
        value
        for name, value in card.attributes.items()
        if any(other.attributes.get(name) != value for other in variants)
    ]
    return f"{card.sku} ({', '.join(differs)})" if differs else card.sku


def _variant(card: Card, offers: dict[str, Offer]) -> dict[str, Any]:
    offer = offers[card.sku]
    return {**_named(offer), "stock": _stock(offer.available), "features": card.attributes}


def _named(offer: Offer) -> dict[str, str]:
    return {"sku": offer.sku, "name": offer.name, "price": _money(offer.price)}


def _stock(available: int | None) -> str:
    if available is None:
        return "є"
    return f"є, {available} шт" if available > 0 else "немає"


def _money(amount: Decimal) -> str:
    """As customers see it, because models copy what they read."""
    return letters.money(amount).replace("\u00a0", " ")


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"
