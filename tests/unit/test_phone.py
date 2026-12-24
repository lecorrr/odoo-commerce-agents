import pytest
from hypothesis import given
from hypothesis import strategies as st

from commerce_hub.core import phone


@pytest.mark.parametrize(
    "text",
    ["0671234567", "067 123 45 67", "+38 (067) 123-45-67", "380671234567", "8-067-123-45-67",
     "38 067.123.45.67"],
)  # fmt: skip
def test_the_ways_people_write_a_number(text: str) -> None:
    assert phone.parse(text) == "+380671234567"


@pytest.mark.parametrize(
    "text", ["", "123", "06712345678", "0071234567", "+48 601 123 456", "дзвоніть", "067123456"]
)
def test_what_is_not_a_ukrainian_number(text: str) -> None:
    assert phone.parse(text) is None


def test_numbers_are_found_inside_a_sentence_and_prices_are_not() -> None:
    text = "Мій номер 067 123-45-67, або +380501112233. Замовлення на 4200 грн, ТТН 20451111111111"
    assert phone.find_all(text) == ["+380671234567", "+380501112233"]


@given(st.from_regex(r"0[1-9]\d{8}", fullmatch=True), st.sampled_from(["", "+38", "38", "8"]))
def test_every_number_comes_out_in_one_form(number: str, prefix: str) -> None:
    parsed = phone.parse(prefix + number)
    assert parsed == "+38" + number
    assert phone.parse(parsed) == parsed
