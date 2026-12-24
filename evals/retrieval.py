"""Whether the search alone brings the right text, before any model reads it."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from commerce_hub.services.search import Search
from commerce_hub.services.tools import PRODUCTS_SHOWN, SECTIONS_SHOWN
from evals.cases import Question

_DEPTH = 20


@dataclass(frozen=True, slots=True)
class Found:
    question: Question
    place: int | None  # 1 is the first; None when it is not among the first twenty
    shown: bool  # to the model, which is given fewer


async def find_articles(search: Search, questions: Sequence[Question]) -> list[Found]:
    async def look(question: str, limit: int) -> list[set[str]]:
        sections = await search.articles(question, limit)
        return [{f"{section.article_id}#{section.heading}"} for section in sections]

    return [await _find(question, look, SECTIONS_SHOWN) for question in questions]


async def find_products(search: Search, questions: Sequence[Question]) -> list[Found]:
    async def look(question: str, limit: int) -> list[set[str]]:
        return [{card.sku for card in group} for group in await search.products(question, limit)]

    return [await _find(question, look, PRODUCTS_SHOWN) for question in questions]


async def _find(
    question: Question, look: Callable[[str, int], Awaitable[list[set[str]]]], shown: int
) -> Found:
    """Asks as the assistant's tool does, and deeper only to say how far away the answer was."""
    place = _place(question, await look(question.question, shown))
    if place:
        return Found(question, place, shown=True)
    return Found(question, _place(question, await look(question.question, _DEPTH)), shown=False)


def _place(question: Question, found: Sequence[set[str]]) -> int | None:
    wanted = set(question.answer)
    return next((place for place, names in enumerate(found, 1) if names & wanted), None)


def mean_reciprocal_rank(found: Sequence[Found]) -> float:
    """1 when the right text is always first, a half when it is always second."""
    return sum(1 / one.place for one in found if one.place) / len(found) if found else 0.0
