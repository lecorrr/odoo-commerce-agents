import pytest
from hypothesis import given
from hypothesis import strategies as st

from commerce_hub.contracts import Channel
from commerce_hub.core.plaintext import plain, split_for, without_excuse


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        ("**Намет** «Край»", "Намет «Край»"),
        ("## Доставка\n- завтра\n- по місту", "Доставка\n• завтра\n• по місту"),
        ("[Намет](https://nebokrai.example/p/1)", "Намет: https://nebokrai.example/p/1"),
        ("[nebokrai.example](https://nebokrai.example)", "https://nebokrai.example"),
        ("Рюкзак `PACK-1`\n\n\n\nВзяти?", "Рюкзак PACK-1\n\nВзяти?"),
        ("Розмір 2*3*4 м", "Розмір 2*3*4 м"),
    ],
)
def test_marks_of_markdown_are_not_shown(written: str, shown: str) -> None:
    assert plain(written) == shown


@pytest.mark.parametrize(
    ("corrected", "shown"),
    [
        ("Я перепрошую за неточність. Намет двомісний.", "Намет двомісний."),
        ("Вибачте, я не повинен був називати суму. Скільки вам штук?", "Скільки вам штук?"),
        ("Ви маєте рацію, я помилився!\n\nКаремат коштує 380 грн.", "Каремат коштує 380 грн."),
        ("Вибачте, я не мав на меті кликати людину. Покликати?", "Покликати?"),
        ("Дякую за уточнення. Намет двомісний.", "Намет двомісний."),
    ],
)
def test_the_excuse_of_a_corrected_answer_goes(corrected: str, shown: str) -> None:
    assert without_excuse(corrected) == shown


@pytest.mark.parametrize(
    "corrected",
    [
        "Вибачте, такого намету немає. Є інший.",
        "Ви маєте рацію, «Край 2» коштує 4 200 грн. Беремо?",
        "Перепрошую за неточність, такого намету немає. Є інший.",
        "Вибачте, я не мав змоги знайти такий намет. Є інший.",
        "Газ не повинен замерзати. Тримайте його в спальнику.",
        "Перепрошую за неточність.",
    ],
)
def test_what_the_customer_needs_to_know_stays(corrected: str) -> None:
    assert without_excuse(corrected) == corrected


def test_a_long_text_is_cut_between_sentences() -> None:
    sentence = "Намет ставимо на рівному місці. "
    parts = split_for(Channel.INSTAGRAM, sentence * 40)
    assert len(parts) == 3
    assert all(part.endswith("місці.") for part in parts)


@given(st.text(min_size=1, max_size=5000), st.sampled_from(Channel))
def test_no_part_is_too_long_and_nothing_is_lost(text: str, channel: Channel) -> None:
    parts = split_for(channel, text)
    sizes = [len(p.encode()) if channel is Channel.INSTAGRAM else len(p) for p in parts]
    limits = {Channel.TELEGRAM: 4096, Channel.MESSENGER: 2000, Channel.INSTAGRAM: 1000}
    assert max(sizes, default=0) <= limits.get(channel, 4000)
    assert "".join("".join(parts).split()) == "".join(text.split())
    assert all(parts)
