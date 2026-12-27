"""One answer of the assistant: a model that asks for tools, inside limits that code sets."""

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from commerce_hub.contracts import Author, Channel, HandoffReason, Message, Proposal
from commerce_hub.core import letters, phone
from commerce_hub.core.guard import Evidence, unsupported
from commerce_hub.core.language import is_russian, speaks_of_language
from commerce_hub.core.masking import mask, mask_values
from commerce_hub.core.plaintext import plain, without_excuse
from commerce_hub.core.prompt import Prompt, from_the_hub, with_context, without_context_tags
from commerce_hub.ports import (
    Dialogue,
    LanguageModel,
    ModelReply,
    Stop,
    ToolCall,
    ToolResult,
    Usage,
    Utterance,
)
from commerce_hub.services.tools import Desktop, HandOver, Tools

_STEPS = 7
_LONGEST_IN_TRACE = 1500
_FROM_A_PERSON = "[менеджер]"
# What the assistant itself said earlier may be repeated for this long. Then it looks again.
_STAYS_TRUE = timedelta(minutes=30)

_OPENING = from_the_hub("Клієнт відкрив розмову.")
_LAST_STEP = from_the_hub("Більше нічого не шукай. Відповідай клієнтові тим, що вже знаєш.")
_TOO_LONG = from_the_hub("Відповідь обірвалась, бо задовга. Дай коротку: два-чотири речення.")
_EMPTY = from_the_hub("Відповідь порожня. Напиши її клієнтові.")
_IN_UKRAINIAN = from_the_hub(
    "Клієнт цієї відповіді не побачив. Іншої мови він не просив, тож напиши те саме українською."
)


@dataclass(frozen=True, slots=True)
class Reply:
    text: str


type Outcome = Reply | Proposal | HandOver


@dataclass(frozen=True, slots=True)
class Question:
    conversation_id: UUID
    channel: Channel
    before: tuple[Message, ...]  # of this episode, oldest first, without what is asked now
    asked: tuple[Message, ...]  # the customer's messages that nobody has answered
    now: datetime  # by the clock of the shop's city
    last_order: str | None = None
    customer_phone: str | None = None

    def history(self, linked: Sequence[str] = ()) -> list[Utterance]:
        """The model reads it as a conversation that the customer began and that ends with them."""
        known = {"Останнє замовлення в цій розмові": self.last_order} if self.last_order else {}
        if linked:
            known["Товари за посиланнями в розмові"] = "; ".join(linked)
        question = "\n".join(message.text for message in self.asked)
        said = [Utterance(Author.CUSTOMER, _OPENING), *map(_utterance, self.before)]
        if self.before and self.before[0].author is Author.CUSTOMER:
            del said[0]
        return _joined(
            [
                *said,
                Utterance(Author.CUSTOMER, with_context(question, self.now, self.channel, known)),
            ]
        )

    def evidence(self) -> Evidence:
        collected = Evidence(today=self.now.date(), last_order=self.last_order)
        for message in (*self.before, *self.asked):
            if message.author is Author.CUSTOMER:
                collected.add_customer_text(message.text)
            elif message.author is Author.OPERATOR or self.now - message.created_at < _STAYS_TRUE:
                collected.add_text(message.text)
            else:
                collected.add_names(message.text)
        return collected

    def phones(self) -> frozenset[str]:
        """The numbers that the customer gave themselves."""
        written = {
            number
            for message in (*self.before, *self.asked)
            if message.author is Author.CUSTOMER
            for number in phone.find_all(message.text)
        }
        return frozenset(written | ({self.customer_phone} if self.customer_phone else set()))

    def is_wrong_language(self, text: str) -> bool:
        """Shops in Ukraine answer in Ukrainian until the customer asks for another language.

        Whether a customer who speaks of the language did ask for one is left to the model.
        """
        said = (*self.before, *self.asked)
        return is_russian(text) and not any(
            message.author is Author.CUSTOMER and speaks_of_language(message.text)
            for message in said
        )


@dataclass(slots=True)
class Record:
    """What happened on the way to an answer. It is kept when there was no answer, too."""

    steps: list[dict[str, Any]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


class Assistant:
    def __init__(self, model: LanguageModel, prompt: Prompt, tools: Tools) -> None:
        self._model = model
        self._prompt = prompt
        self._tools = tools

    @property
    def model(self) -> str:
        return self._model.name

    @property
    def prompt_version(self) -> str:
        return self._prompt.version

    async def answer(self, question: Question, record: Record) -> Outcome:
        """The model proposes, and code decides what of it reaches the customer."""
        linked = await self._tools.linked(
            message.text for message in (*question.before, *question.asked)
        )
        evidence = question.evidence()
        evidence.add_names(self._prompt.text)  # the address of the shop's site is in it
        for product in linked:
            evidence.add_text(product)
        desktop = Desktop(question.conversation_id, question.phones(), evidence)
        dialogue = self._model.start(self._prompt.text, question.history(linked), self._tools.specs)
        results: list[ToolResult] = []
        note = ""
        unknown: list[str] = []
        corrected = False
        for step in range(1, _STEPS + 1):
            reply = await _ask(dialogue, results, note, record)
            results, note = [], ""
            if reply.stop is Stop.REFUSED:
                return Reply(letters.cannot_help())
            if reply.stop is Stop.WANTS_TOOLS:
                results = [await self._use(call, desktop, record) for call in reply.calls]
                if desktop.outcome:
                    return desktop.outcome
                note = _LAST_STEP if step == _STEPS - 1 else ""
                continue
            text = without_excuse(plain(reply.text)) if corrected else plain(reply.text)
            unknown = unsupported(text, evidence)
            is_right = reply.stop is Stop.ANSWERED and text and not unknown
            if is_right and (corrected or not question.is_wrong_language(text)):
                return Reply(text)
            why = "it is in Russian" if is_right else mask_values(unknown or reply.stop.value)
            record.steps.append({"held_back": why})
            if corrected:
                break
            corrected = True
            note = _IN_UKRAINIAN if is_right else _correction(reply, unknown)
        return HandOver(HandoffReason.ASSISTANT_FAILED, _why(unknown))

    async def _use(self, call: ToolCall, desktop: Desktop, record: Record) -> ToolResult:
        started = time.monotonic()
        result = await self._tools.run(call, desktop)
        record.steps.append(
            {
                "tool": call.name,
                "arguments": mask_values(call.arguments),
                "result": mask(result.content)[:_LONGEST_IN_TRACE],
                "is_error": result.is_error,
                "ms": _ms_since(started),
            }
        )
        return result


async def _ask(
    dialogue: Dialogue, results: Sequence[ToolResult], note: str, record: Record
) -> ModelReply:
    started = time.monotonic()
    reply = await dialogue.next(results, note)
    record.usage += reply.usage
    record.steps.append(
        {"model": reply.stop.value, "text": mask(reply.text), "ms": _ms_since(started)}
    )
    return reply


def _correction(reply: ModelReply, unknown: Sequence[str]) -> str:
    if reply.stop is Stop.CUT:
        return _TOO_LONG
    if not unknown:
        return _EMPTY
    named = "», «".join(unknown)
    return from_the_hub(
        "Клієнт цієї відповіді не побачив і про це зауваження не знає. Ні інструменти, ні розмова "
        f"не підтверджують «{named}». Ціни й наявність дає search_products, суми calculate_order "
        "(місто не обов'язкове), правила магазину search_knowledge, менеджера кличе "
        "handoff_to_operator. Виклич потрібний інструмент або напиши відповідь заново, без цього."
    )


def _why(unknown: Sequence[str]) -> str:
    if unknown:
        return f"Помічник не зміг підтвердити даними магазину: {', '.join(unknown)}."
    return "Помічник не дійшов до відповіді."


def _utterance(message: Message) -> Utterance:
    if message.author is Author.OPERATOR:
        return Utterance(Author.ASSISTANT, f"{_FROM_A_PERSON} {message.text}")
    if message.author is Author.CUSTOMER:
        return Utterance(Author.CUSTOMER, without_context_tags(message.text))
    return Utterance(Author.ASSISTANT, message.text)


def _joined(said: Sequence[Utterance]) -> list[Utterance]:
    """Providers want the two sides to take turns."""
    joined: list[Utterance] = []
    for utterance in said:
        if joined and joined[-1].author is utterance.author:
            joined[-1] = Utterance(utterance.author, f"{joined[-1].text}\n{utterance.text}")
        else:
            joined.append(utterance)
    return joined


def _ms_since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)
