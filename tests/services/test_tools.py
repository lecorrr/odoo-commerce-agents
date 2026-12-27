"""What the model gets back from the shop, and what it hears when it asks for the wrong thing."""

import json
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from commerce_hub.contracts import Card, City, DeliveryPrice, Offer, Page
from commerce_hub.errors import Refused, Unavailable
from commerce_hub.ports import ModelReply, Stop, ToolCall, ToolResult
from tests.fakes import BRANCH, LVIV, tent
from tests.house import SHOP, House

TWO_TENTS = [{"sku": "TENT-2-GR", "quantity": 2}]


async def result(house: House, name: str, **arguments: Any) -> ToolResult:
    """Of one tool, called by a model that then says something harmless."""
    house.model.calls(name, **arguments)
    house.model.says("Добре.")
    await house.customer("Питання")
    await house.work("turn")
    return house.model.results[-1]


async def test_everything_about_a_product(house: House) -> None:
    found = json.loads((await result(house, "get_product", sku="TENT-2-OR")).content)
    assert found["description"].startswith("Двомісний намет")
    assert [(v["sku"], v["price"], v["stock"]) for v in found["variants"]] == [
        ("TENT-2-OR", "4 200 грн", "є, 1 шт"),
        ("TENT-2-GR", "4 200 грн", "є, 5 шт"),
    ]
    missing = await result(house, "get_product", sku="TENT-9")
    assert missing.is_error
    assert "search_products" in missing.content


@pytest.mark.parametrize(
    ("page", "link"),
    [("https://shop.example/p/{id}?from=chat", "https://shop.example/p/1?from=chat"), ("", None)],
)
async def test_customers_get_links_to_products(house: House, page: str, link: str | None) -> None:
    house.build(rules={"shop": replace(SHOP, product_page=page)})
    shown = json.loads((await result(house, "get_product", sku="TENT-2-OR")).content)
    found = json.loads(
        (await result(house, "search_products", query="намет", max_price=None)).content
    )
    assert shown.get("link") == link
    assert found["products"][0].get("link") == link


async def test_the_search_names_what_is_above_the_highest_price(house: House) -> None:
    found = json.loads(
        (await result(house, "search_products", query="намет Край", max_price=5000)).content
    )
    assert "TENT-4" not in [v["sku"] for p in found["products"] for v in p["variants"]]
    assert found["above_max_price"] == [
        {"sku": "TENT-4", "name": "Намет «Край 4»", "price": "7 900 грн"}
    ]
    nothing = json.loads(
        (await result(house, "search_products", query="намет Край", max_price=100)).content
    )
    assert nothing["products"] == []
    assert len(nothing["above_max_price"]) == 3
    everything = json.loads(
        (await result(house, "search_products", query="намет Край", max_price=None)).content
    )
    assert "above_max_price" not in everything


async def test_the_search_names_what_it_does_not_describe(house: House) -> None:
    rocks = [
        tent(f"ROCK-{number}-{size}", "синій", group=str(number), name=f"Намет «Скеля {number}»")
        for number in range(10, 16)
        for size in ("L", "S")
    ]
    for card in rocks:
        price = Decimal(5200 if card.sku.endswith("L") else 4900)
        house.office.offered[card.sku] = Offer(sku=card.sku, name=card.name, price=price)
    house.office.pages = [Page[Card](rows=tuple(rocks), as_of="later still")]
    await house.everything_is_due()
    assert await house.hub.queue.run_next(frozenset({"index_products"}))

    answer = await result(house, "search_products", query="намет", max_price=None)
    found = json.loads(answer.content)
    described = {product["variants"][0]["name"] for product in found["products"]}
    named = {offer["name"]: (offer["price"], offer["stock"]) for offer in found["also_found"]}
    assert (len(described), len(described | named.keys())) == (5, 9)  # the whole shop
    assert {named[name] for name in named if "Скеля" in name} == {("4 900 грн", "є")}


async def test_a_sum_is_counted_by_code(house: House) -> None:
    items = [*TWO_TENTS, {"sku": "GAS-230", "quantity": 3}]
    answer = await result(house, "calculate_order", items=items, city_ref=None, branch_ref=None)
    order = json.loads(answer.content)
    assert [line["total"] for line in order["lines"]] == ["8 400 грн", "448,50 грн"]
    assert order["goods_total"] == "8 848,50 грн"
    assert "delivery" not in order
    assert "search_knowledge" in order["note"]


async def test_a_sum_with_delivery(house: House) -> None:
    where = {"city_ref": LVIV.ref, "branch_ref": BRANCH.ref}
    answer = await result(house, "calculate_order", items=TWO_TENTS, **where)
    order = json.loads(answer.content)
    assert order["delivery"] == {
        "possible": True,
        "reason": None,
        "price": "95 грн",
        "paid_by_shop": False,
        "arrives_on": "2026-12-27",
    }
    assert order["total_with_delivery"] == "8 495 грн"
    assert "propose_order" in order["note"]


async def test_only_an_order_that_can_leave_is_worth_showing(house: House) -> None:
    where = {"city_ref": LVIV.ref, "branch_ref": BRANCH.ref}
    house.office.quote = DeliveryPrice(available=False, reason="посилка заважка для поштомата")
    for place in (where, where | {"branch_ref": None}):
        answer = await result(house, "calculate_order", items=TWO_TENTS, **place)
        assert "note" not in json.loads(answer.content), place


@pytest.mark.parametrize(
    ("quote", "total"),
    [
        (DeliveryPrice(available=True, price=Decimal(95), paid_by_shop=True), "8 400 грн"),
        (DeliveryPrice(available=True, price=None, paid_by_shop=True), "8 400 грн"),
        (DeliveryPrice(available=True, price=None, paid_by_shop=False), None),
        (DeliveryPrice(available=False, reason="посилка заважка для поштомата"), None),
    ],
)
async def test_the_whole_sum_holds_what_the_customer_pays(
    house: House, quote: DeliveryPrice, total: str | None
) -> None:
    house.office.quote = quote
    where = {"city_ref": LVIV.ref, "branch_ref": BRANCH.ref}
    answer = await result(house, "calculate_order", items=TWO_TENTS, **where)
    order = json.loads(answer.content)
    assert order["delivery"]["reason"] == quote.reason
    assert order.get("total_with_delivery") == total


async def test_cities_with_one_name_are_told_apart(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def cities(query: str) -> list[City]:
        return [
            City(ref="a", name="Миколаїв", area="Миколаївська"),
            City(ref="b", name="Миколаїв", area="Львівська"),
            City(ref="c", name="Миколаївка", area="Донецька"),
        ]

    monkeypatch.setattr(house.office, "cities", cities)
    found = json.loads((await result(house, "find_branch", city="Миколаїв", branch="1")).content)
    assert [city["area"] for city in found["cities"]] == ["Миколаївська", "Львівська"]
    assert "Спитай область" in found["note"]


async def test_a_city_in_russian_is_asked_for_in_ukrainian(house: House) -> None:
    found = json.loads((await result(house, "find_branch", city="Харьков", branch="")).content)
    assert found["cities"] == []
    assert "українську назву" in found["note"]


@pytest.mark.parametrize(
    ("items", "problem"),
    [
        ([{"sku": "TENT-9", "quantity": 1}], "артикула TENT-9 немає"),
        (
            [{"sku": "TENT-2-GR", "quantity": 6}],
            "Намет «Край 2»: є лише 5 шт, крім нього TENT-2-OR (помаранчевий): є, 1 шт",
        ),
        ([{"sku": "TENT-4", "quantity": 1}], "не можна: Намет «Край 4»: є лише 0 шт"),
        ([{"sku": "TENT-2-GR", "quantity": 0}], "items.0.quantity"),
        ([{"sku": "GAS-230", "quantity": 60}] * 2, "більше 99 шт оформлює менеджер"),
        ([], "items"),
    ],
)
async def test_an_order_that_cannot_be(
    house: House, items: list[dict[str, Any]], problem: str
) -> None:
    answer = await result(house, "calculate_order", items=items, city_ref=None, branch_ref=None)
    assert answer.is_error
    assert problem in answer.content


async def test_a_call_that_makes_no_sense(house: House) -> None:
    assert (await result(house, "delete_order", number="S1")).content == (
        "Інструмента delete_order немає."
    )
    extra = await result(house, "get_product", sku="GAS-230", discount=50)
    assert "discount" in extra.content
    broken = ToolCall("call_1", "get_product", None)
    house.model.script.append(ModelReply(Stop.WANTS_TOOLS, calls=(broken,)))
    house.model.says("Добре.")
    await house.customer("Питання")
    await house.work("turn")
    assert house.model.results[-1].content == "Аргументи не є правильним JSON."


async def test_the_shop_says_no_or_nothing(house: House) -> None:
    house.office.trouble = [Refused("Odoo: 422 skus")]
    answer = await result(house, "get_product", sku="GAS-230")
    assert (answer.is_error, "Odoo: 422 skus" in answer.content) == (True, True)
    house.office.trouble = [Unavailable("Odoo: 502"), Unavailable("Odoo: 502")]
    answer = await result(house, "get_product", sku="GAS-230")
    assert "зараз не відповідає" in answer.content
    house.office.trouble = [Unavailable("Odoo: 502")]  # a restart is not noticed
    assert not (await result(house, "get_product", sku="GAS-230")).is_error


async def test_a_question_that_no_article_answers(house: House) -> None:
    house.build(embedder=None)
    answer = await result(house, "search_knowledge", question="Чи є у вас вакансії?")
    assert json.loads(answer.content) == {
        "articles": [],
        "note": "У статтях магазину відповіді немає.",
    }
