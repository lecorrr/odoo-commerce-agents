"""What the customers have lived through, in numbers."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from statistics import median, quantiles
from typing import Any

from tests.load.crowd import Level
from tests.load.visit import Visit, What

type Row = dict[str, Any]  # of Odoo

_HEAD = """\
             an answer of the assistant                 the order is       a page
customers   number  half within  95 % within  longest   in Odoo, 95 %     95 %"""


def table(levels: Iterable[Level], visits: Sequence[Visit]) -> str:
    return "\n".join([_HEAD, *(_row(level, visits) for level in levels)])


def _row(level: Level, visits: Iterable[Visit]) -> str:
    waits: dict[What, list[float]] = {what: [] for what in What}
    for visit in visits:
        for wait in visit.waits:
            if level.measures(wait):
                waits[wait.what].append(wait.seconds)
    answers = waits[What.ANSWER]
    return (
        f"{level.customers:9}{len(answers):9}"
        f"{_cell(median, answers):>13}{_cell(_most, answers):>13}{_cell(max, answers):>9}"
        f"{_cell(_most, waits[What.ORDER]):>15}{_cell(_most, waits[What.PAGE], digits=2):>9}"
    )


def _cell(measure: Callable[[list[float]], float], seconds: list[float], digits: int = 1) -> str:
    return f"{measure(seconds):.{digits}f} s" if seconds else "-"


def _most(seconds: list[float]) -> float:
    """Within this time 95 of 100 were served."""
    return quantiles(seconds, n=20, method="inclusive")[-1]


def failures(visits: Iterable[Visit], orders: Iterable[Row]) -> list[str]:
    """What customers complain about, and whether each has the one order they said yes to."""
    numbers = defaultdict(list)
    for order in orders:
        numbers[order["novaposhta_phone"]].append(order["name"])
    found: Counter[str] = Counter()
    for visit in visits:
        if visit.complaint:
            found[visit.complaint] += 1
        theirs = numbers.pop(visit.phone, [])
        if len(theirs) != visit.said_yes:
            found[f"said yes {visit.said_yes:d} times and has {len(theirs)} orders in Odoo"] += 1
        elif visit.order and [visit.order] != theirs:
            found["was told the number of another order"] += 1
    return [f"  {times} customers: {what}" for what, times in found.most_common()]
