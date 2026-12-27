"""The stage of the evals, played with the stand-in model on a real database."""

import argparse
import signal
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

import evals.__main__ as command
from commerce_hub.adapters.llm.scripted import ScriptedModel
from commerce_hub.contracts import Author, Handler, HandoffReason
from commerce_hub.core import backoff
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
from tests.http_stub import HttpStub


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


@pytest.fixture
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backoff, "delay", lambda *_: 0.0)
    monkeypatch.setattr(command, "_PAUSE_SECONDS", 0.0)


async def test_a_busy_service_gets_the_time_that_it_asked_for(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backoff, "delay", lambda *_: 0.3)
    model = Puppet()
    model.script.append(Unavailable("OpenAI: 429"))
    model.says("Вітаю!")
    started = time.monotonic()
    played = await Stage(database, model, None).play(["Привіт"])
    assert time.monotonic() - started >= 0.3
    assert [turn.outcome for turn in played.turns] == ["failed", "replied"]


@pytest.mark.usefixtures("no_pause")
async def test_what_the_service_did_is_not_blamed_on_the_answers(database: Database) -> None:
    model = Puppet()
    stage = Stage(database, model, None)
    model.script += [Unavailable("OpenAI: 429"), Unavailable("OpenAI: 503")]
    with pytest.raises(Unavailable, match="503"):
        await stage.play(["Привіт"])
    model.script += [Refused("OpenAI: no money"), Refused("OpenAI: no money")]
    with pytest.raises(Refused, match="no money"):
        await stage.play(["Є намет?"])


async def test_a_dialogue_that_alone_is_refused_counts(database: Database) -> None:
    model = Puppet()
    model.script.append(Refused("OpenAI: 400"))
    model.says("Вітаю!")
    played = await Stage(database, model, None).play(["Є намет?"])
    assert played.reason is HandoffReason.ASSISTANT_FAILED
    assert model.histories[-1][-1].text.endswith("Привіт")


@pytest.mark.usefixtures("no_pause")
async def test_an_answer_that_comes_too_late_is_a_bad_one(database: Database) -> None:
    slow = ScriptedModel(seconds_per_step=60)
    stage = Stage(database, slow, None, longest_answer=timedelta(seconds=0.05))
    assert (await stage.play(["Привіт"])).reason is HandoffReason.ASSISTANT_FAILED


@pytest.mark.usefixtures("no_pause")
async def test_a_dialogue_that_was_broken_off_begins_again(database: Database) -> None:
    case = next(case for case in dialogues() if len(case.customer) == 1)
    model = Puppet()
    model.script += [Unavailable("OpenAI: 429")] * 4
    model.says("Вітаю!")
    played = await command._patiently(Stage(database, model, None), case)
    assert [turn.outcome for turn in played.turns] == ["replied"]
    model.script += [Unavailable("OpenAI: 429")] * 10
    with pytest.raises(Unavailable, match="429"):
        await command._patiently(Stage(database, model, None), case)
    assert model.script == []


@pytest.fixture
def run(
    stub: HttpStub, database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[..., int]]:
    """The command itself, with a model that the stub plays. It gives the exit code."""
    environment = {
        "TEST_DATABASE_URL": database_url, "LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-6-luna",
        "LLM_BASE_URL": stub.url, "OPENAI_API_KEY": "our-key", "EMBEDDINGS_BASE_URL": "",
        "EMBEDDINGS_MODEL": "",
    }  # fmt: skip
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(command, "ROOT", tmp_path)
    handler = signal.getsignal(signal.SIGTERM)
    yield lambda *words: command.main(["dialogues", *words, "--out", str(tmp_path)])
    signal.signal(signal.SIGTERM, handler)


def test_a_key_that_is_refused_stops_the_run(
    run: Callable[..., int], stub: HttpStub, capsys: pytest.CaptureFixture[str]
) -> None:
    stub.pages["/responses"] = (401, {"error": {"message": "Incorrect API key"}})
    assert run() == 1
    said = capsys.readouterr()
    assert "Incorrect API key" in said.err
    assert "The same command goes on from here." in said.err
    assert "holds no dialogue yet" in said.out
    assert len(stub.requests) <= 2 * 4  # those that had begun, and not all of them


def test_the_budget_is_for_the_whole_run(
    run: Callable[..., int], stub: HttpStub, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    said = {
        "type": "message", "id": "m", "role": "assistant", "status": "completed",
        "content": [{"type": "output_text", "text": "Вітаю!", "annotations": []}],
    }  # fmt: skip
    answer = {
        "id": "r", "object": "response", "created_at": 1, "status": "completed", "model": "m",
        "output": [said], "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "usage": {
            "input_tokens": 1000, "output_tokens": 0, "total_tokens": 1000,
            "input_tokens_details": {"cached_tokens": 0},
        },
    }  # fmt: skip
    stub.pages["/responses"] = (200, answer)
    first, second = [case.id for case in dialogues() if len(case.customer) == 1][:2]
    assert run("--budget", "0.0001", "--only", first) == 0  # one answer costs just that
    asked = len(stub.requests)
    assert run("--budget", "0.0001", "--only", second) == 1
    assert "the budget is spent" in capsys.readouterr().err
    assert len(stub.requests) == asked
    (file,) = (tmp_path / "evals" / "runs").iterdir()
    assert file.name.endswith("-gpt-6-luna.jsonl")
    assert (tmp_path / f"{file.stem}.md").exists()


def test_a_missing_setting_is_named_without_the_values(
    run: Callable[..., int], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("EMBEDDINGS_MODEL", "text-embedding-3-small")
    assert run() == 1
    said = capsys.readouterr().err
    assert "EMBEDDINGS_BASE_URL" in said
    assert "our-key" not in said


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
