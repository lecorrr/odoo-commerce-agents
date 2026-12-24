"""The graders of the evals. A grader that lets a bad answer through is worse than none."""

import tomllib
from pathlib import Path

import pytest
from pydantic import ValidationError

from evals.cases import Dialogues, dialogues, questions

ROOT = Path(__file__).parents[2]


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
