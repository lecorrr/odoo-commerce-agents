from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from defusedxml import ElementTree

from commerce_hub.core import commerceml
from commerce_hub.errors import BadExchange

HEAD = '<?xml version="1.0" encoding="{}"?><КоммерческаяИнформация ВерсияСхемы="2.08">'
IMPORT = """
<Классификатор><Группы><Группа><Ид>g0</Ид><Наименование>Туризм</Наименование><Группы>
  <Группа><Ид>g1</Ид><Наименование>Намети</Наименование></Группа></Группы></Группа></Группы></Классификатор>
<Каталог СодержитТолькоИзменения="false"><Товары>
  <Товар><Ид>1c-tent</Ид><Артикул> TENT-2 </Артикул><Наименование>Намет KRAY-2</Наименование>
    <Группы><Ид>g1</Ид></Группы><Описание>Двомісний</Описание></Товар>
  <Товар Статус="Удален"><Ид>1c-old</Ид><Артикул>OLD-1</Артикул>
    <Наименование>Старий</Наименование></Товар>
  <Товар><Ид>1c-gone</Ид><Наименование>Без коду</Наименование>
    <ПометкаУдаления>true</ПометкаУдаления></Товар>
</Товары></Каталог></КоммерческаяИнформация>"""
OFFERS = """
<ПакетПредложений><ТипыЦен>
  <ТипЦены><Ид>p1</Ид><Наименование>Роздрібна</Наименование></ТипЦены>
  <ТипЦены><Ид>p2</Ид><Наименование>Закупівельна</Наименование></ТипЦены></ТипыЦен>
<Предложения>
  <Предложение><Ид>1c-tent</Ид><Цены>
    <Цена><ИдТипаЦены>p2</ИдТипаЦены><ЦенаЗаЕдиницу>2100</ЦенаЗаЕдиницу></Цена>
    <Цена><ИдТипаЦены>p1</ИдТипаЦены><ЦенаЗаЕдиницу>4 200,50</ЦенаЗаЕдиницу></Цена></Цены>
    <Количество>7</Количество></Предложение>
  <Предложение><Ид>1c-lamp</Ид><Склад ИдСклада="w1" КоличествоНаСкладе="3"/>
    <Склад ИдСклада="w2" КоличествоНаСкладе="2"/></Предложение>
  <Предложение><Ид>1c-rope</Ид><Остатки><Остаток><Склад><Ид>w1</Ид>
    <Количество>4</Количество></Склад></Остаток></Остатки></Предложение>
</Предложения></ПакетПредложений></КоммерческаяИнформация>"""


def document(body: str, encoding: str = "UTF-8") -> bytes:
    return (HEAD.format(encoding) + body).encode(encoding)


@pytest.mark.parametrize("encoding", ["UTF-8", "windows-1251"])
def test_products(encoding: str) -> None:
    (tent, old, gone), _ = commerceml.products(commerceml.parse(document(IMPORT, encoding)))
    assert tent == {
        "ref": "1c-tent", "sku": "TENT-2", "name": "Намет KRAY-2", "description": "Двомісний",
        "category": "Намети", "deleted": False,
    }  # fmt: skip
    assert (old["deleted"], gone["deleted"], gone["sku"]) == (True, True, "")


def test_prices_of_the_chosen_type_and_stock_in_three_forms() -> None:
    rows = [
        {"ref": "1c-tent", "price": "4200.50", "quantity": 7.0},
        {"ref": "1c-lamp", "price": None, "quantity": 5.0},
        {"ref": "1c-rope", "price": None, "quantity": 4.0},
    ]
    assert commerceml.offers(commerceml.parse(document(OFFERS)), "Роздрібна") == (rows, [])


def test_a_namespace_changes_nothing() -> None:
    body = document(IMPORT).replace(b'"2.08"', b'"2.08" xmlns="urn:1C.ru:commerceml_2"')
    products, problems = commerceml.products(commerceml.parse(body))
    assert (len(products), problems) == (3, [])


def test_the_purchase_price_is_never_taken_for_the_selling_one() -> None:
    with pytest.raises(
        BadExchange, match="no price type «Оптова», 1C sent: Закупівельна, Роздрібна"
    ):
        commerceml.offers(commerceml.parse(document(OFFERS)), "Оптова")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "not a readable XML"),
        (b"<html></html>", "root element is html"),
        (document(IMPORT)[:300], "not a readable XML"),
        (b'<!DOCTYPE a [<!ENTITY x "xxxxxxxx">]><a>&x;</a>', "EntitiesForbidden"),
    ],
)  # fmt: skip
def test_a_broken_or_hostile_file(content: bytes, message: str) -> None:
    with pytest.raises(BadExchange, match=message):
        commerceml.products(commerceml.parse(content))


@pytest.mark.parametrize(
    ("left_out", "problem"),
    [
        ("<Ид>1c-tent</Ид>", "Намет KRAY-2: <Товар> without <Ид>"),
        ("<Наименование>Намет KRAY-2</Наименование>", "TENT-2: <Товар> without <Наименование>"),
    ],
)
def test_a_product_with_a_mistake_does_not_stop_the_others(left_out: str, problem: str) -> None:
    body = document(IMPORT.replace(left_out, ""))
    products, problems = commerceml.products(commerceml.parse(body))
    assert ([row["ref"] for row in products], problems) == (["1c-old", "1c-gone"], [problem])


@pytest.mark.parametrize("price", ["дорого", "NaN", "Infinity"])
def test_a_price_that_is_not_a_number(price: str) -> None:
    body = document(OFFERS.replace("4 200,50", price))
    offers, problems = commerceml.offers(commerceml.parse(body), "Роздрібна")
    assert [row["ref"] for row in offers] == ["1c-lamp", "1c-rope"]
    assert problems == [f"1c-tent: «{price}» is not a number"]


def test_orders_for_1c() -> None:
    order = {
        "id": 42, "number": "S00042", "date": "2026-12-24", "time": "00:30:00", "currency": "UAH",
        "total": "8400.00", "cancelled": True, "comment": "",
        "customer": {"id": 7, "name": "Олена <Коваленко>", "phone": "+380671234567"},
        "lines": [{"ref": "1c-tent", "sku": "TENT-2", "name": "Намет", "quantity": 2.0,
                   "price": "4200.00", "total": "8400.00"}],
    }  # fmt: skip
    now = datetime(2026, 12, 24, 1, tzinfo=ZoneInfo("Europe/Kyiv"))
    xml = commerceml.orders([order], now)
    root = ElementTree.fromstring(xml)
    assert xml.startswith(b'<?xml version="1.0" encoding="UTF-8"?>')
    found = {tag: root.findtext(f"Документ/{tag}") for tag in ("Ид", "Номер", "Сумма", "Время")}
    assert found == {"Ид": "42", "Номер": "S00042", "Сумма": "8400.00", "Время": "00:30:00"}
    assert root.findtext("Документ/Контрагенты/Контрагент/Наименование") == "Олена <Коваленко>"
    assert root.findtext("Документ/Товары/Товар/Ид") == "1c-tent"
    assert Decimal(root.findtext("Документ/Товары/Товар/Количество") or "") == 2
    assert root.findtext("Документ/ЗначенияРеквизитов/ЗначениеРеквизита/Значение") == "true"


def test_the_tags_are_written_with_the_letters_of_1c() -> None:
    """«і» and «i», «с» and «c» look the same, and 1C would find no tag."""
    source = Path(commerceml.__file__).read_text(encoding="utf-8")
    tags = [word for word in source.split('"') if word and word[0] in "АБВГДЕЖЗИКЛМНОПРСТУХЦЧ"]
    assert len(tags) > 30
    allowed = set("абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ/ ")
    assert [tag for tag in tags if not set(tag) <= allowed] == []
