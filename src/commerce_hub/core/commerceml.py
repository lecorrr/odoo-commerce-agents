"""CommerceML 2, the XML that 1C and BAS exchange with online shops.

The tags are Russian because the format is. Files come from outside, so they are parsed by a parser
that refuses entities: a "billion laughs" file is an error here and not a dead worker.
"""

from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.etree import ElementTree as ET  # only to build; defusedxml parses

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from commerce_hub.errors import BadExchange

type Row = dict[str, Any]

ROOT = "КоммерческаяИнформация"
_DELETED = frozenset({"true", "удален", "да"})


def parse(content: bytes) -> ET.Element:
    try:
        root = SafeET.fromstring(content)
    except (ET.ParseError, DefusedXmlException, LookupError, ValueError) as error:
        raise BadExchange(f"not a readable XML file: {type(error).__name__}") from error
    if not isinstance(root, ET.Element):
        raise BadExchange("the file is empty")
    for element in root.iter():  # some versions put everything into a namespace
        element.tag = str(element.tag).rsplit("}", 1)[-1]
    if root.tag != ROOT:
        raise BadExchange(f"the root element is {root.tag}, not {ROOT}")
    return root


def products(root: ET.Element) -> tuple[list[Row], list[str]]:
    """Rows of import.xml in the form that Odoo takes them, and what is wrong with the others."""
    groups = {
        _text(group, "Ид"): _text(group, "Наименование")
        for group in root.iterfind("Классификатор/Группы//Группа")
    }

    def read(item: ET.Element) -> Row:
        status = item.get("Статус", "") or _text(item, "ПометкаУдаления")
        return {
            "ref": _needed(item, "Ид"),
            "sku": _text(item, "Артикул"),
            "name": _needed(item, "Наименование"),
            "description": _text(item, "Описание"),
            "category": groups.get(_text(item, "Группы/Ид"), ""),
            "deleted": status.casefold() in _DELETED,
        }

    return _each(root.iterfind("Каталог/Товары/Товар"), read)


def offers(root: ET.Element, price_type: str) -> tuple[list[Row], list[str]]:
    """The same for offers.xml. An offer without a price or a stock says nothing about it."""
    types = {
        _text(kind, "Наименование"): _text(kind, "Ид")
        for kind in root.iterfind("ПакетПредложений/ТипыЦен/ТипЦены")
    }
    if types and price_type not in types:
        raise BadExchange(f"no price type «{price_type}», 1C sent: {', '.join(sorted(types))}")

    def read(offer: ET.Element) -> Row:
        return {
            "ref": _needed(offer, "Ид"),
            "price": _price(offer, types.get(price_type, "")),
            "quantity": _quantity(offer),
        }

    return _each(root.iterfind("ПакетПредложений/Предложения/Предложение"), read)


def _each(
    items: Iterable[ET.Element], read: Callable[[ET.Element], Row]
) -> tuple[list[Row], list[str]]:
    """One product with a mistake must not keep the prices of a thousand others out of the shop."""
    rows, problems = [], []
    for item in items:
        try:
            rows.append(read(item))
        except BadExchange as error:
            names = (_text(item, tag) for tag in ("Наименование", "Артикул", "Ид"))
            problems.append(f"{next(filter(None, names), '?')}: {error}")
    return rows, problems


def _price(offer: ET.Element, type_id: str) -> str | None:
    for price in offer.iterfind("Цены/Цена"):
        if _text(price, "ИдТипаЦены") == type_id:
            return f"{_number(_needed(price, 'ЦенаЗаЕдиницу')):.2f}"
    return None


def _quantity(offer: ET.Element) -> float | None:
    """The total, or the sum over the warehouses when only those are given."""
    if total := _text(offer, "Количество"):
        return float(_number(total))
    by_warehouse = [
        *(store.get("КоличествоНаСкладе", "") for store in offer.iterfind("Склад")),
        *(_text(store, "Количество") for store in offer.iterfind("Остатки/Остаток/Склад")),
        *(_text(rest, "Количество") for rest in offer.iterfind("Остатки/Остаток")),
    ]
    numbers = [_number(quantity) for quantity in by_warehouse if quantity]
    return float(sum(numbers)) if numbers else None


def orders(documents: Iterable[Mapping[str, Any]], now: datetime) -> bytes:
    """What 1C reads when it asks the shop for new orders."""
    root = ET.Element(ROOT, {"ВерсияСхемы": "2.05", "ДатаФормирования": f"{now:%Y-%m-%dT%H:%M:%S}"})
    for document in documents:
        _order(root, document)
    ET.indent(root)
    text: str = ET.tostring(root, encoding="unicode")
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + text.encode()


def _order(root: ET.Element, order: Mapping[str, Any]) -> None:
    document = ET.SubElement(root, "Документ")
    _add(
        document,
        {
            "Ид": order["id"],
            "Номер": order["number"],
            "Дата": order["date"],
            "Время": order["time"],
            "ХозОперация": "Заказ товара",
            "Роль": "Продавец",
            "Валюта": order["currency"],
            "Курс": 1,
            "Сумма": order["total"],
            "Комментарий": order["comment"],
        },
    )
    customer = ET.SubElement(ET.SubElement(document, "Контрагенты"), "Контрагент")
    name = order["customer"]["name"]
    _add(
        customer,
        {"Ид": order["customer"]["id"], "Наименование": name, "ПолноеНаименование": name,
         "Роль": "Покупатель"},
    )  # fmt: skip
    if phone := order["customer"]["phone"]:
        contact = ET.SubElement(ET.SubElement(customer, "Контакты"), "Контакт")
        _add(contact, {"Тип": "ТелефонРабочий", "Значение": phone})
    goods = ET.SubElement(document, "Товары")
    for line in order["lines"]:
        item = ET.SubElement(goods, "Товар")
        _add(item, {"Ид": line["ref"], "Артикул": line["sku"], "Наименование": line["name"]})
        unit = ET.SubElement(item, "БазоваяЕдиница", {"Код": "796", "НаименованиеПолное": "Штука"})
        unit.text = "шт"
        _add(
            item,
            {
                "ЦенаЗаЕдиницу": line["price"],
                "Количество": line["quantity"],
                "Сумма": line["total"],
            },
        )
    detail = ET.SubElement(ET.SubElement(document, "ЗначенияРеквизитов"), "ЗначениеРеквизита")
    _add(detail, {"Наименование": "Отменен", "Значение": str(bool(order["cancelled"])).lower()})


def _add(parent: ET.Element, values: Mapping[str, object]) -> None:
    for tag, value in values.items():
        ET.SubElement(parent, tag).text = str(value)


def _text(element: ET.Element, path: str) -> str:
    return (element.findtext(path) or "").strip()


def _needed(element: ET.Element, path: str) -> str:
    if value := _text(element, path):
        return value
    raise BadExchange(f"<{element.tag}> without <{path}>")


def _number(text: str) -> Decimal:
    try:
        number = Decimal(text.replace("\u00a0", "").replace(" ", "").replace(",", "."))
    except InvalidOperation as error:
        raise BadExchange(f"«{text}» is not a number") from error
    if not number.is_finite():
        raise BadExchange(f"«{text}» is not a number")
    return number


def in_batches[Row](rows: list[Row], size: int) -> Iterator[list[Row]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]
