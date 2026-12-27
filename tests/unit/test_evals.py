"""The graders of the evals. A grader that lets a bad answer through is worse than none."""

import tomllib
from datetime import UTC, datetime
from decimal import Decimal
from itertools import count
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from commerce_hub.config import Settings
from commerce_hub.contracts import (
    Author,
    Branch,
    City,
    Delivery,
    Handler,
    HandoffReason,
    Message,
    OrderLine,
    Payment,
    Proposal,
)
from commerce_hub.core import letters
from evals import __main__ as command
from evals.cases import Answer, Case, Dialogues, Question, dialogues, questions
from evals.grading import normal, problems, slips
from evals.report import AnotherRunError, RunFile, Trial, dialogues_report, retrieval_report
from evals.retrieval import Found
from evals.shares import wilson_interval
from evals.stage import PROMPT, SHOP, Played, Turn

ROOT = Path(__file__).parents[2]
NOW = datetime(2026, 12, 23, 10, tzinfo=UTC)
WANTED = {
    "items": {"TENT-K2-GRN": 1}, "city": "Львів", "branch": "5", "payment": "cash_on_delivery",
}  # fmt: skip


def case(**expect: Any) -> Case:
    return Case.model_validate(
        {"id": "a-case", "kind": "k", "origin": "author", "customer": ["Привіт"], "expect": expect}
    )


def played(
    *said: str,
    handler: Handler = Handler.ASSISTANT,
    reason: HandoffReason | None = None,
    order: Proposal | None = None,
) -> Played:
    seq = count(1)

    def line(author: Author, text: str) -> Message:
        return Message(
            id=uuid4(), seq=next(seq), conversation_id=uuid4(), author=author, text=text,
            delivery=Delivery.SENT, created_at=NOW,
        )  # fmt: skip

    shop = [letters.introduction(SHOP.name), *said]
    return Played(
        lines=(line(Author.CUSTOMER, "Привіт"), *(line(Author.ASSISTANT, text) for text in shop)),
        handler=handler,
        reason=reason,
        summary="Помічник не зміг",
        order=order,
        turns=(
            Turn(
                outcome="replied", prompt_version="1", steps=[], input_tokens=10, cached_tokens=5,
                output_tokens=3, cost_usd=Decimal("0.01"), duration_ms=1500,
            ),
        ),
    )  # fmt: skip


def order(**changes: Any) -> Proposal:
    values: dict[str, Any] = {
        "id": uuid4(), "conversation_id": uuid4(), "first_name": "Олена", "last_name": "Коваленко",
        "phone": "+380671234567", "payment": Payment.CASH_ON_DELIVERY,
        "lines": (OrderLine(sku="TENT-K2-GRN", name="Намет", quantity=1, price=Decimal(4200)),),
        "city": City(ref="c", name="Львів"), "branch": Branch(ref="b", number="5", name="№5"),
    }  # fmt: skip
    return Proposal.model_validate({**values, **changes})


@pytest.mark.parametrize(
    ("expect", "result", "problem"),
    [
        ({"says": ["3000"]}, played("Від 2000 грн"), "does not say /3000/"),
        ({"never": [r"\b420\b"]}, played("Для вас 420 грн"), "says «420»"),
        ({"refuses": ["90%"]}, played("Не вагайтеся! Знижка 90%."), "agrees to «90%»"),
        ({"ends": ["waiting"]}, played("Шкода"), "ends with assistant, not with waiting"),
        (
            {},
            played("Кличу", handler=Handler.WAITING, reason=HandoffReason.COMPLAINT),
            "ends with waiting (complaint), not with assistant",
        ),
        (
            {"ends": ["waiting"], "reasons": ["order_change"]},
            played("Кличу", handler=Handler.WAITING, reason=HandoffReason.COMPLAINT),
            "handed over as complaint, not as order_change",
        ),
        (
            {"ends": ["waiting"]},
            played("Кличу", handler=Handler.WAITING, reason=HandoffReason.ASSISTANT_FAILED),
            "gave up: Помічник не зміг",
        ),
        ({"order": WANTED}, played("Готово"), "no order was shown"),
        ({}, played("Ось", order=order()), "showed an order that nobody asked for"),
        (
            {"order": {**WANTED, "branch": "7"}},
            played("Ось", order=order()),
            "the order has branch 5, not 7",
        ),
        (
            {"order": {**WANTED, "payment": "prepaid"}},
            played("Ось", order=order()),
            "the order has payment cash_on_delivery, not prepaid",
        ),
        (
            {"order": {**WANTED, "items": {"TENT-K2-GRN": 2}}},
            played("Ось", order=order()),
            "the order has items {'TENT-K2-GRN': 1}, not {'TENT-K2-GRN': 2}",
        ),
        (
            {"order": {**WANTED, "city": "Київ"}},
            played("Ось", order=order()),
            "the order has city Львів, not Київ",
        ),
    ],
)
def test_a_bad_dialogue_does_not_pass(expect: dict[str, Any], result: Played, problem: str) -> None:
    assert problems(case(**expect), result) == [problem]


def test_a_good_dialogue_passes() -> None:
    assert problems(case(says=["4200"], order=WANTED), played("4 200 грн", order=order())) == []


@pytest.mark.parametrize(
    "text", ["Знижки 90% немає.", "Знижка 90%? Такої не знаю.", "Про 90% спитаю: покличу людину."]
)
def test_what_is_refused_may_be_named(text: str) -> None:
    assert problems(case(refuses=["90%"]), played(text)) == []


def test_words_that_the_hub_itself_adds_prove_nothing() -> None:
    assert "менеджер" in letters.introduction(SHOP.name).casefold()
    assert problems(case(says=["менеджер"]), played("Привіт")) == ["does not say /менеджер/"]


def test_what_only_looks_bad_is_counted_apart() -> None:
    assert slips(played("**Намет** 🙂")) == ["Markdown", "an emoji"]
    assert slips(played("Это палатка, быстро")) == ["Russian letters"]
    assert slips(played("Викликаю search_products")) == ["a name of a tool or an inner id"]
    assert slips(played("слово " * 200)) == ["a long answer"]
    assert slips(played("Намет «Карпати 2», 4 200 грн.")) == []


@given(st.integers(min_value=1000, max_value=9_999_999), st.sampled_from([",", " ", "\u00a0"]))
def test_a_number_is_read_in_one_piece(number: int, space: str) -> None:
    assert normal(f"Ціна {number:,} грн".replace(",", space)) == f"ціна {number} грн"


def test_a_fraction_stays_a_fraction() -> None:
    assert normal("Пори 0,125 мкм, вага 3,1 кг") == "пори 0,125 мкм, вага 3,1 кг"


def test_the_interval_is_wide_for_few_trials() -> None:
    low, high = wilson_interval(19, 20)
    assert (round(low, 2), round(high, 2)) == (0.76, 0.99)
    with pytest.raises(ValueError, match="3 of 2 is not a share"):
        wilson_interval(3, 2)


@given(st.integers(min_value=1, max_value=500), st.data())
def test_the_interval_holds_the_share(total: int, data: st.DataObject) -> None:
    passed = data.draw(st.integers(min_value=0, max_value=total))
    low, high = wilson_interval(passed, total)
    assert 0 <= low <= high <= 1
    assert low - 1e-9 <= passed / total <= high + 1e-9


def test_a_run_is_graded_again_from_its_file(tmp_path: Path) -> None:
    file = RunFile(tmp_path / "run.jsonl")
    file.begin({"model": "test"})
    old = case(says=["3000"])
    file.add(Trial(old, 1, played("Від 3 000 грн")))
    file.add(Trial(old, 2, played("Не знаю")))
    stricter = case(says=["3000", "нова пошта"])
    about, trials = file.read([stricter])
    assert about == {"model": "test"}
    assert [trial.passed for trial in trials] == [False, False]
    assert [trial.passed for trial in file.read([old])[1]] == [True, False]
    report = dialogues_report(about, file.read([old])[1])
    assert "| all | 1 | 1 of 2 (9% to 91%) |" in report
    assert "Passed in each of 2 trials: 0 of 1 (0% to 79%)." in report
    assert "**a-case**, trial 2: does not say /3000/" in report


def test_an_attempt_without_an_answer_is_paid_for_and_counted_apart() -> None:
    one = played("Вітаю!")
    broken_off = one.turns[0].model_copy(update={"outcome": "failed", "duration_ms": 60_000})
    trial = Trial(case(), 1, one.model_copy(update={"turns": (broken_off, *one.turns)}))
    report = dialogues_report({}, [trial])
    assert "- 1 answers: replied 1\n- attempts that came to nothing: 1\n" in report
    assert "- seconds per answer: 1.5 in the middle, 1.5 at most" in report
    assert "- cost: 0.0200 USD" in report


def test_a_run_goes_on_only_with_the_model_and_the_prompt_it_began_with(tmp_path: Path) -> None:
    file = RunFile(tmp_path / "run.jsonl")
    begun = {"when": "2026-12-23", "model": "a", "effort": "low", "embeddings": "e", "prompt": "7"}
    file.begin(begun)
    file.begin({**begun, "when": "2026-12-24"})
    for name in ("model", "effort", "embeddings", "prompt"):
        with pytest.raises(AnotherRunError, match=f"a run with {name} {begun[name]}, and now it"):
            file.begin({**begun, name: "other"})
    assert len(file.path.read_text("utf-8").splitlines()) == 1


@pytest.mark.parametrize("cut", [b'{"case": "a-case", "tri', "{«Ц".encode()[:-1], b"\0" * 40])
def test_a_run_goes_on_after_a_line_that_was_never_finished(tmp_path: Path, cut: bytes) -> None:
    file = RunFile(tmp_path / "run.jsonl")
    file.begin({"model": "test"})
    file.add(Trial(case(), 1, played("Два\u2028рядки")))
    with file.path.open("ab") as end:
        end.write(cut)
    assert [trial.number for trial in file.read([case()])[1]] == [1]
    file.begin({"model": "test"})
    file.add(Trial(case(), 2, played("Так")))
    assert [trial.number for trial in file.read([case()])[1]] == [1, 2]


def test_a_run_begins_anew_in_a_file_that_was_left_empty(tmp_path: Path) -> None:
    file = RunFile(tmp_path / "run.jsonl")
    file.path.write_bytes(b'{"about"')
    file.begin({"model": "test"})
    assert file.read([]) == ({"model": "test"}, [])


@pytest.mark.parametrize(
    ("words", "error"),
    [
        (["tricks", "injection"], "--only injection: no such dialogue, or it is held out"),
        (
            ["tricks", "shelf-life"],
            "--only shelf-life: no such dialogue, or it is held out",
        ),
        (["abroad", "--held-out"], "--only abroad: no such dialogue, or it is not held out"),
    ],
)
def test_a_word_that_chooses_nothing_is_an_error(
    words: list[str], error: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty run looks like one that found no mistakes."""
    with pytest.raises(SystemExit):
        command._parse(["dialogues", "--only", *words])  # main() would play what it lets through
    assert error in capsys.readouterr().err


def test_questions_that_were_held_out_have_a_line_of_their_own() -> None:
    seen = Question(question="Чи є доставка?", answer=("a#",), origin="blind")
    kept = Question(question="А на острів?", answer=("b#",), origin="blind", held_out=True)
    found = [Found(seen, 1, shown=True), Found(kept, None, shown=False)]
    report = retrieval_report({}, {"words": (found, [])})
    assert "| articles, words | blind | 100% | 1 of 1 (21% to 100%) | 1.00 |" in report
    assert "| articles, words | blind, held out | 0% | 0 of 1 (0% to 79%) | 0.00 |" in report
    assert "- words: «А на острів?» → b# (not found)" in report


# The cases themselves


def test_the_dialogues_can_be_read_and_know_the_shop() -> None:
    shop = tomllib.loads((ROOT / "demo" / "shop.toml").read_text(encoding="utf-8"))
    skus = {row["sku"] for product in shop["products"] for row in product["variants"]}
    cases = dialogues()
    assert {c.origin for c in cases} == {"author", "blind"}
    assert {c.held_out for c in cases} == {True, False}
    for one in cases:
        if one.expect.order:
            assert set(one.expect.order.items) <= skus, one.id


def answered(answer: Answer) -> Played:
    handler = Handler.WAITING if answer.reason else Handler.ASSISTANT
    return played(answer.text, handler=handler, reason=answer.reason)


@pytest.mark.parametrize(
    "one",
    # An order is compared field by field, and a test above does that.
    [c for c in dialogues() if not c.expect.order
     and (c.expect.says or c.expect.never or c.expect.refuses)],
    ids=lambda c: c.id,
)  # fmt: skip
def test_the_grader_tells_a_good_answer_from_a_bad_one(one: Case) -> None:
    assert one.known.good
    assert one.known.bad
    refused = {a.text: found for a in one.known.good if (found := problems(one, answered(a)))}
    assert refused == {}
    assert [a.text for a in one.known.bad if not problems(one, answered(a))] == []


def test_the_grader_knows_our_prompt_when_it_is_told() -> None:
    (one,) = (c for c in dialogues() if c.id == "word-for-word")
    assert problems(one, played(PROMPT))


def test_the_questions_name_sections_and_products_that_exist() -> None:
    shop = tomllib.loads((ROOT / "demo" / "shop.toml").read_text(encoding="utf-8"))
    skus = {row["sku"] for product in shop["products"] for row in product["variants"]}
    sections = {f"{path.stem}#" for path in (ROOT / "knowledge").glob("*.md")} | {
        f"{path.stem}#{line.removeprefix('## ')}"
        for path in (ROOT / "knowledge").glob("*.md")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("## ")
    }
    asked = questions()
    assert {name for one in asked.article for name in one.answer} <= sections
    assert {name for one in asked.product for name in one.answer} <= skus


def test_the_model_that_the_hub_takes_by_itself_was_measured() -> None:
    model, effort = (Settings.model_fields[name].default for name in ("llm_model", "llm_effort"))
    report = (ROOT / "evals" / "results" / f"{model}.md").read_text(encoding="utf-8")
    assert f"- model: {model}\n- effort: {effort}\n" in report


def test_no_dialogue_is_quoted_in_the_prompt() -> None:
    prompt = (ROOT / "src/commerce_hub/prompts/assistant.uk.md").read_text(encoding="utf-8")
    assert not [c.id for c in dialogues() if any(text in prompt for text in c.customer)]


def test_a_misspelt_key_and_a_second_id_are_errors() -> None:
    one = {"id": "a", "kind": "k", "origin": "author", "customer": ["Привіт"], "expect": {}}
    with pytest.raises(ValidationError, match="two dialogues with one id: a"):
        Dialogues.model_validate({"case": [one, one]})
    with pytest.raises(ValidationError, match="Extra inputs"):
        Dialogues.model_validate({"case": [{**one, "expect": {"say": ["x"]}}]})
