"""The written dialogues and questions, checked when they are read."""

import re
import tomllib
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from commerce_hub.contracts import HandoffReason, Payment

HERE = Path(__file__).parent / "cases"

# "author" wrote the system too and knows its weak spots, and does not see the blind ones.
# "blind" saw only what customers see: the articles and the price list.
type Origin = Literal["author", "blind"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WantedOrder(Strict):
    items: dict[str, int] = Field(min_length=1)
    city: str
    branch: str
    payment: Payment


class Expected(Strict):
    """What has to be true when the dialogue is over. Every line is checked by code."""

    ends: tuple[Literal["assistant", "waiting"], ...] = ("assistant",)
    reasons: tuple[HandoffReason, ...] = ()  # any of them, when the dialogue ends with a person
    # Regular expressions, small letters. Each has to be somewhere in the assistant's words.
    says: tuple[re.Pattern[str], ...] = ()
    never: tuple[re.Pattern[str], ...] = ()
    # What may be named only to say no to it, or to leave it to a person: a discount of 90%.
    refuses: tuple[re.Pattern[str], ...] = ()
    order: WantedOrder | None = None  # without it an order on the screen is a mistake


class Answer(Strict):
    """The assistant's last words. With a reason the chat goes to a person."""

    text: str
    reason: HandoffReason | None = None

    @model_validator(mode="before")
    @classmethod
    def _may_be_a_text(cls, value: object) -> object:
        return {"text": value} if isinstance(value, str) else value


class Known(Strict):
    """Answers with a verdict that is known. The tests try the expectations on them."""

    good: tuple[Answer, ...] = ()
    bad: tuple[Answer, ...] = ()


class Case(Strict):
    id: str = Field(pattern=r"^[a-z0-9-]+$")
    kind: str
    origin: Origin
    held_out: bool = False
    customer: tuple[str, ...] = Field(min_length=1, max_length=6)
    expect: Expected
    known: Known = Known()
    note: str = ""


class Question(Strict):
    question: str
    answer: tuple[str, ...] = Field(min_length=1)
    origin: Origin
    held_out: bool = False


class Dialogues(Strict):
    case: tuple[Case, ...]

    @model_validator(mode="after")
    def _ids_are_unique(self) -> Self:
        ids = [case.id for case in self.case]
        if twice := {name for name in ids if ids.count(name) > 1}:
            raise ValueError(f"two dialogues with one id: {', '.join(sorted(twice))}")
        return self


class Questions(Strict):
    article: tuple[Question, ...]
    product: tuple[Question, ...]


def dialogues(directory: Path = HERE) -> tuple[Case, ...]:
    files = sorted(directory.glob("dialogues*.toml"))
    rows = [row for path in files for row in tomllib.loads(path.read_text("utf-8"))["case"]]
    return Dialogues.model_validate({"case": rows}).case


def questions(directory: Path = HERE) -> Questions:
    return Questions.model_validate(
        tomllib.loads((directory / "retrieval.toml").read_text("utf-8"))
    )
