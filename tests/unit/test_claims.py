from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from commerce_hub.core.claims import Kind, money, read

DAY = 24 * 60


def facts(text: str, kind: Kind) -> set[object]:
    return {
        value
        for sentence in read(text)
        for claim in sentence.claims
        for its_kind, value in claim.facts
        if its_kind is kind
    }


@pytest.mark.parametrize(
    ("text", "sums"),
    [
        ("4 200 грн, 4\u00a0200,50 ₴ і 95.10 грн", {"4200", "4200.50", "95.10"}),
        ("₴ 4200 або UAH 4,200", {"4200"}),
        ("від 3 000 до 4 200 гривень", {"3000", "4200"}),
        ("3-4 тис. грн", {"3000", "4000"}),
        ("коштує 4,2 тис.", {"4200"}),
        ("Світязь 4 — 7 600 грн", {"7600"}),
        ("Ціна 3990 за зелений", {"3990"}),
        ("Ціна залежить від ваги: 2 чи 4 кг. Ціна рюкзака на 65 літрів вища.", set()),
        ("Є 14 шт", set()),
    ],
)
def test_sums(text: str, sums: set[str]) -> None:
    assert facts(text, Kind.MONEY) == set(map(Decimal, sums))


@pytest.mark.parametrize(
    ("text", "terms"),
    [
        ("14 днів, два тижні, чотирнадцять діб", {(14 * DAY, "minutes", False)}),
        ("2-3 роки", {(24, "months", False), (36, "months", False)}),
        ("два-три дні", {(2 * DAY, "minutes", False), (3 * DAY, "minutes", False)}),
        ("двадцять чотири місяці", {(24, "months", False)}),
        ("24-місячна гарантія", {(24, "months", False)}),
        ("за 10 робочих днів", {(10 * DAY, "minutes", True)}),
        ("протягом доби", {(DAY, "minutes", False)}),
        ("За день до походу. Три місця, 4 дошки, 5 рокових пісень.", set()),
        ("сім'я на морі", set()),
    ],
)
def test_terms(text: str, terms: set[object]) -> None:
    assert facts(text, Kind.TERM) == terms


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("27 грудня, 27.12 або 27.12.2026, 2026-12-27", {(27, 12)}),
        ("26–27 грудня", {(26, 12), (27, 12)}),
        ("December 27, 27 декабря", {(27, 12)}),
        ("Є 5 червоних, 3 жовті, вага 2.10 кг, ціна 10.12 грн, з 9.00", set()),
    ],
)
def test_days(text: str, days: set[object]) -> None:
    assert facts(text, Kind.DAY) == days


@given(st.integers(0, 10**7), st.sampled_from([" ", "\u00a0", "\u202f", ",", ""]))
def test_a_sum_is_the_same_however_its_thousands_are_parted(whole: int, separator: str) -> None:
    assert money(f"{whole:,}".replace(",", separator)) == whole


@given(st.text(alphabet="0123456789 .,-–:%грнднів«»@/A-Zроку\n", max_size=80))
def test_any_text_can_be_read(text: str) -> None:
    read(text)
