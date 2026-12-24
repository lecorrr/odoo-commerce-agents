"""The graders of the evals. A grader that lets a bad answer through is worse than none."""

import tomllib
from datetime import UTC, datetime
from decimal import Decimal
from itertools import count
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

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
from evals.cases import Dialogues, dialogues, questions
from evals.stage import SHOP, Played, Turn

ROOT = Path(__file__).parents[2]
NOW = datetime(2026, 12, 23, 10, tzinfo=UTC)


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


def test_no_dialogue_is_quoted_in_the_prompt() -> None:
    prompt = (ROOT / "src/commerce_hub/prompts/assistant.uk.md").read_text(encoding="utf-8")
    assert not [c.id for c in dialogues() if any(text in prompt for text in c.customer)]


def test_a_misspelt_key_and_a_second_id_are_errors() -> None:
    one = {"id": "a", "kind": "k", "origin": "author", "customer": ["Привіт"], "expect": {}}
    with pytest.raises(ValidationError, match="two dialogues with one id: a"):
        Dialogues.model_validate({"case": [one, one]})
    with pytest.raises(ValidationError, match="Extra inputs"):
        Dialogues.model_validate({"case": [{**one, "expect": {"say": ["x"]}}]})
