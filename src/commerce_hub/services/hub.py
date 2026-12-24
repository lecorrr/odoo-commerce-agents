"""All services put together. What they talk to comes from outside, so tests bring stand-ins."""

from dataclasses import dataclass
from datetime import timedelta

from commerce_hub.ports import (
    BackOffice,
    Embedder,
    Lemmatizer,
    Library,
    TeamNotifier,
)
from commerce_hub.services.indexing import Indexing
from commerce_hub.services.notices import Notices
from commerce_hub.services.queue import Crew, Queue, Routine, Work
from commerce_hub.store.database import Database
from commerce_hub.store.signals import Signals


@dataclass(frozen=True, slots=True)
class Outside:
    """The systems around the hub, each behind its port."""

    office: BackOffice
    library: Library
    lemmatizer: Lemmatizer
    notifier: TeamNotifier
    embedder: Embedder | None = None


@dataclass(frozen=True, slots=True)
class Rules:
    """What the shop decides about its own hub."""

    index_every: timedelta = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Hub:
    queue: Queue
    crews: tuple[Crew, ...]


def build_hub(database: Database, signals: Signals, outside: Outside, rules: Rules) -> Hub:
    works = {"notify": Work(Notices(outside.notifier).run, attempts=8)}
    routines = _routines(database, outside, rules)
    return Hub(
        queue=Queue(database, signals, works, routines),
        crews=(Crew(8, frozenset(works)), Crew(3, frozenset(routines))),
    )


def _routines(database: Database, outside: Outside, rules: Rules) -> dict[str, Routine]:
    indexing = Indexing(
        database, outside.office, outside.library, outside.lemmatizer, outside.embedder
    )
    return {
        "index_products": Routine(
            indexing.products, rules.index_every, title="оновлення товарів для помічника"
        ),
        # The first to notice that Odoo is back, and then everything that waits for it goes on.
        "index_articles": Routine(
            indexing.articles,
            timedelta(minutes=1),
            longest_pause=timedelta(minutes=1),
            title="оновлення статей для помічника",
        ),
    }
