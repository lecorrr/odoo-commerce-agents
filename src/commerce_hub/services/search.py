"""Finding products and articles: by words, by letters and by meaning."""

import asyncio
import logging
import re
from collections.abc import Sequence

from commerce_hub.contracts import Card
from commerce_hub.core.fusion import fuse, led_by
from commerce_hub.errors import HubError
from commerce_hub.ports import Embedder, Lemmatizer
from commerce_hub.store.catalogue import FoundSection
from commerce_hub.store.database import Database

log = logging.getLogger(__name__)
_CANDIDATES = 20
_WORD = re.compile(r"[^\W\d_]+")
_LONG = 4


class Search:
    def __init__(
        self,
        database: Database,
        lemmatizer: Lemmatizer,
        embedder: Embedder | None,
        *,
        patience_seconds: float = 10,  # a customer is waiting
    ) -> None:
        self._database = database
        self._lemmatizer = lemmatizer
        self._embedder = embedder
        self._patience_seconds = patience_seconds

    async def products(self, query: str, limit: int) -> list[list[Card]]:
        """Groups of variants, the best group first."""
        embedding = await self._embedding(query)
        words = self._words(query)
        async with self._database.transaction() as tx:
            rankings = [await tx.catalogue.by_similar_name(_long_words(query), _CANDIDATES)]
            if words:
                rankings.append(await tx.catalogue.by_words(words, _CANDIDATES))
            if embedding:
                rankings.append(await tx.catalogue.by_meaning(embedding, _CANDIDATES))
            groups = fuse(rankings, limit)
        return await self.groups(groups)

    async def groups(self, groups: Sequence[str]) -> list[list[Card]]:
        """The variants of each of these products, without those that the shop does not have."""
        async with self._database.transaction() as tx:
            cards = await tx.catalogue.of_groups(groups)
        found = ([card for card in cards if card.group == group] for group in groups)
        return [variants for variants in found if variants]

    async def variants(self, sku: str) -> list[Card]:
        """The product with this code and its other variants, that one first."""
        async with self._database.transaction() as tx:
            return await tx.catalogue.by_sku(sku)

    async def articles(self, question: str, limit: int) -> list[FoundSection]:
        """By meaning first: customers ask in words that the articles do not have.

        The best that the words find is added to them. It may be an exact term, or an article that
        has no embedding yet.
        """
        embedding = await self._embedding(question)
        words = self._words(question)
        async with self._database.transaction() as tx:
            found = await tx.knowledge.by_words(words, limit) if words else []
            if embedding:
                found = led_by(await tx.knowledge.by_meaning(embedding, limit), found, limit)
            return await tx.knowledge.sections(found)

    async def _embedding(self, text: str) -> list[float] | None:
        """Search by words works alone too, so a model that is down or hangs only makes it worse."""
        if self._embedder is None:
            return None
        try:
            async with asyncio.timeout(self._patience_seconds):
                return await self._embedder.query(text)
        except (HubError, TimeoutError) as error:
            log.warning("searching without embeddings: %s", str(error) or "no answer in time")
            return None

    def _words(self, text: str) -> str:
        return any_of(self._lemmatizer.lemmas(text))


def _long_words(text: str) -> list[str]:
    """Short ones resemble too much."""
    return [word for word in _WORD.findall(text.casefold()) if len(word) >= _LONG]


def any_of(lemmas: Sequence[str]) -> str:
    """A query in the language of to_tsquery. Quotes keep every sign inside a word harmless."""
    escaped = (lemma.replace("\\", "\\\\").replace("'", "''") for lemma in lemmas)
    return " | ".join(f"'{lemma}'" for lemma in dict.fromkeys(escaped) if lemma.strip())
