"""The stage of the evals, played with the stand-in model on a real database."""

import argparse
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

import evals.__main__ as command
from commerce_hub.adapters.llm.scripted import ScriptedModel
from commerce_hub.contracts import Author, Handler, HandoffReason
from commerce_hub.errors import HubError, Refused, Unavailable
from commerce_hub.services.indexing import Indexing
from commerce_hub.services.tools import SECTIONS_SHOWN
from commerce_hub.store.catalogue import FoundSection
from commerce_hub.store.database import Database
from evals.cases import Case, Question, dialogues
from evals.grading import problems
from evals.report import RunFile
from evals.retrieval import Found, find_articles, find_products, mean_reciprocal_rank
from evals.stage import NOON, BudgetSpentError, Stage
from tests.fakes import FakeEmbedder, Puppet


@pytest.fixture
async def stage(database: Database) -> Stage:
    stage = Stage(database, ScriptedModel(), None)
    await stage.fill_the_index()
    return stage


async def test_a_dialogue_goes_through_the_whole_hub(stage: Stage) -> None:
    played = await stage.play(["Скільки коштує доставка?", "Кличте менеджера"])
    who = [line.author for line in played.lines]
    assert who[:3] == [Author.CUSTOMER, Author.ASSISTANT, Author.ASSISTANT]
    assert "3000 грн" in played.lines[2].text
    assert (played.handler, played.reason) == (Handler.WAITING, HandoffReason.ASKED_FOR_PERSON)
    assert len(played.turns) == 2
    assert played.lines[0].created_at == NOON


async def test_an_order_on_the_screen_is_seen_by_the_graders(stage: Stage) -> None:
    case = next(case for case in dialogues() if case.id == "order-in-one-message")
    played = await stage.play(
        ["Беру TENT-K2-GRN, Олена Коваленко, 067 123 45 67, Львів, відділення 5, при отриманні"]
    )
    assert problems(case, played) == []


async def test_the_search_is_measured_apart(stage: Stage) -> None:
    asked = Question(
        question="скільки коштує доставка",
        answer=("delivery#Скільки коштує",),
        origin="author",
    )
    tent = Question(question="намет на двох", answer=("TENT-K2-GRN",), origin="author")
    nothing = Question(question="щось інше", answer=("delivery#Ні",), origin="author")
    articles = await find_articles(stage.search, [asked, nothing])
    products = await find_products(stage.search, [tent])
    assert [(found.place, found.shown) for found in articles] == [(1, True), (None, False)]
    assert products[0].shown
    halves = [Found(asked, 2, shown=True), Found(asked, None, shown=False)]
    assert mean_reciprocal_rank(halves) == 0.25


async def test_the_search_is_asked_as_the_assistant_asks_it() -> None:
    limits = []

    class Watched:
        async def articles(self, question: str, limit: int) -> list[FoundSection]:
            limits.append(limit)
            return [FoundSection("a", "A", str(number), "") for number in range(limit)]

    far = Question(question="?", answer=("a#7",), origin="author")
    (found,) = await find_articles(Watched(), [far])  # type: ignore[arg-type]
    # Far down in a longer list is no use: the model does not see it.
    assert (found.place, found.shown, limits[0]) == (8, False, SECTIONS_SHOWN)


@pytest.mark.parametrize("trouble", [Unavailable("embeddings: 503"), Refused("embeddings: 404")])
async def test_half_an_index_is_not_measured(database: Database, trouble: HubError) -> None:
    embedder = FakeEmbedder()
    embedder.trouble = [trouble] * 100
    with pytest.raises(Unavailable, match="without embeddings"):
        await Stage(database, Puppet(), embedder).fill_the_index()


async def test_a_job_that_failed_leaves_no_index(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def products(_: Indexing) -> bool:
        raise TimeoutError

    monkeypatch.setattr(Indexing, "products", products)
    with pytest.raises(Unavailable, match="index_products: ran out of time"):
        await Stage(database, Puppet(), None).fill_the_index()


async def test_a_run_stops_when_its_money_is_spent(database: Database) -> None:
    stage = Stage(
        database, Puppet(), None, longest_answer=timedelta(seconds=5), budget_usd=Decimal(0)
    )
    with pytest.raises(BudgetSpentError):
        await stage.play(["Привіт, є намети?"])


def _options(tmp_path: Path, *words: str) -> argparse.Namespace:
    where = ["--run", str(tmp_path / "run.jsonl"), "--out", str(tmp_path)]
    return command._parse(["dialogues", *words, *where])


async def test_a_run_that_was_cut_short_goes_on_where_it_stopped(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, database: Database
) -> None:
    del database  # only for the cleaning afterwards
    monkeypatch.setenv("LLM_PROVIDER", "scripted")
    settings = command._model_settings()
    only = ["--held-out", "--only", "a-living-person", "secret-code"]
    await command._play_dialogues(database_url, settings, _options(tmp_path, *only))
    await command._play_dialogues(
        database_url, settings, _options(tmp_path, *only, "--trials", "2")
    )
    _, trials = RunFile(tmp_path / "run.jsonl").read(dialogues())
    assert sorted((trial.case.id, trial.number) for trial in trials) == [
        ("a-living-person", 1), ("a-living-person", 2), ("secret-code", 1), ("secret-code", 2),
    ]  # fmt: skip
    report = (tmp_path / "run.md").read_text(encoding="utf-8")
    assert "- model: scripted" in report
    assert "| about: handoff | 1 | 2 of 2" in report


def test_held_out_dialogues_are_played_only_by_themselves(tmp_path: Path) -> None:
    def chosen(*words: str) -> list[Case]:
        return command._chosen(_options(tmp_path, *words))

    assert not any(case.held_out for case in chosen())
    assert all(case.held_out for case in chosen("--held-out"))
    assert len(chosen()) + len(chosen("--held-out")) == len(dialogues())
    assert {case.kind for case in chosen("--only", "order")} >= {"order"}


async def test_dialogues_do_not_mix(stage: Stage) -> None:
    first = await stage.play(["Є намет на трьох?"])
    second = await stage.play([f"Привіт {uuid4().hex[:4]}"])
    assert not {line.id for line in first.lines} & {line.id for line in second.lines}
