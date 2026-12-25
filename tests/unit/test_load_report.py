"""The report of the load test. One that hides a lost order is worse than none."""

from typing import Any

from tests.load.crowd import arrivals, levels_from
from tests.load.report import failures, table
from tests.load.visit import Goods, Visit, Wait, What

GOODS = Goods("/products/1", "TENT-K2-GRN")


def visit(phone: str = "+380670000001", **lived: Any) -> Visit:
    return Visit(phone, GOODS, **lived)


def order(name: str, phone: str = "+380670000001") -> dict[str, Any]:
    return {"name": name, "novaposhta_phone": phone}


def test_customers_come_one_by_one_and_those_of_one_level_stay_for_the_next() -> None:
    assert arrivals(levels_from(1000, [2, 4])) == [1000, 1020, 1090, 1110]


def test_a_level_counts_only_while_all_of_its_customers_are_there() -> None:
    levels = levels_from(0, [10, 20])
    # The first is served while the ten are still coming. The last asks when more are coming.
    answers = [Wait(What.ANSWER, since, seconds) for since, seconds in [(30, 9), (50, 6), (90, 7)]]
    others = [Wait(what, 60, 0.5) for what in (What.PAGE, What.ORDER)]
    _, _, ten, twenty = table(levels, [visit(waits=answers + others)]).splitlines()
    assert ten.split() == ["10", "1", "6.0", "s", "6.0", "s", "6.0", "s", "0.5", "s", "0.50", "s"]
    assert twenty.split() == ["20", "0", "-", "-", "-", "-", "-"]


def test_the_waits_of_a_shop_that_hangs_are_not_left_out() -> None:
    stuck = visit(waits=[Wait(What.ANSWER, 20, 80)])
    row = table(levels_from(0, [10]), [stuck]).splitlines()[-1]
    assert row.split() == ["10", "1", "80.0", "s", "80.0", "s", "80.0", "s", "-", "-"]


def test_a_customer_who_said_yes_once_has_one_order() -> None:
    served = visit(said_yes=True, order="S00007")
    only_asked = visit("+380670000002")
    assert failures([served, only_asked], [order("S00007")]) == []


def test_every_wrong_order_and_every_complaint_is_told() -> None:
    lost = visit("+380670000001", said_yes=True, complaint="no answer within 120 seconds")
    twice = visit("+380670000002", said_yes=True, order="S00002")
    mixed_up = visit("+380670000003", said_yes=True, order="S00005")
    never_asked_for = visit("+380670000004")
    orders = [
        order("S00002", twice.phone),
        order("S00003", twice.phone),
        order("S00004", mixed_up.phone),
        order("S00005", never_asked_for.phone),
    ]
    assert sorted(failures([lost, twice, mixed_up, never_asked_for], orders)) == [
        "  1 customers: no answer within 120 seconds",
        "  1 customers: said yes 0 times and has 1 orders in Odoo",
        "  1 customers: said yes 1 times and has 0 orders in Odoo",
        "  1 customers: said yes 1 times and has 2 orders in Odoo",
        "  1 customers: was told the number of another order",
    ]
