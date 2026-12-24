"""The shop that all stand-ins share."""

import tomllib
from pathlib import Path

SHOP_FILE = Path(__file__).parents[2] / "demo" / "shop.toml"


def test_the_file_of_the_shop_is_complete() -> None:
    data = tomllib.loads(Path(SHOP_FILE).read_text(encoding="utf-8"))
    skus = [row["sku"] for product in data["products"] for row in product["variants"]]
    assert len(skus) == len(set(skus))
    for product in data["products"]:
        has_choice = len(product["variants"]) > 1
        assert has_choice == ("option" in product), product["name"]
        assert all(("value" in row) == has_choice for row in product["variants"]), product["name"]
