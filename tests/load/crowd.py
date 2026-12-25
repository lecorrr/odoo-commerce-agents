"""How many customers there are at a time. Whenever one leaves, the next one comes."""

import asyncio
import random
import time
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import count, pairwise

from tests.load.browser import Browser
from tests.load.visit import Goods, Visit, Wait

# They come one by one, or all of them would order in the same second.
_COME_WITHIN = 40
_MEASURED_AFTER = 45
_ENDS_AFTER = 90


@dataclass(frozen=True, slots=True)
class Level:
    customers: int
    begins_at: float

    @property
    def ends_at(self) -> float:
        return self.begins_at + _ENDS_AFTER

    def measures(self, wait: Wait) -> bool:
        """Whether somebody waited while all of these customers, and no others, were in the shop.
        When the shop hangs, hardly any wait begins at that time, so its beginning would not do.
        """
        measured_from = self.begins_at + _MEASURED_AFTER
        return wait.since < self.ends_at and wait.since + wait.seconds > measured_from


def levels_from(start: float, sizes: Sequence[int]) -> list[Level]:
    return [Level(size, start + place * _ENDS_AFTER) for place, size in enumerate(sizes)]


def arrivals(levels: Sequence[Level]) -> list[float]:
    """When each place in the shop is taken. Those of one level stay for the next."""
    moments = []
    for before, level in pairwise([Level(0, 0), *levels]):
        new = level.customers - before.customers
        moments += [level.begins_at + _COME_WITHIN * place / new for place in range(new)]
    return moments


class Crowd:
    def __init__(self, website: str, goods: Sequence[Goods], phones: str) -> None:
        """phones is how the numbers of all of them begin."""
        self._website = website
        self._goods = goods
        self._phones = phones
        self._numbers = count()
        self.visits: list[Visit] = []

    async def fill(self, levels: Sequence[Level]) -> None:
        async with asyncio.TaskGroup() as group:
            group.create_task(_announce(levels))
            for moment in arrivals(levels):
                group.create_task(self._take_a_place(moment, levels[-1].ends_at))

    async def _take_a_place(self, comes_at: float, closes_at: float) -> None:
        await _until(comes_at)
        while time.monotonic() < closes_at:
            number = next(self._numbers)
            visit = Visit(f"{self._phones}{number:04}", random.choice(self._goods))
            self.visits.append(visit)
            # From the range that is reserved for tests, beside the networks of our containers.
            address = f"198.19.{number // 250}.{number % 250 + 1}"
            async with Browser.at(self._website, address) as browser:
                await visit.make(browser)


async def _announce(levels: Sequence[Level]) -> None:
    for level in levels:
        await _until(level.begins_at)
        print(f"{level.customers} customers at once", flush=True)
    await _until(levels[-1].ends_at)
    print("the shop closes, and those who are in it finish", flush=True)


async def _until(moment: float) -> None:
    await asyncio.sleep(moment - time.monotonic())
