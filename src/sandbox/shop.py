"""The invented shop of demo/shop.toml, one variant per row."""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Variant:
    sku: str
    product: str
    category: str
    description: str
    features: Mapping[str, str]
    option: str  # "" when the product has one variant
    value: str
    price: Decimal
    stock: int
    weight: float
    listings: Mapping[str, str]  # a marketplace, and the id of this variant there

    @property
    def name(self) -> str:
        return f"{self.product} ({self.value})" if self.value else self.product


@dataclass(frozen=True, slots=True)
class Shop:
    variants: tuple[Variant, ...]
    markups: Mapping[str, int]  # per cent, by marketplace

    def sold_on(self, marketplace: str) -> dict[str, Variant]:
        """Variants by the id that they have on this marketplace."""
        return {
            variant.listings[marketplace]: variant
            for variant in self.variants
            if marketplace in variant.listings
        }

    def price_on(self, marketplace: str, variant: Variant) -> Decimal:
        return (variant.price * (100 + self.markups[marketplace]) / 100).quantize(Decimal(1))


def read_shop(path: Path) -> Shop:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return Shop(
        variants=tuple(
            Variant(
                sku=row["sku"],
                product=product["name"],
                category=product["category"],
                description=product["description"],
                features=product["features"],
                option=product.get("option", ""),
                value=row.get("value", ""),
                price=Decimal(row["price"]),
                stock=row["stock"],
                weight=product["weight"],
                listings=row.get("marketplaces", {}),
            )
            for product in data["products"]
            for row in product["variants"]
        ),
        markups={name: rules["markup"] for name, rules in data["marketplaces"].items()},
    )
