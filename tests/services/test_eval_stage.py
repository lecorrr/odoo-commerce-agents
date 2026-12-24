"""The stage of the evals, played with the stand-in model on a real database."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from commerce_hub.adapters.llm.scripted import ScriptedModel
from commerce_hub.contracts import Author, Handler, HandoffReason
from commerce_hub.errors import HubError, Refused, Unavailable
from commerce_hub.services.indexing import Indexing
from commerce_hub.store.database import Database
from evals.cases import dialogues
from evals.grading import problems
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


async def test_dialogues_do_not_mix(stage: Stage) -> None:
    first = await stage.play(["Є намет на трьох?"])
    second = await stage.play([f"Привіт {uuid4().hex[:4]}"])
    assert not {line.id for line in first.lines} & {line.id for line in second.lines}
