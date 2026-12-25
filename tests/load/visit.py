"""What a customer does: looks around, asks, orders, says yes, and asks where the order is.

Everybody buys, which is harder on the shop than life is.
"""

import asyncio
import random
import re
import time
from dataclasses import dataclass, field
from enum import Enum, auto

from tests.load.browser import Browser, ComplaintError, Heard

_FIRST_NAMES = ("Олена", "Андрій", "Марія", "Тарас", "Ірина", "Богдан", "Оксана", "Юрій")
_LAST_NAMES = ("Коваленко", "Шевчук", "Бондаренко", "Мельник", "Ткаченко", "Кравець")
_QUESTIONS = ("Є намет на двох?", "Шукаю спальник", "Який рюкзак порадите?", "Потрібен пальник")
_PLACES = ("Київ, відділення 1", "Львів, відділення 5", "Одеса, відділення 3")
# People need longer to read an answer and to write. These are in a hurry.
_THINKS_SECONDS = (5, 15)
_LEAVES_AFTER_SECONDS = 120


class What(Enum):
    PAGE = auto()
    ANSWER = auto()  # of the assistant
    ORDER = auto()  # its number, after the button


@dataclass(frozen=True, slots=True)
class Wait:
    what: What
    since: float
    seconds: float


@dataclass(frozen=True, slots=True)
class Goods:
    page: str
    sku: str


@dataclass
class Visit:
    phone: str
    goods: Goods
    waits: list[Wait] = field(default_factory=list)
    said_yes: bool = False
    order: str = ""
    complaint: str = ""

    async def make(self, browser: Browser) -> None:
        try:
            await self._look_around(browser)
            await self._buy(browser)
        except ComplaintError as error:
            self.complaint = str(error)

    async def _look_around(self, browser: Browser) -> None:
        for page in ("/", self.goods.page):
            since = time.monotonic()
            await browser.open(page)
            self.waits.append(Wait(What.PAGE, since, time.monotonic() - since))

    async def _buy(self, browser: Browser) -> None:
        name = f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"
        await self._ask(browser, random.choice(_QUESTIONS), "Я помічник магазину", "Щоб замовити")
        await _think()
        order = (
            f"Беру {self.goods.sku}. {name}, {self.phone}, {random.choice(_PLACES)}, "
            "оплата при отриманні"
        )
        offer = await self._ask(browser, order, f"Отримувач: {name}, {self.phone}")
        await _think()
        self.said_yes = True
        yes = offer.actions["Підтвердити"]
        written = await self._ask(browser, "Підтвердити", "записано", action=yes, what=What.ORDER)
        self.order = re.findall(r"\bS\d+\b", written.text)[0]
        await _think()
        question = f"Де моє замовлення {self.order}? {self.phone}"
        await self._ask(browser, question, f"Замовлення {self.order}")
        if not browser.news.empty():
            raise ComplaintError(f"more than was asked for: «{browser.news.get_nowait().text}»")

    async def _ask(
        self,
        browser: Browser,
        text: str,
        *expected: str,
        action: str | None = None,
        what: What = What.ANSWER,
    ) -> Heard:
        """The last of the answers, each of which has to contain what is expected of it."""
        since = time.monotonic()
        await browser.say(text, action)
        for part in expected:
            heard = await browser.hear(_LEAVES_AFTER_SECONDS)
            if part not in heard.text:
                raise ComplaintError(f"«{heard.text[:80]}» in place of «{part}»")
        self.waits.append(Wait(what, since, heard.at - since))
        return heard


async def _think() -> None:
    await asyncio.sleep(random.uniform(*_THINKS_SECONDS))
