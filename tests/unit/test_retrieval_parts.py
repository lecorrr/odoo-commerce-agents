import pytest
from hypothesis import given
from hypothesis import strategies as st

from commerce_hub.contracts import Article
from commerce_hub.core.fusion import fuse, led_by
from commerce_hub.core.sections import LONGEST, cut


def article(text: str) -> Article:
    return Article(id="7", title="Повернення", topic="returns", text=text)


def test_an_article_is_cut_along_its_headings() -> None:
    sections = cut(article("Коротко про головне.\n\n## Строк\n14 днів.\n\n## Гроші\nНа картку."))
    assert [(s.heading, s.text) for s in sections] == [
        ("", "Коротко про головне."), ("Строк", "14 днів."), ("Гроші", "На картку."),
    ]  # fmt: skip
    assert sections[1].searchable == "Повернення. Строк\n14 днів."


def test_an_empty_heading_gives_no_section() -> None:
    assert [s.heading for s in cut(article("## Порожньо\n\n## Строк\n14 днів."))] == ["Строк"]


@given(st.lists(st.text("абвгд ", min_size=1, max_size=700).filter(str.strip), max_size=12))
def test_paragraphs_are_joined_and_none_is_lost(paragraphs: list[str]) -> None:
    sections = cut(article("\n\n".join(paragraphs)))
    assert "".join("".join(s.text for s in sections).split()) == "".join(
        "".join(paragraphs).split()
    )
    assert all(len(s.text) <= LONGEST for s in sections)


def test_what_two_rankings_agree_on_comes_first() -> None:
    assert fuse([["a", "b", "c"], ["d", "b", "e"]], limit=3) == ["b", "a", "d"]
    assert fuse([[], ["x"]], limit=5) == ["x"]
    assert fuse([], limit=5) == []


@pytest.mark.parametrize(
    ("ranking", "other", "joined"),
    [
        ("abc", "db", "abcd"),  # the best of the other comes in addition
        ("abc", "bd", "abc"),  # it is there already
        ("a", "bac", "abc"),  # empty places are filled
        ("", "abcd", "abc"),
        ("abcd", "", "abc"),
        ("", "", ""),
    ],
)
def test_one_ranking_leads_and_the_best_of_the_other_is_added(
    ranking: str, other: str, joined: str
) -> None:
    assert led_by(ranking, other, limit=3) == list(joined)
