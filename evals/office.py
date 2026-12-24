"""The demo shop without Odoo, so that every trial meets the same prices and an empty order book.

It reads the files that also fill Odoo, and tests/stack compares its answers with those of Odoo.
"""

import re
import tomllib
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import groupby
from pathlib import Path

from commerce_hub.adapters.articles import ArticleFiles
from commerce_hub.contracts import (
    Article,
    Branch,
    Card,
    City,
    Conversation,
    DeliveryPrice,
    Message,
    Offer,
    OrderStatus,
    Page,
    Parcel,
    PlacedOrder,
    Proposal,
)
from sandbox.places import Branch as Place
from sandbox.places import City as Town
from sandbox.places import all_branches
from sandbox.shop import Variant, read_shop

_PRICES = ((2, 80), (10, 120), (30, 180), (1000, 400))  # up to so many kg, hryvnias
_SHOWN = 5


class DemoShop:
    name = "demo shop"

    def __init__(self, root: Path, now: Callable[[], datetime]) -> None:
        path = root / "demo" / "shop.toml"
        company = tomllib.loads(path.read_text(encoding="utf-8"))["company"]
        self._now = now
        self._free_from = Decimal(company["free_delivery_from"])
        self._sent_from = company["sent_from"]["city"]
        self._variants = {variant.sku: variant for variant in read_shop(path).variants}
        self._library = ArticleFiles(root / "knowledge")
        places = sorted(all_branches(), key=lambda place: place.city.ref)
        self._places = {
            ref: list(here) for ref, here in groupby(places, key=lambda place: place.city.ref)
        }
        self._towns = {place.city.ref: place.city for place in places}
        # Two orders that the dialogues ask about.
        self._orders = {
            ("S00101", "+380671112233"): OrderStatus(
                number="S00101",
                state="arrived",
                total=Decimal(4200),
                parcel=Parcel(
                    number="20450000000101",
                    state="arrived",
                    status="Прибув на відділення",
                    city="Львів",
                    branch="Відділення №5: вул. Сагайдачного, 66",
                    free_until=now().date() + timedelta(days=4),
                ),
            ),
            ("S00102", "+380501112233"): OrderStatus(
                number="S00102", state="packing", total=Decimal(2790)
            ),
        }
        self.placed: list[Proposal] = []

    # What the search index is built from

    async def changed_cards(self, since: str | None, after: str | None) -> Page[Card]:
        # Numbers, as in Odoo: they are in every link that the assistant reads and writes.
        products = list(dict.fromkeys(variant.product for variant in self._variants.values()))
        rows = tuple(_card(v, products.index(v.product) + 1) for v in self._variants.values())
        return Page[Card](rows=() if since else rows, as_of="now")

    async def changed_articles(self, since: str | None) -> Page[Article]:
        return await self._library.changed_articles(since)

    # What the assistant asks

    async def offers(self, skus: Sequence[str]) -> list[Offer]:
        known = [self._variants[sku] for sku in skus if sku in self._variants]
        return [
            Offer(sku=v.sku, name=v.name, price=v.price, currency="UAH", available=v.stock)
            for v in known
        ]

    async def cities(self, query: str) -> list[City]:
        wanted = re.sub(
            r"^(м|с|смт|місто|село|селище)[.\s]+", "", query.strip(), flags=re.IGNORECASE
        ).casefold()
        found = [town for town in self._towns.values() if town.name.casefold().startswith(wanted)]
        found.sort(
            key=lambda t: (t.name.casefold() != wanted, -len(self._places[t.ref]), t.name, t.region)
        )
        return [_city(town) for town in found[:_SHOWN]]

    async def branches(self, city_ref: str, query: str) -> list[Branch]:
        places = sorted(self._places.get(city_ref, []), key=lambda place: int(place.number))
        if re.search("поштомат", query, re.IGNORECASE):
            places = [place for place in places if place.is_locker]
        elif re.search("відділ", query, re.IGNORECASE):
            places = [place for place in places if not place.is_locker]
        if (number := re.search(r"\d+", query)) and (
            exact := [place for place in places if place.number == number[0]]
        ):
            return [_branch(place) for place in exact]
        words = [
            (word[:-2] if len(word) > 5 else word).casefold()
            for word in re.findall(r"[^\W\d_]{4,}", query)
            if not re.match("поштомат|відділ|нова|пошта|вулиц", word, re.IGNORECASE)
        ]
        found = [place for place in places if all(word in place.name.casefold() for word in words)]
        return [_branch(place) for place in found[:_SHOWN]]

    async def delivery_price(
        self, items: Sequence[tuple[str, int]], city_ref: str, branch_ref: str | None
    ) -> DeliveryPrice:
        weight = sum(self._variants[sku].weight * quantity for sku, quantity in items)
        value = sum((self._variants[sku].price * count for sku, count in items), Decimal(0))
        here = self._places.get(city_ref, [])
        place = next((place for place in here if place.ref == branch_ref), None)
        if not here:
            return DeliveryPrice(available=False, reason="Оберіть місто отримувача.")
        if place and place.limit_kg and weight > place.limit_kg:
            reason = f"Посилка важить {weight:g} кг, а сюди приймають до {place.limit_kg} кг."
            return DeliveryPrice(available=False, reason=reason)
        town = self._towns[city_ref]
        sent_from = next(town for town in self._towns.values() if town.name == self._sent_from)
        return DeliveryPrice(
            available=True,
            price=Decimal(next(price for limit, price in _PRICES if weight <= limit)),
            paid_by_shop=value >= self._free_from,
            arrives_on=self._now().date()
            + timedelta(days=1 if town.region == sent_from.region else 2),
        )

    async def order_status(self, number: str, phone: str) -> OrderStatus | None:
        return self._orders.get((number, phone))

    async def place_order(self, proposal: Proposal) -> PlacedOrder:
        self.placed.append(proposal)
        return PlacedOrder(order=f"S{200 + len(self.placed):05}", total=proposal.total)

    async def mirror(
        self,
        conversation: Conversation,
        messages: Sequence[Message],
        reply_until: datetime | None,
    ) -> None:
        """Nobody looks at these conversations but the graders, and they read the database."""


def _card(variant: Variant, group: int) -> Card:
    chosen = {variant.option: variant.value} if variant.option else {}
    return Card(
        sku=variant.sku,
        group=str(group),
        name=variant.product,
        category=variant.category,
        description=variant.description,
        attributes={**variant.features, **chosen},
    )


def _city(town: Town) -> City:
    return City(ref=town.ref, name=town.name, area=town.region, kind=town.kind)


def _branch(place: Place) -> Branch:
    return Branch(
        ref=place.ref,
        number=place.number,
        name=place.name,
        kind="locker" if place.is_locker else "branch",
        max_weight=place.limit_kg or None,
    )
