"""Plays 1C: python -m sandbox.onec.

Does what the button «Exchange with the website» does in 1C or BAS: signs in, sends the products,
then the prices and the stock, then asks for new orders and confirms that it has them.
"""

import argparse
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import httpx

from sandbox.shop import Shop, Variant, read_shop

_PRICE_TYPES = {"retail": "Роздрібна", "purchase": "Закупівельна"}
_LONGEST_IMPORT_SECONDS = 300


class ExchangeError(Exception):
    """The shop answered with a failure."""


@dataclass(slots=True)
class OneC:
    client: httpx.Client
    url: str

    def exchange(self, user: str, password: str, files: dict[str, bytes]) -> str:
        """The new orders, as XML."""
        self._sign_in("catalog", user, password)
        limit = self._limit("catalog")
        for name, content in files.items():
            for start in range(0, len(content), limit):
                self._step("POST", "catalog", "file", name, content[start : start + limit])
            self._import(name)
        self._sign_in("sale", user, password)
        self._limit("sale")
        orders = self._ask("GET", "sale", "query").text
        self._step("GET", "sale", "success")
        return orders

    def _sign_in(self, kind: str, user: str, password: str) -> None:
        answer = self._ask("GET", kind, "checkauth", auth=(user, password)).text.split("\n")
        if answer[0] != "success":
            raise ExchangeError(" ".join(answer))
        self.client.cookies.set(answer[1], answer[2])

    def _limit(self, kind: str) -> int:
        lines = dict(
            line.partition("=")[::2] for line in self._ask("GET", kind, "init").text.split("\n")
        )
        return int(lines["file_limit"])

    def _import(self, name: str) -> None:
        deadline = time.monotonic() + _LONGEST_IMPORT_SECONDS
        while self._step("GET", "catalog", "import", name) == "progress":
            if time.monotonic() > deadline:
                raise ExchangeError(f"{name} was not taken in {_LONGEST_IMPORT_SECONDS} seconds")
            time.sleep(1)

    def _step(
        self, method: str, kind: str, mode: str, name: str = "", content: bytes | None = None
    ) -> str:
        first, _, rest = self._ask(method, kind, mode, name, content).text.partition("\n")
        if first not in {"success", "progress"}:
            raise ExchangeError(f"{kind}, {mode} {name}: {first} {rest}")
        return first

    def _ask(
        self,
        method: str,
        kind: str,
        mode: str,
        name: str = "",
        content: bytes | None = None,
        auth: tuple[str, str] | None = None,
    ) -> httpx.Response:
        query = {"type": kind, "mode": mode, **({"filename": name} if name else {})}
        response = self.client.request(method, self.url, params=query, content=content, auth=auth)
        if not response.is_success:
            raise ExchangeError(f"{kind}, {mode}: {response.status_code} {response.text[:200]}")
        return response


def import_xml(shop: Shop, now: datetime) -> bytes:
    root = _root(now)
    classifier = ET.SubElement(root, "Классификатор")
    _add(classifier, {"Ид": _ref("shop"), "Наименование": "Класифікатор (Каталог товарів)"})
    groups = ET.SubElement(classifier, "Группы")
    for category in dict.fromkeys(variant.category for variant in shop.variants):
        _add(ET.SubElement(groups, "Группа"), {"Ид": _ref(category), "Наименование": category})
    catalogue = ET.SubElement(root, "Каталог", {"СодержитТолькоИзменения": "false"})
    _add(catalogue, {"Ид": _ref("shop"), "Наименование": "Каталог товарів"})
    goods = ET.SubElement(catalogue, "Товары")
    for variant in shop.variants:
        item = ET.SubElement(goods, "Товар")
        name = _name_in_1c(variant)
        _add(item, {"Ид": _ref(variant.sku), "Артикул": variant.sku, "Наименование": name})
        _add(ET.SubElement(item, "Группы"), {"Ид": _ref(variant.category)})
    return _bytes(root)


def offers_xml(shop: Shop, now: datetime) -> bytes:
    root = _root(now)
    package = ET.SubElement(root, "ПакетПредложений", {"СодержитТолькоИзменения": "false"})
    _add(package, {"Ид": _ref("shop"), "Наименование": "Пакет пропозицій"})
    kinds = ET.SubElement(package, "ТипыЦен")
    for key, name in _PRICE_TYPES.items():
        kind = ET.SubElement(kinds, "ТипЦены")
        _add(kind, {"Ид": _ref(key), "Наименование": name, "Валюта": "грн"})
    offers = ET.SubElement(package, "Предложения")
    for variant in shop.variants:
        offer = ET.SubElement(offers, "Предложение")
        _add(offer, {"Ид": _ref(variant.sku), "Артикул": variant.sku})
        prices = ET.SubElement(offer, "Цены")
        purchase = (variant.price * Decimal("0.6")).quantize(Decimal(1))
        for key, price in (("purchase", purchase), ("retail", variant.price)):
            row = {"ИдТипаЦены": _ref(key), "ЦенаЗаЕдиницу": f"{price:.2f}", "Валюта": "грн"}
            _add(ET.SubElement(prices, "Цена"), row)
        _add(offer, {"Количество": variant.stock})
    return _bytes(root)


def _name_in_1c(variant: Variant) -> str:
    """Accountants write names for themselves: «НАМЕТ КАРПАТИ 2 зел.»."""
    short = f" {variant.value[:3]}." if variant.value else ""
    return variant.product.replace("«", "").replace("»", "").upper() + short


def _root(now: datetime) -> ET.Element:
    moment = f"{now:%Y-%m-%dT%H:%M:%S}"
    return ET.Element("КоммерческаяИнформация", {"ВерсияСхемы": "2.05", "ДатаФормирования": moment})


def _add(parent: ET.Element, values: Mapping[str, object]) -> None:
    for tag, value in values.items():
        ET.SubElement(parent, tag).text = str(value)


def _bytes(root: ET.Element) -> bytes:
    content: bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return content


def _ref(name: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"1c/{name}"))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m sandbox.onec", description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8060/1c/exchange")
    parser.add_argument("--shop", type=Path, default=Path("demo/shop.toml"))
    options = parser.parse_args()
    shop, now = read_shop(options.shop), datetime.now(tz=ZoneInfo("Europe/Kyiv"))
    files = {"import.xml": import_xml(shop, now), "offers.xml": offers_xml(shop, now)}
    with httpx.Client(timeout=60) as client:
        orders = OneC(client, options.url).exchange(
            os.environ["ONEC_USER"], os.environ["ONEC_PASSWORD"], files
        )
    print(f"1C sent {len(shop.variants)} products and their prices.")  # noqa: T201
    print(f"1C took {orders.count('<Документ>')} orders.")  # noqa: T201


if __name__ == "__main__":
    main()
