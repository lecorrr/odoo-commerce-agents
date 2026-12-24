"""The shop on KeyCRM: `make demo-keycrm`, then `make test-keycrm`. The other tests need Odoo."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.stack.conftest import Stack, until

pytestmark = [pytest.mark.stack, pytest.mark.keycrm]
A_ROUND_OF_THE_COPY = 90  # seconds; the articles are read once a minute


@pytest.fixture(scope="module", autouse=True)
async def on_keycrm(stack: Stack) -> AsyncIterator[None]:
    if (await stack.world())["keycrm"] is None:
        pytest.fail("this shop is on Odoo: run make demo-keycrm")
    before = await stack.failures()
    yield
    assert await stack.failures() == before


async def test_the_website_shows_what_keycrm_and_the_files_have(stack: Stack) -> None:
    async def shelves() -> set[str] | None:
        products = (await stack.hub.get("/shop/products")).raise_for_status().json()
        found = {product["category"] for product in products}
        return found if "Намети" in found and "" not in found else None

    async def articles() -> list[str] | None:
        """Those that Odoo had have other ids."""
        found = [a["id"] for a in (await stack.hub.get("/shop/articles")).raise_for_status().json()]
        return found if "delivery" in found and not any(i.isdecimal() for i in found) else None

    await until(shelves, "the categories of KeyCRM", A_ROUND_OF_THE_COPY)
    await until(articles, "the articles of knowledge/", A_ROUND_OF_THE_COPY)


async def test_from_a_question_to_an_order_and_a_call(stack: Stack) -> None:
    customer = stack.customer("telegram")
    await customer.writes("Є двомісний намет?")
    assert "4 200 грн" in await customer.hears("TENT-K2")
    await customer.writes(
        f"Беру TENT-K2-GRN. Олена Коваленко, {customer.phone}, Львів, відділення 5, "
        "оплата при отриманні"
    )
    offer = await customer.hears("Перевірте, будь ласка, замовлення")
    assert "Куди: Львів, відділення 5" in offer
    await customer.presses("Підтвердити")
    await customer.hears("записано")
    assert [order["grand_total"] for order in await theirs(stack, "orders", customer.phone)] == [
        4200
    ]

    await customer.writes("Покличте людину")
    await customer.hears("зателефонує")

    async def card() -> dict[str, Any] | None:
        return next(iter(await theirs(stack, "cards", customer.phone)), None)

    found = await until(card, "a card for the manager")
    assert "Є двомісний намет?" in found["manager_comment"]


async def theirs(stack: Stack, what: str, phone: str) -> list[dict[str, Any]]:
    """The orders or the cards of this customer in KeyCRM."""
    rows = (await stack.world())["keycrm"][what]
    return [row for row in rows if (row.get("buyer") or row["contact"])["phone"] == phone]
