"""What the website shows: the copy of the catalogue with live prices. Odoo itself stays hidden."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby

from commerce_hub.contracts import Article, Card, Offer
from commerce_hub.errors import Unavailable
from commerce_hub.ports import BackOffice
from commerce_hub.store.database import Database

log = logging.getLogger(__name__)
_FRESH_SECONDS = 60
# While the back office is down, prices of a quarter of an hour ago are better than an empty shop.
# An order never uses them: it asks for live ones.
_USABLE_SECONDS = 900


@dataclass(frozen=True, slots=True)
class Variant:
    sku: str
    name: str
    attributes: dict[str, str]
    price: Decimal
    currency: str
    available: int | None


@dataclass(frozen=True, slots=True)
class Product:
    id: str
    name: str
    category: str
    description: str
    variants: tuple[Variant, ...]


class Storefront:
    def __init__(self, database: Database, office: BackOffice, clock: Callable[[], float]) -> None:
        self._database = database
        self._office = office
        self._clock = clock
        self._offers: dict[str, Offer] = {}
        self._read_at = float("-inf")
        self._one_at_a_time = asyncio.Lock()

    async def products(self) -> list[Product]:
        async with self._database.transaction() as tx:
            cards = await tx.catalogue.all_active()
        offers = await self._live_offers([card.sku for card in cards])
        groups = {
            group: list(found)
            for group, found in groupby(sorted(cards, key=lambda c: c.group), lambda c: c.group)
        }
        products = [product for found in groups.values() if (product := _product(found, offers))]
        return sorted(products, key=lambda product: (product.category, product.name))

    async def product(self, group: str) -> Product | None:
        return next((product for product in await self.products() if product.id == group), None)

    async def articles(self) -> list[Article]:
        async with self._database.transaction() as tx:
            return await tx.knowledge.articles()

    async def _live_offers(self, skus: list[str]) -> dict[str, Offer]:
        async with self._one_at_a_time:  # a hundred visitors at once make one request
            age = self._clock() - self._read_at
            if age < _FRESH_SECONDS:
                return self._offers
            try:
                offers = await self._office.offers(skus) if skus else []
            except Unavailable as error:
                if age > _USABLE_SECONDS:
                    raise
                log.warning("showing prices of %.0f seconds ago: %s", age, error)
                return self._offers
            self._offers = {offer.sku: offer for offer in offers}
            self._read_at = self._clock()
            return self._offers


def _product(cards: list[Card], offers: dict[str, Offer]) -> Product | None:
    """None when nothing of it is sold at the moment."""
    variants = tuple(
        Variant(
            sku=card.sku,
            name=offer.name,
            attributes=card.attributes,
            price=offer.price,
            currency=offer.currency,
            available=offer.available,
        )
        for card in cards
        if (offer := offers.get(card.sku))
    )
    if not variants:
        return None
    first = cards[0]
    return Product(first.group, first.name, first.category, first.description, variants)
