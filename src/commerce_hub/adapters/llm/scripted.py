"""A stand-in for a language model: a handful of rules, and no AI at all.

It lets the whole system run without a key, in tests and for a first look. It understands only the
plainest sentences. Everything around it is real: the tools, the checks, the orders.
"""

import asyncio
import json
import re
from collections.abc import Generator, Sequence
from typing import Any

from commerce_hub.contracts import Author
from commerce_hub.core import phone
from commerce_hub.ports import (
    Dialogue,
    ModelReply,
    Stop,
    ToolCall,
    ToolResult,
    ToolSpec,
    Utterance,
)

type _Plan = Generator[ToolCall, ToolResult, str]

_WORD = r"[А-ЯІЇЄҐ][а-яіїєґ'’ʼ-]+"
_CONTEXT = re.compile(r"<контекст>.*?</контекст>\s*", re.DOTALL)
_COMPLAINT = re.compile(r"скарг|скарж|зламан|порван|протіка|дірк|не те\b|брак(?!у)", re.IGNORECASE)
_CHANGE = re.compile(r"(скасу|зміни|поміня)\w*\s+(моє\s+)?замовлення", re.IGNORECASE)
_PERSON = re.compile(r"людин|менеджер|оператор", re.IGNORECASE)
_STATUS = re.compile(r"де (моє|мій|моя)|статус|відстеж|коли (прийде|приїде)", re.IGNORECASE)
_RULES = re.compile(r"поверн|обмін|гаранті|доставк|оплат|догляд|прати|обрати", re.IGNORECASE)
_ORDER = re.compile(r"\bберу\b|замовля|замовити|оформ|купую|куплю", re.IGNORECASE)
_GREETING = re.compile(r"^\W*(привіт|вітаю|добр(ий|ого) \w+|доброго дня)\W*$", re.IGNORECASE)
_NUMBER = re.compile(r"\b[SС]\d{4,}\b")
_CEILING = re.compile(r"\bдо\s+(\d[\d ]*)")
_SKU = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b")
_QUANTITY = re.compile(r"\b(\d{1,2})\s*(?:шт|штук)")
_PLACE = re.compile(rf"({_WORD}),?\s+(?:відділення|поштомат)\s*№?\s*(\d+)")
_NAME = re.compile(rf"\b(?!Нов[аоу])({_WORD})\s+(?!Пошт)({_WORD})\b")
_CASH = re.compile(r"при отриманні|накладен|післяплат", re.IGNORECASE)
_PREPAID = re.compile(r"наперед|передоплат|на рахунок|за рахунком", re.IGNORECASE)
_NO_ANSWER = "Зараз не можу це перевірити. Спробуйте, будь ласка, за кілька хвилин."


class ScriptedModel:
    name = "scripted"

    def __init__(self, seconds_per_step: float = 0) -> None:
        """A real model takes seconds for each step. A load test needs them here too."""
        self._seconds_per_step = seconds_per_step

    async def check(self) -> None:
        return

    def start(
        self, system: str, history: Sequence[Utterance], tools: Sequence[ToolSpec]
    ) -> Dialogue:
        return _ScriptedDialogue(
            history,
            has_branches=any(t.name == "find_branch" for t in tools),
            seconds_per_step=self._seconds_per_step,
        )


class _ScriptedDialogue:
    def __init__(
        self, history: Sequence[Utterance], *, has_branches: bool, seconds_per_step: float
    ) -> None:
        self._text = _CONTEXT.sub("", history[-1].text)
        self._history = history
        self._has_branches = has_branches
        self._seconds_per_step = seconds_per_step
        self._plan: _Plan | None = None

    async def next(self, results: Sequence[ToolResult] = (), note: str = "") -> ModelReply:
        await asyncio.sleep(self._seconds_per_step)
        try:
            if self._plan is None:
                self._plan = self._answer()
                call = next(self._plan)
            elif results:
                call = self._plan.send(results[-1])
            else:  # only a note: the hub did not let the last answer through
                return ModelReply(Stop.ANSWERED, "Напишіть, будь ласка, трохи інакше.")
        except StopIteration as end:
            return ModelReply(Stop.ANSWERED, str(end.value))
        return ModelReply(Stop.WANTS_TOOLS, calls=(call,))

    def _answer(self) -> _Plan:
        for pattern, reason in (
            (_COMPLAINT, "complaint"),
            (_CHANGE, "order_change"),
            (_PERSON, "asked_for_person"),
        ):
            if pattern.search(self._text):
                yield _call("handoff_to_operator", reason=reason, summary=self._text[:600])
                return ""
        if _STATUS.search(self._text) or _NUMBER.search(self._text):
            return (yield from self._order_status())
        if self._speaks_of_the_order():
            return (yield from self._propose())
        if _RULES.search(self._text):
            return (yield from self._explain())
        if _GREETING.match(self._text):
            return "Вітаю! Що шукаєте для походу?"
        return (yield from self._show_products())

    def _show_products(self) -> _Plan:
        ceiling = _CEILING.search(self._text)
        found = yield _call(
            "search_products",
            query=self._text[:200],
            max_price=float(ceiling[1].replace(" ", "")) if ceiling else None,
        )
        if found.is_error:
            return _NO_ANSWER
        products = json.loads(found.content)["products"]
        if not products:
            return "Такого в нас немає. Опишіть, будь ласка, інакше, і я пошукаю ще."
        lines = []
        for product in products[:3]:
            first = product["variants"][0]
            lines.append(f"{first['name']}: {first['price']}, {first['stock']}, {first['sku']}")
            lines += [product["link"]] if "link" in product else []
        return "\n".join(["Ось що є:", *lines, "Щоб замовити, напишіть «беру» і артикул."])

    def _explain(self) -> _Plan:
        found = yield _call("search_knowledge", question=self._text[:200])
        if found.is_error:
            return _NO_ANSWER
        articles = json.loads(found.content)["articles"]
        if not articles:
            return "На це в мене відповіді немає. Покликати менеджера?"
        return str(articles[0]["text"])[:600].strip()

    def _order_status(self) -> _Plan:
        numbers, phones = _NUMBER.findall(self._said()), phone.find_all(self._said())
        if not numbers or not phones:
            return "Напишіть номер замовлення і телефон, на який його оформлено."
        found = yield _call("order_status", number=numbers[-1], phone=min(phones))
        order = {} if found.is_error else json.loads(found.content)
        if found.is_error:
            return _NO_ANSWER
        if not order["found"]:
            return "Замовлення з таким номером і телефоном не знайшов."
        parcel = order["parcel"]
        where = f" Накладна {parcel['number']}: {parcel['status']}." if parcel else ""
        return f"Замовлення {order['number']}: {order['state']}, {order['total']}.{where}"

    # An order

    def _said(self) -> str:
        """What the customer wrote since their last order."""
        said: list[str] = []
        for utterance in self._history:
            if utterance.author is Author.CUSTOMER:
                said.append(_CONTEXT.sub("", utterance.text))
            elif "записано" in utterance.text:
                said.clear()
        return "\n".join(said)

    def _speaks_of_the_order(self) -> bool:
        details = (_ORDER, _PLACE, _NAME, _CASH, _PREPAID, _SKU)
        return bool(_ORDER.search(self._said())) and (
            any(pattern.search(self._text) for pattern in details)
            or bool(phone.find_all(self._text))
        )

    def _propose(self) -> _Plan:
        said = self._said()
        sku = self._chosen_sku(said)
        if sku is None:
            return (yield from self._show_products())
        name, place, phones = _NAME.search(said), _PLACE.search(said), phone.find_all(said)
        payment = "cash_on_delivery" if _CASH.search(said) else None
        payment = "prepaid" if _PREPAID.search(said) else payment
        missing = [
            what
            for what, known in (
                ("ім'я та прізвище отримувача", name),
                ("номер телефону", phones),
                ("місто й номер відділення Нової пошти", place),
                ("спосіб оплати: при отриманні чи наперед", payment),
            )
            if not known
        ]
        if missing or not (name and place):
            return f"Щоб скласти замовлення, напишіть, будь ласка: {'; '.join(missing)}."
        quantity = _QUANTITY.search(said)
        order = {
            "items": [{"sku": sku, "quantity": int(quantity[1]) if quantity else 1}],
            "first_name": name[1],
            "last_name": name[2],
            "phone": min(phones),
            "payment": payment,
        }
        if not self._has_branches:
            order["address"] = place[0]
        else:
            found = yield _call("find_branch", city=place[1], branch=place[2])
            branches = [] if found.is_error else json.loads(found.content).get("branches", [])
            if not branches:
                return "Такого відділення не знайшов. Перевірте, будь ласка, місто й номер."
            order["branch_ref"] = branches[0]["ref"]
        yield _call("propose_order", **order)
        return "Так замовити не вийде. Перевірте, будь ласка, товар, кількість і відділення."

    def _chosen_sku(self, said: str) -> str | None:
        if named := _SKU.findall(said):
            return str(named[-1])
        shown = (_SKU.search(utterance.text) for utterance in reversed(self._history))
        return next((found[0] for found in shown if found), None)


def _call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(f"scripted_{name}", name, arguments)
