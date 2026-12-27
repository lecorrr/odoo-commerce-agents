import pytest

from commerce_hub.core.language import is_russian, speaks_of_language


@pytest.mark.parametrize(
    ("text", "russian"),
    [
        ("Здравствуйте! Есть двухместная палатка, зелёная или оранжевая.", True),
        ("Налобный фонарь «Світлячок» есть в наличии: https://shop.example/їжа", True),
        ("Двомісний намет «Карпати 2» коштує 4 200 грн, є у двох кольорах.", False),
        (
            "Записав на ім'я Крылов Андрій, відділення 5.",
            False,
        ),  # one name, as the customer wrote it
        ("Yes, the three-person «Карпати 3» tent is in stock.", False),
        ("Намет «Карпати 3» важить 3,1 кг.", False),
        ("", False),
    ],
)
def test_russian_is_told_from_ukrainian(text: str, russian: bool) -> None:
    assert is_russian(text) is russian


@pytest.mark.parametrize(
    ("text", "about_it"),
    [
        ("а можна російською?", True),
        ("ответьте на русском, пожалуйста", True),
        ("не понимаю по-украински", True),
        ("я плохо знаю украинский", True),
        ("якою мовою інструкція?", True),
        ("Здравствуйте, есть палатка на двоих?", False),
        ("намет український чи китайський?", False),
        ("умова повернення яка?", False),
    ],
)
def test_a_customer_speaks_of_the_language(text: str, about_it: bool) -> None:
    assert speaks_of_language(text) is about_it
