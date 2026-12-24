"""The evals play against a copy of the shop in memory. Here it is compared with the real Odoo."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest

from commerce_hub.adapters.backoffice.odoo import Odoo, OdooApi
from evals.office import DemoShop
from tests.stack.conftest import ROOT

pytestmark = pytest.mark.stack


@pytest.fixture
async def odoo(settings: dict[str, str]) -> AsyncIterator[Odoo]:
    async with httpx.AsyncClient(timeout=60) as client:
        url = f"http://127.0.0.1:{settings['ODOO_PORT']}"
        yield Odoo(OdooApi(client, url, "odoo", settings["ODOO_API_KEY"]))


@pytest.fixture
def copy() -> DemoShop:
    return DemoShop(ROOT, lambda: datetime.now(tz=UTC))


async def test_the_catalogue_is_the_same(odoo: Odoo, copy: DemoShop) -> None:
    real = {card.sku: card for card in (await odoo.changed_cards(None, None)).rows}
    copied = {card.sku: card for card in (await copy.changed_cards(None, None)).rows}
    for sku, card in copied.items():
        assert real[sku].model_copy(update={"group": card.group}) == card
    groups = {sku: card.group for sku, card in copied.items()}
    together = {(a, b) for a in groups for b in groups if groups[a] == groups[b]}
    assert together == {(a, b) for a in groups for b in groups if real[a].group == real[b].group}


async def test_names_and_prices_are_the_same(odoo: Odoo, copy: DemoShop) -> None:
    skus = sorted(card.sku for card in (await copy.changed_cards(None, None)).rows)
    real = {
        offer.sku: (offer.name, offer.price, offer.currency) for offer in await odoo.offers(skus)
    }
    assert real == {o.sku: (o.name, o.price, o.currency) for o in await copy.offers(skus)}


@pytest.mark.parametrize(
    "query", ["Львів", "м. Київ", "львов", "Іванівка", "Іван", "с. Іванівка", "Кам", "Нема"]
)
async def test_cities_are_the_same(odoo: Odoo, copy: DemoShop, query: str) -> None:
    def names(cities: object) -> list[tuple[str, str]]:
        return [(city.name, city.area) for city in cities]  # type: ignore[attr-defined]

    assert names(await odoo.cities(query)) == names(await copy.cities(query))


@pytest.mark.parametrize(
    "query", ["", "5", "відділення 5", "поштомат", "поштомат 20003", "Сагайдачного", "вулиця Немає"]
)
@pytest.mark.parametrize("city", ["Львів", "Київ", "Полтава"])
async def test_branches_are_the_same(odoo: Odoo, copy: DemoShop, city: str, query: str) -> None:
    real_city = (await odoo.cities(city))[0]
    copied_city = (await copy.cities(city))[0]
    real = [
        (b.number, b.name, b.kind, b.max_weight) for b in await odoo.branches(real_city.ref, query)
    ]
    assert real == [
        (b.number, b.name, b.kind, b.max_weight)
        for b in await copy.branches(copied_city.ref, query)
    ]


@pytest.mark.parametrize(
    "items",
    [
        [("LAMP-HEAD", 1)],
        [("GAS-230", 6)],
        [("TENT-K2-GRN", 1)],
        [("COOK-SET-2", 2), ("SEAT-FOAM", 1)],
        [("MAT-FOAM-10", 30)],
    ],
)
@pytest.mark.parametrize("city", ["Львів", "Київ"])
async def test_delivery_costs_the_same(
    odoo: Odoo, copy: DemoShop, city: str, items: list[tuple[str, int]]
) -> None:
    prices = []
    for shop in (odoo, copy):
        town = (await shop.cities(city))[0]
        branch = (await shop.branches(town.ref, "5"))[0]
        prices.append(await shop.delivery_price(items, town.ref, branch.ref))
    real, copied = prices
    assert (real.available, real.price, real.paid_by_shop) == (
        copied.available,
        copied.price,
        copied.paid_by_shop,
    )


async def test_a_locker_refuses_the_same_parcel(odoo: Odoo, copy: DemoShop) -> None:
    for shop in (odoo, copy):
        town = (await shop.cities("Львів"))[0]
        locker = (await shop.branches(town.ref, "поштомат"))[0]
        price = await shop.delivery_price([("TENT-K2-GRN", 20)], town.ref, locker.ref)
        assert not price.available
        assert "20" in (price.reason or "")
