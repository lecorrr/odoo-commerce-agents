import pytest

from commerce_hub.core.consent import is_yes


@pytest.mark.parametrize(
    "text", ["Так", "так!", "Підтверджую.", "ТАК, ПІДТВЕРДЖУЮ 👍", "ок", "Все вірно)", "+"]
)
def test_a_plain_yes(text: str) -> None:
    assert is_yes(text)


@pytest.mark.parametrize(
    "text",
    ["", "так, але синій", "ні", "не підтверджую", "так а коли привезуть?", "мабуть так", "👍", "?",
     "підтверджую, що це дорого"],
)  # fmt: skip
def test_anything_more_is_a_question_for_the_assistant(text: str) -> None:
    assert not is_yes(text)
