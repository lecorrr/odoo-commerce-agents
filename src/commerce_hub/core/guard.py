"""What the assistant may not say on its own.

A model that did not look something up can still sound sure of it. Here a reply is compared with
what the tools returned and what was said before. A price, a term, a code or a promise that nothing
confirms stops the reply before the customer sees it.

What it cannot see is a right number in a wrong place, unless it is a price. The guarantee of a tent
told about a stove goes through, and so does wrong advice without a number. The evals look for
those.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from commerce_hub.core.claims import (
    Claim,
    Fact,
    Kind,
    Sentence,
    around,
    bare_sums,
    clause_of,
    days_of_any_month,
    lone_units,
    money,
    numbers_in,
    read,
    squeezed,
    terms_named_by,
)

_DELIVERY = r"достав|відправ|пересил|надсил|надішл|привез|отправ|deliver|shipp"
_STORAGE = r"зберіга|хранит|storage"
_EXCHANGE = r"поверн|обмін|возврат|верн[её]|обмен|return|refund|exchange"
_WARRANTY = r"гарант|ремонт|лагод|дефект|warrant|guarant|repair"
# What the shop owes the customer. Such a term has to come from the shop itself.
_DUTY = re.compile(
    rf"{_DELIVERY}|{_STORAGE}|{_EXCHANGE}|{_WARRANTY}|\bвід дня\b|приїде|прибуде|отримаєте"
    r"|відкла[дс]|резерв",
    re.IGNORECASE,
)
# «Ні, знижки 50% немає»: a refusal repeats the words of the customer.
_DENIAL = re.compile(r"\b(?:не|ні|немає|нема|нет|not?)\b", re.IGNORECASE)
# «Не можу гарантувати, що привеземо до 12 січня»: this refusal reaches over its comma.
_CANNOT_SAY = re.compile(
    r"\bне (?:знаю|гарантую|обіцяю|(?:можу|можемо)\b[^,.!?\n]{0,12}\b(?:гарант|обіця|сказа|підтв))"
    r"[^,.!?\n]{0,25}, (?:що|чи)\b[^,;:.!?\n]*$",
    re.IGNORECASE,
)
_IF = re.compile(r"\b(?:чи|якщо|если|if|whether)\b", re.IGNORECASE)
_TRIP = re.compile(r"\b(?:похід|поход|маршрут|подорож|мандр|trip|hike)", re.IGNORECASE)
_BUDGET = re.compile(
    r"\b(?:до|меж\w+|бюджет\w*|ліміт\w*|вкла[дс]\w*|ваш(?:і|их)|понад|перевищ\w*|дешевш\w*"
    r"|дорожч\w*|менш\w*|більш\w*|under|up to|within|limit of|budget of)\b[^\d]{0,12}$",
    re.IGNORECASE,
)
# «Знизимо ціну до 3 000 грн» is no budget.
_BARGAIN = re.compile(r"\b(?:зни[жз]|зменш|скин|уступ|поступ|lower|reduc)", re.IGNORECASE)
# How a sum and a budget are said to differ: the words before the difference, and those after it.
# «Для вашого бюджету зробимо на 850 грн дешевше» would be a discount.
_APART_BEFORE = re.compile(
    r"\b(?:перевищ\w*|(?:за)?лиш(?:иться|ається)|бракує|вистач(?:ає|ить))\b[^\d,;:.!?\n]{0,20}$",
    re.IGNORECASE,
)
_APART_AFTER = re.compile(
    r"\s*(?:(?:(?:більше|менше|дорожче|дешевше),? (?:за|ніж|від)|понад)\b"
    r"[^\d,.!?\n]{1,15}\b(?:бюджет|ліміт)|(?:за)?лиш(?:иться|ається)\b)",
    re.IGNORECASE,
)
_BETWEEN = re.compile(r"\b(?:від|між|от|from|between)\s*$", re.IGNORECASE)

_FREE = re.compile(
    r"безкоштовн\w*|бесплатн\w*|(?<!feel )\bfree\b|за (?:наш )?рахунок магазину|за наш рахунок"
    r"|\b(?:по)?даруємо\b|доставк\w*\s+[ув]\s+подарунок|(?<![\d.,])0\s*(?:грн\b|₴|uah\b)",
    re.IGNORECASE,
)
_SOON = re.compile(
    r"\b(?:(?P<today>сьогодні|сегодня|today)|(?P<tomorrow>завтра|tomorrow)|післязавтра)\b",
    re.IGNORECASE,
)
# The shop's own rule about the day a parcel leaves. Whoever has read it may speak of «завтра».
_DAY_RULE = re.compile(r"\b(?:того|цього|наступного)\b[^.!?\n]{0,12}\bдня\b", re.IGNORECASE)

# «Знижка на замовлення, оформлені в нас» is a rule, and no news of an order.
_ORDER_DONE = re.compile(
    r"(?:замовлення|заказ\w*)(?!,\s+(?:оформлен|підтверджен|прийнят|відправлен)[еі]\b)[^.!?\n]{0,40}"
    r"\b(?:оформлен|прийнят|створен|підтверджен|відправлен|принят|создан|подтвержд[её]н|отправлен)"
    r"(?!н[яюі]|т[яюі]|и[еяю]|ь)"  # «чекає підтвердження» is not «підтверджене»
    r"|\b(?:оформи|створи|прийня|відправи|принял|создал)(?:в|ла|ли|а|и)?\b[^.!?\n]{0,30}"
    r"(?:замовлення|заказ)"
    r"|\border\b[^.!?\n]{0,20}\b(?:placed|confirmed|accepted|shipped|sent)\b",
    re.IGNORECASE,
)
# «Телефон, на який замовлення оформлено», «буде створено, коли натиснете»: nothing is claimed.
_NOT_DONE_YET = re.compile(
    r"\b(?:щоб|якщо|коли|буде|чи|на як\w+|з якого|де|если|когда|чтобы|if|when|will|once)\b",
    re.IGNORECASE,
)
# «Хочете, щоб я покликав менеджера?» only offers it.
_HANDED_OVER = re.compile(
    r"(?<!щоб )(?<!щоб я )"
    r"\b(?:переда(?:в|ла|ли|ю|ємо|ём)|кличу|покликав|покликала|з'єдную|перемикаю|зову|позвал[аи]?)\b"
    r"[^.!?\n]{0,40}\b(?:менеджер|оператор|людин|коле|человек)"
    r"|\bI(?:'m| am| have|'ve)\s+(?:transferr|connect|pass|forward)\w*",
    re.IGNORECASE,
)
_MONEY_KEYS = frozenset(
    {"price", "total", "goods_total", "total_with_delivery", "delivery_price", "amount"}
)
_IN_QUOTES = re.compile(r"«([^»]+)»")
_LONG_WORD = re.compile(r"[^\W\d_]{5,}")
_NAME_PART = re.compile(r"[^\W\d_]+|[+−–-]?\d+(?:[.,]\d+)?")
# Of a noun in any case and number.
_ENDING = "(?:[аяиіїуюоейь]|[оеєі]ю|[ая]ми?|[ая]х|[ії]в|[оеє]м|[оеє]ві)?"


@dataclass(frozen=True, slots=True)
class _Free:
    """Something the shop does without money, and when."""

    things: frozenset[str]
    conditions: frozenset[str]
    least_order: Decimal = Decimal(0)


@dataclass(frozen=True, slots=True)
class _Product:
    """How a sentence speaks of it, in patterns."""

    name: tuple[str, ...]  # all of these stand where it is named
    kind: tuple[str, ...]  # one of these is enough: «каремат», «балон»

    def is_named_in(self, text: str) -> bool:
        text = text.casefold()
        return all(re.search(part, text) for part in self.name)

    def is_in(self, text: str) -> bool:
        """«А каремат 380 грн» means it as well. «Намет «Карпати 2»» means no other tent."""
        return self.is_named_in(text) or any(
            re.search(rf"(?i:{word}\w*)\b(?!\s+(?:\w+\s+)?[«\"“„A-ZА-ЯІЇЄҐ])", text)
            for word in self.kind
        )


@dataclass(slots=True)
class Evidence:
    """What was really looked up or said, collected while the assistant works."""

    today: date | None = None
    last_order: str | None = None  # made in this conversation, whenever that was
    order_seen: bool = False  # looked up for this very answer
    _shop: set[Fact] = field(default_factory=set)
    # And whose they are: the words that stand in every text about the product.
    _prices: dict[Decimal, set[_Product]] = field(default_factory=dict)
    _sums: set[Decimal] = field(default_factory=set)  # everything else that is money
    _customer: set[Fact] = field(default_factory=set)
    _numbers: set[Decimal] = field(default_factory=set)
    _names: list[str] = field(default_factory=list)
    _free: list[_Free] = field(default_factory=list)
    _day_rule: bool = False

    def add_text(self, text: str, about: str = "") -> None:
        """What the shop says: an article under its heading, a tool, an earlier message of ours."""
        for sentence in read(text):
            self._shop.update(fact for claim in sentence.claims for fact in claim.facts)
            self._sums.update(_sums([sentence]))
            if (free := _FREE.search(sentence.text)) and not _denied(free):
                things, _ = _subjects(sentence.text)
                _, conditions = _subjects(f"{about} {sentence.text}")
                least = max(_sums([sentence]), default=Decimal(0))
                self._free.append(_Free(things, conditions, least))
        self._shop.update(lone_units(text))
        self._day_rule = self._day_rule or bool(_DAY_RULE.search(text))
        self._add_mentions(text)

    def add_customer_text(self, text: str) -> None:
        """The assistant may repeat a budget or «на 3 дні» after the customer. But their words
        promise nothing: no price, no discount, no term of a guarantee.
        """
        for sentence in read(text):
            self._customer.update(fact for claim in sentence.claims for fact in claim.facts)
        self._customer.update(lone_units(text) | bare_sums(text) | days_of_any_month(text))
        self._add_mentions(text)

    def add_names(self, text: str) -> None:
        """Codes and addresses stay right for longer than prices do."""
        self._names.append(squeezed(text))

    def _add_mentions(self, text: str) -> None:
        self._numbers.update(numbers_in(text))
        self.add_names(text)

    def add_tool_result(self, value: object, key: str = "", about: str = "") -> None:
        """Walk a JSON value. A number is money when its key says so."""
        if isinstance(value, dict):
            about = f"{value.get('title', '')} {value.get('heading', '')}"
            for name, item in value.items():
                if name == "price" and "name" in value:
                    self._add_price(str(item), str(value["name"]))
                else:
                    self.add_tool_result(item, name, about)
            if value.get("paid_by_shop") is True:
                self._free.append(_Free(frozenset({_DELIVERY}), frozenset()))
            if value.get("free_until"):
                self._free.append(_Free(frozenset({_STORAGE}), frozenset()))
        elif isinstance(value, list | tuple):
            for item in value:
                self.add_tool_result(item, key, about)
        elif value is not None and not isinstance(value, bool):
            text = str(value)
            self.add_text(text, about)
            self._shop.update(terms_named_by(key, text))
            if key in _MONEY_KEYS and (amount := _amount(text)) is not None:
                self._shop.add((Kind.MONEY, amount))
                self._sums.add(amount)

    def _add_price(self, price: str, product: str) -> None:
        if (amount := _amount(price)) is not None:
            self._shop.add((Kind.MONEY, amount))
            self._prices.setdefault(amount, set()).add(_called(product))

    def confirms(self, claim: Claim, sentence: Sentence) -> bool:
        if claim.kind is Kind.NAME:
            return any(squeezed(claim.words) in text for text in self._names)
        ours = bool(_DUTY.search(sentence.text))
        before, after = claim.around
        may_repeat = bool(_CANNOT_SAY.search(before)) or self._may_repeat(claim, ours)
        if may_repeat and claim.facts <= self._customer:
            return True
        if claim.kind is Kind.MONEY and self._is_price_of_another(claim, sentence.text):
            return False
        if claim.facts <= self._shop:
            return True
        # «Для походу на 1-2 дні чи на довше?»
        is_asked = after.endswith("?") and bool(_TRIP.search(sentence.text))
        if claim.kind is Kind.TERM and not ours and (is_asked or claim.numbers <= self._numbers):
            return True  # advice, such as how long a gas cartridge lasts
        return may_repeat and claim.facts <= self._shop | self._customer

    def _is_price_of_another(self, claim: Claim, sentence: str) -> bool:
        """A product is named beside the sum, and none that costs so much is in the sentence."""
        beside = claim.around[0] + claim.clause[1]
        if not any(
            product.is_named_in(beside) for owners in self._prices.values() for product in owners
        ):
            return False
        return any(
            isinstance(amount, Decimal)
            and amount not in self._sums
            and amount in self._prices
            and not any(owner.is_in(sentence) for owner in self._prices[amount])
            for _, amount in claim.facts
        )

    def _may_repeat(self, claim: Claim, ours: bool) -> bool:
        """Whether the words of the customer are enough here."""
        before = claim.clause[0]
        if claim.kind is Kind.PHONE or any(map(_DENIAL.search, claim.clause)):
            return True
        match claim.kind:
            case Kind.MONEY:
                is_range = len(claim.facts) > 1 and _BETWEEN.search(before)
                return bool(is_range or _BUDGET.search(before)) and not _BARGAIN.search(before)
            case Kind.TERM:
                return not ours
            case Kind.DAY:
                # Their day may be compared with a forecast, once there is one.
                is_open = not ours or bool(_IF.search(before))
                return is_open or any(kind is Kind.DAY for kind, _ in self._shop)
            case _:
                return False

    def allows_difference(self, claim: Claim, sums: Iterable[Decimal]) -> bool:
        """«Разом 9 850 грн, це на 850 грн більше за ваш бюджет»: no tool knows the budget, so it
        is subtracted here.
        """
        before, after = claim.around
        is_said = _APART_BEFORE.search(before) or _APART_AFTER.match(after)
        amounts = _amounts(claim)
        if not is_said or _BARGAIN.search(before) or len(amounts) != 1:
            return False
        return any(
            (Kind.MONEY, budget) in self._customer
            for total in sums
            if total != amounts[0]
            for budget in (total - amounts[0], total + amounts[0])
        )

    def allows_free(self, sentence: str, sums: Iterable[Decimal]) -> bool:
        things, conditions = _subjects(sentence)
        largest = max(sums, default=Decimal(0))
        return any(
            free.things & things and free.conditions <= conditions and free.least_order <= largest
            for free in self._free
        )

    def allows_soon(self, days: int) -> bool:
        if self._day_rule:
            return True
        day = self.today + timedelta(days=days) if self.today else None
        return day is not None and (Kind.DAY, (day.day, day.month)) in self._shop

    def allows_order_done(self, reply: str) -> bool:
        return self.order_seen or bool(self.last_order and self.last_order in reply)


def unsupported(reply: str, evidence: Evidence) -> list[str]:
    """What the reply claims and nothing confirms, each named in the words of the reply."""
    sentences = read(reply)
    sums = _sums(sentences)
    found: list[str] = []
    for sentence in sentences:
        found += [
            claim.words
            for claim in sentence.claims
            if not evidence.confirms(claim, sentence)
            and not evidence.allows_difference(claim, sums)
        ]
        found += _untrue_promises(sentence.text, evidence, reply, sums)
    return list(dict.fromkeys(found))


def _untrue_promises(
    sentence: str, evidence: Evidence, reply: str, sums: Iterable[Decimal]
) -> Iterable[str]:
    free = _FREE.search(sentence)
    if free and not _denied(free) and not evidence.allows_free(sentence, sums):
        yield free.group()
    soon = _SOON.search(sentence)
    if soon and _DUTY.search(sentence) and not _denied(soon) and not sentence.endswith("?"):
        days = 0 if soon["today"] else 1 if soon["tomorrow"] else 2
        if not evidence.allows_soon(days):
            yield soon.group()
    done = _ORDER_DONE.search(sentence)
    planned = done and _NOT_DONE_YET.search(sentence, 0, done.end())
    if done and not planned and not evidence.allows_order_done(reply):
        yield done.group()
    # Handing over is a tool, and after it the hub writes to the customer itself. A model that only
    # says so leaves the customer waiting for a person who was never called.
    if handed_over := _HANDED_OVER.search(sentence):
        yield handed_over.group()


def _denied(found: re.Match[str]) -> bool:
    return any(map(_DENIAL.search, clause_of(*around(found))))


def _subjects(text: str) -> tuple[frozenset[str], frozenset[str]]:
    """What it is about, and in which cases."""
    return (
        frozenset(stems for stems in (_DELIVERY, _STORAGE) if re.search(stems, text, re.I)),
        frozenset(stems for stems in (_EXCHANGE, _WARRANTY) if re.search(stems, text, re.I)),
    )


def _sums(sentences: Iterable[Sentence]) -> list[Decimal]:
    return [
        amount for sentence in sentences for claim in sentence.claims for amount in _amounts(claim)
    ]


def _amounts(claim: Claim) -> list[Decimal]:
    return [
        value for kind, value in claim.facts if kind is Kind.MONEY and isinstance(value, Decimal)
    ]


def _amount(text: str) -> Decimal | None:
    """The number of a field that holds money, with a currency beside it or without."""
    found = re.match(r"\s*(\d[\d \u00a0\u202f]*(?:[.,]\d+)?)", text)
    return money(found[1]) if found else None


def _called(product: str) -> _Product:
    """«Намет «Карпати 2» (зелений)» is called «Карпати 2» in a conversation, and there may be two
    «Карпат 2». «Газовий балон 230 г» becomes «три балони газу», so only the beginnings of its words
    count, in any order.
    """
    in_quotes = _IN_QUOTES.search(product)
    if in_quotes and (parts := _NAME_PART.findall(in_quotes[1].casefold())):
        before = _LONG_WORD.findall(product[: in_quotes.start()].casefold())
        name = r"(?<!\w)" + r"[\s'-]*".join(map(_in_any_case, parts))
        return _Product((name,), _kinds(before[-1:]))
    words = _LONG_WORD.findall(product.casefold())
    beginnings = tuple(rf"\b{word[:3]}" for word in words)
    return _Product(beginnings or (re.escape(product.casefold()),), _kinds(words))


def _kinds(words: Iterable[str]) -> tuple[str, ...]:
    return tuple(rf"\b{word[: max(4, len(word) - 2)]}" for word in words)


def _in_any_case(part: str) -> str:
    if part[-1].isdigit():
        return re.escape(part) + r"(?!\d)"
    stem = re.sub(r"(?<=\w{3})[аяиіїуюоейь]$", "", part)
    stem = re.sub(r"[ое](?=[кц]$)", "[ое]?", stem)  # «Світлячок», «Світлячка»
    return stem + _ENDING + r"(?![^\W\d_])"
