"""Links to products, as the shop writes them and as customers paste them."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from commerce_hub.core.links import linked_groups, product_link

PAGE = "https://nebokrai.example/products/{id}"


@pytest.mark.parametrize(
    ("page", "text", "groups"),
    [
        (PAGE, "Чи є https://nebokrai.example/products/12?", ["12"]),
        (PAGE, "http://www.nebokrai.example/products/12?utm_source=ig і ще", ["12"]),
        (PAGE, "(nebokrai.example/products/12), nebokrai.example/products/7.", ["12", "7"]),
        (PAGE, "https://nebokrai.example/products/12/#reviews", ["12"]),
        (PAGE, "https://nebokrai.example/info/delivery", []),
        (PAGE, "https://other.example/products/12", []),
        ("https://shop.example/p/{id}.html?from=chat", "shop.example/p/ab-1.html!", ["ab-1"]),
        ("https://shop.example/?product={id}&lang=uk", "shop.example/?product=5&lang=en", ["5"]),
        (PAGE, "https://nebokrai.example/products/%00", []),
        ("", "https://nebokrai.example/products/12", []),
    ],
)
def test_products_are_found_by_the_links_to_them(page: str, text: str, groups: list[str]) -> None:
    assert linked_groups(page, text) == groups


@given(st.text(st.characters(categories=["L", "N"], include_characters="-_/ ?#%«"), min_size=1))
def test_every_link_of_ours_leads_back_to_its_product(group: str) -> None:
    text = f"Ось він: {product_link(PAGE, group)}. Беремо?"
    assert linked_groups(PAGE, text) == [group]
