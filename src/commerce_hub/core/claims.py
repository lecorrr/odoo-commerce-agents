"""The facts of a text that code can check: sums, percentages, terms, days, names of things.

What the shop said and what the assistant wants to say are read by the same functions. So «3 990
грн» and «3990.00 UAH» are one fact, «два тижні» are 14 days, and 14 in stock never mean 14 days.
"""

import re
from collections.abc import Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from commerce_hub.core import phone


class Kind(StrEnum):
    MONEY = "money"
    PERCENT = "percent"
    TERM = "term"
    DAY = "day"
    PHONE = "phone"
    NAME = "name"  # a code, an address, a long number: right only letter by letter


type Fact = tuple[Kind, Hashable]


@dataclass(frozen=True, slots=True)
class Claim:
    kind: Kind
    facts: frozenset[Fact]
    words: str  # as they stand in the text
    around: tuple[str, str] = ("", "")  # the sentence before them and after them
    numbers: frozenset[Decimal] = frozenset()  # of a term, without its unit

    @property
    def clause(self) -> tuple[str, str]:
        return clause_of(*self.around)


@dataclass(frozen=True, slots=True)
class Sentence:
    text: str
    claims: tuple[Claim, ...]


_NUMBER = r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?"
_RANGE = r"\s*(?:-|–|—|до|та|і|або|чи|to|и|или)\s*"
_NUMBERS = rf"(?:({_NUMBER}){_RANGE})?({_NUMBER})"

_CURRENCY = r"(?:грн|₴|грив\w+|uah\b|hryvni\w*)"
_MONEY = re.compile(
    rf"{_NUMBERS}\s*(тис\w*)?\s*{_CURRENCY}|(?:₴|\buah)\s*({_NUMBER})", re.IGNORECASE
)
# «Коштує 3990.» has no currency. What follows shows that it is not «2 шт» or «65 літрів».
_PRICED = re.compile(
    r"\b(?:кошту\w*|цін(?:[аиіу]|ою)|варту\w*|варт[іо]ст\w*|стоит|стоят|цен[аыу]|costs?|price)\b"
    rf"[^.!?;\n\d]{{0,30}}?({_NUMBER})(?=\s*(?:$|[.,;!?)]|за\b|кож|і\b|та\b|тис))(\s*тис\w*)?",
    re.IGNORECASE,
)
_CHEAPEST = 10  # «Ціна Карпати 2.» names a tent
_BARE_SUM = re.compile(rf"({_NUMBER})\s*(тис\w*|[кk]\b)?", re.IGNORECASE)
_PERCENT = re.compile(rf"{_NUMBERS}\s*(?:%|відсот\w*|процент\w*|percent)", re.IGNORECASE)

# How each unit is written, on which scale it is, and how many of the smallest unit it makes. A year
# is 12 months, but 30 days are not a month.
_UNITS = (
    (r"хв(?:илин\w*)?\b|минут\w*|minutes?\b", "minutes", 1),
    (r"год(?:ин\w*)?\b|hours?\b", "minutes", 60),
    (r"день\b|дн(?:і|ів|я|ях)\b|денн\w*|доб\w*|діб\b|дн(?:ей|и)\b|days?\b", "minutes", 1440),
    (r"тиж\w*|недел\w*|weeks?\b", "minutes", 10080),
    (r"міс\b|місяц\w*|місяч\w*|месяц\w*|months?\b", "months", 1),
    (r"рік\b|рок(?:и|ів|у|ах)?\b|річн\w*|год[аы]\b|лет\b|years?\b", "months", 12),
)
_UNIT = "|".join(f"(?P<unit{place}>{written})" for place, (written, _, _) in enumerate(_UNITS))
# «27 грудня 2026 року» holds a day and no term.
_TERM = re.compile(
    rf"(?<!\d)(?!(?:19|20)\d\d\s+(?:рок|год)){_NUMBERS}[\s\u00a0-]*(?P<working>(?:робоч|рабоч|working|business)\w*\s+)?(?:{_UNIT})",
    re.IGNORECASE,
)
# «Гарантія рік», «протягом доби», «за тиждень»: one of them. «За день до походу» is no term.
_ONE = re.compile(
    rf"\b(?:протягом|за|гарант\w+)[\s\u00a0]*[—–:-]?\s*(?:на\s+)?(?:{_UNIT})(?!\s+(?:до|перед)\b)",
    re.IGNORECASE,
)
_LONE_UNIT = re.compile(
    rf"(?<![\w-])(?=(?:тиждень|місяць|рік|доб[ау]|годину)\b)(?:{_UNIT})", re.IGNORECASE
)

_MONTHS = (
    "січн|январ|jan", "лют(?:ого|ому)|феврал|feb", "березн|март|march", "квітн|апрел|apr",
    "травн|ма[яй]\\b|may\\b", "червн|июн|jun", "липн|июл|jul", "серпн|август|aug",
    "вересн|сентябр|sep", "жовтн|октябр|oct", "листопад|ноябр|nov", "грудн|декабр|dec",
)  # fmt: skip
_MONTH = "|".join(_MONTHS)
_DAY = re.compile(
    rf"\b(?:(\d{{1,2}}){_RANGE})?(\d{{1,2}})\s+(?P<month>{_MONTH})\w*"
    rf"|\b(?P<month_first>jan|feb|march|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+(\d{{1,2}})\b",
    re.IGNORECASE,
)
_DAY_ALONE = re.compile(
    r"(?<![\d.,])(\d{1,2})(?:-?го|-?те)?\s+числ|(?<![\d.,])(\d{1,2})-(?:го|те)\b"
)
_ISO_DAY = re.compile(r"\b\d{4}-(?P<month>\d\d)-(?P<day>\d\d)\b")
_SHORT_DAY = re.compile(
    r"(?<![\d.,])(?P<day>0?[1-9]|[12]\d|3[01])\.(?P<month>0[1-9]|1[0-2])(?:\.\d{4}|\.\d\d)?"
    rf"(?![.,]?\d|\s*(?:{_CURRENCY}|кг|г\b|л\b|м\b|см|мм|%))",
    re.IGNORECASE,
)

_ADDRESS_ENDS = r"[^\s<>()\"'«»]*[^\s<>()\"'«».,;:!?]"
_LINK = re.compile(rf"https?://{_ADDRESS_ENDS}")
_NAMES = (
    # An address without «https://», or of a mailbox.
    re.compile(
        r"(?<![\w@./%-])(?:[\w.+-]+@)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}\b"
        rf"(?:/{_ADDRESS_ENDS})?",
        re.IGNORECASE | re.ASCII,
    ),
    re.compile(r"(?<![\w.])@\w{3,}"),
    # Codes of products and orders, promo codes.
    re.compile(r"\b[A-Z]{2,}[A-Z0-9]*(?:-[A-Z0-9]+)+\b"),
    re.compile(r"(?<![\w-])(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{5,}(?![\w-])"),
    # Waybills, cards, accounts.
    re.compile(r"(?<![\d+])\d(?:[ \u00a0]?\d){12,}(?!\d)"),
)

_SPELLED = {
    "один": 1, "одна": 1, "одне": 1, "одну": 1, "одного": 1, "однієї": 1, "два": 2, "дві": 2,
    "двох": 2, "три": 3, "трьох": 3, "чотири": 4, "чотирьох": 4, "п'ять": 5, "п'яти": 5,
    "шість": 6, "шести": 6, "сім": 7, "семи": 7, "вісім": 8, "восьми": 8, "дев'ять": 9,
    "дев'яти": 9, "десять": 10, "десяти": 10, "дванадцять": 12, "дванадцяти": 12,
    "чотирнадцять": 14, "чотирнадцяти": 14, "п'ятнадцять": 15, "п'ятнадцяти": 15,
}  # fmt: skip
_TENS = {
    "двадцять": 20, "двадцяти": 20, "тридцять": 30, "тридцяти": 30, "сорок": 40, "сорока": 40,
    "п'ятдесят": 50, "п'ятдесяти": 50, "шістдесят": 60, "шістдесяти": 60, "дев'яносто": 90,
}  # fmt: skip
_IN_WORDS = re.compile(
    rf"(?<!['\w])(?:(?:(?:{'|'.join(_TENS)})\s+)?(?:{'|'.join(_SPELLED)})|{'|'.join(_TENS)})(?!['\w])",
    re.IGNORECASE,
)
_AND_A_HALF = re.compile(r"\b(\d+) з половиною\b")
_CLAUSE_ENDS = re.compile(r"[,;:]\s|\s[—–-]\s")


def read(text: str) -> list[Sentence]:
    """Its sentences, each with the facts in it."""
    sentences = []
    for sentence in filter(str.strip, re.split(r"(?<=[.!?])\s|\n", _in_digits(text))):
        links = [
            _claim(Kind.NAME, [squeezed(link.group())], link) for link in _LINK.finditer(sentence)
        ]
        # «%20%D0» in a link is no discount.
        without_links = _LINK.sub(" ", sentence)
        sentences.append(Sentence(without_links, (*links, *_claims(without_links))))
    return sentences


def numbers_in(text: str) -> set[Decimal]:
    words = _LINK.sub(" ", _in_digits(text))
    return {_decimal(number) for number in re.findall(_NUMBER, words)}


def bare_sums(text: str) -> set[Fact]:
    """«Не більше 9000», «маю 9 тис.»: every number, because people seldom name the currency."""
    words = _LINK.sub(" ", _in_digits(text))
    return {(Kind.MONEY, money(found[1], bool(found[2]))) for found in _BARE_SUM.finditer(words)}


def lone_units(text: str) -> set[Fact]:
    """«Чекає тиждень» says «7 днів» without a number. Only what is known is read so freely."""
    return {(Kind.TERM, _term(Decimal(1), found)) for found in _LONE_UNIT.finditer(text)}


def days_of_any_month(text: str) -> set[Fact]:
    """«Треба до 12 числа»: the month goes without saying."""
    days = {int(found[1] or found[2]) for found in _DAY_ALONE.finditer(text)}
    return {(Kind.DAY, (day, month)) for day in days for month in range(1, 13)}


def terms_named_by(name: str, value: str) -> set[Fact]:
    """Shops write «Гарантія, міс: 12»: the unit is in the name of the field."""
    return {
        (Kind.TERM, _term(number, found))
        for found in re.finditer(rf"(?<!\w)(?:{_UNIT})", name, re.IGNORECASE)
        for number in numbers_in(value)
    }


def money(number: str, thousands: bool = False) -> Decimal:
    """«4 200,00», «4,200» and «4200» are one sum. No sum has three digits after its comma."""
    return _decimal(re.sub(r"[.,](?=\d{3}(?!\d))", "", number)) * (1000 if thousands else 1)


def around(found: re.Match[str]) -> tuple[str, str]:
    """The text before it and after it."""
    return found.string[: found.start()], found.string[found.end() :]


def clause_of(before: str, after: str) -> tuple[str, str]:
    """Of the same, what is not cut off by a comma or a dash."""
    return _CLAUSE_ENDS.split(before)[-1], _CLAUSE_ENDS.split(after, maxsplit=1)[0]


def squeezed(text: str) -> str:
    """«EN 417» and «EN417» are one name."""
    return re.sub(r"[\s\u00a0-]", "", text).casefold()


def _in_digits(text: str) -> str:
    def value(found: re.Match[str]) -> str:
        words = found.group().casefold().split()
        return str(sum(_TENS.get(word) or _SPELLED[word] for word in words))

    text = re.sub("[’ʼ]", "'", text)
    # The dot of an abbreviation does not end a sentence.
    text = re.sub(r"\b(тис|міс|тел)\.", r"\1", text, flags=re.IGNORECASE)
    return _AND_A_HALF.sub(r"\1,5", _IN_WORDS.sub(value, text))


def _claims(sentence: str) -> Iterator[Claim]:
    yield from _money_claims(sentence)
    for found in _PERCENT.finditer(sentence):
        yield _claim(Kind.PERCENT, map(_decimal, _both(found)), found)
    for found in _TERM.finditer(sentence):
        yield _term_claim([_decimal(number) for number in _both(found)], found)
    for found in _ONE.finditer(sentence):
        yield _term_claim([Decimal(1)], found)
    yield from _day_claims(sentence)
    for number in phone.find_all(sentence):
        yield Claim(Kind.PHONE, frozenset({(Kind.PHONE, number)}), number)
    for pattern in _NAMES:
        for found in pattern.finditer(sentence):
            yield _claim(Kind.NAME, [squeezed(found.group())], found)


def _money_claims(sentence: str) -> Iterator[Claim]:
    found_sums = map(_without_a_name, _MONEY.finditer(sentence))
    # Nothing to pay is a promise of its own kind, and not a sum.
    sums = [_claim(Kind.MONEY, _sums(found), found) for found in found_sums if any(_sums(found))]
    yield from sums
    if not sums and (found := _PRICED.search(sentence)):
        price = money(found[1], bool(found[2]))
        if price >= _CHEAPEST:
            yield _claim(Kind.MONEY, [price], found)


def _day_claims(sentence: str) -> Iterator[Claim]:
    for found in _DAY.finditer(sentence):
        month = _month(found["month"] or found["month_first"])
        days = [int(day) for day in (*_both(found), found[5]) if day]
        yield _claim(Kind.DAY, ((day, month) for day in days), found)
    for pattern in (_ISO_DAY, _SHORT_DAY):
        for found in pattern.finditer(sentence):
            yield _claim(Kind.DAY, [(int(found["day"]), int(found["month"]))], found)


def _claim(kind: Kind, values: Iterable[Hashable], found: re.Match[str]) -> Claim:
    facts = frozenset((kind, value) for value in values)
    return Claim(kind, facts, found.group().strip(), around(found))


def _term_claim(numbers: Sequence[Decimal], found: re.Match[str]) -> Claim:
    claim = _claim(Kind.TERM, (_term(number, found) for number in numbers), found)
    return replace(claim, numbers=frozenset(numbers))


def _both(found: re.Match[str]) -> list[str]:
    """The numbers of a range, or the only one."""
    return [number for number in (found[1], found[2]) if number]


def _without_a_name(found: re.Match[str]) -> re.Match[str]:
    """«Намет Край 2 – 4 200 грн», «комплект на 2 до 9 000 грн»: the first number is of a thing."""
    if found[1] and money(found[1]) < money(found[2]) / 10:
        return _MONEY.match(found.string, found.start(2)) or found
    return found


def _sums(found: re.Match[str]) -> list[Decimal]:
    if found[4]:
        return [money(found[4])]
    return [money(number, bool(found[3])) for number in _both(found)]


def _term(number: Decimal, found: re.Match[str]) -> tuple[Decimal, str, bool]:
    place = next(n for n in range(len(_UNITS)) if found[f"unit{n}"])
    _, scale, size = _UNITS[place]
    return number * size, scale, bool(found.groupdict().get("working"))


def _month(name: str) -> int:
    return next(
        number
        for number, names in enumerate(_MONTHS, 1)
        if re.match(names, name, flags=re.IGNORECASE)
    )


def _decimal(number: str) -> Decimal:
    return Decimal(re.sub(r"[ \u00a0\u202f]", "", number).replace(",", "."))
