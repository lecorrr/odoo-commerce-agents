"""Keeps the copy that is searched close to the shop's catalogue and articles."""

import asyncio
import logging
from collections.abc import Sequence
from itertools import batched

from commerce_hub.contracts import Article, Card
from commerce_hub.core.sections import Section, cut
from commerce_hub.errors import HubError
from commerce_hub.ports import BackOffice, Embedder, Lemmatizer, Library
from commerce_hub.services.progress import Progress
from commerce_hub.store.catalogue import IndexedCard, IndexedSection
from commerce_hub.store.database import Database, Transaction

log = logging.getLogger(__name__)
CATALOGUE = "catalogue"
ARTICLES = "articles"
# Names of the cursors that keep from which back office a copy is, and by which model its vectors.
_COPIED_FROM = "copied_from:"
_EMBEDDED_BY = "embedded_by:"
_FILL_AT_ONCE = 100
_EMBED_AT_ONCE = 16  # texts in a request; those that are done when the time is over are kept
_LONGEST_TEXT = 6000  # signs; servers refuse a much longer one, and the others beside it


class Indexing:
    def __init__(
        self,
        database: Database,
        office: BackOffice,
        library: Library,
        lemmatizer: Lemmatizer,
        embedder: Embedder | None,
        *,
        patience_seconds: float = 60,  # for embeddings, of the two minutes that a routine has
    ) -> None:
        self._database = database
        self._office = office
        self._library = library
        self._lemmatizer = lemmatizer
        self._embedder = embedder
        self._patience_seconds = patience_seconds

    async def products(self) -> bool:
        """One page of changed products. True when there is more to do at once."""
        until = self._end_of_patience()
        async with self._database.transaction() as tx:
            if await self._is_another_office(tx, CATALOGUE):
                await tx.catalogue.clear()
            if await self._is_another_model(tx, CATALOGUE):
                await tx.catalogue.forget_embeddings()
            progress = Progress.read(await tx.cursors.get(CATALOGUE))
        page = await self._office.changed_cards(progress.since, progress.after)
        async with self._database.transaction() as tx:
            news = await tx.catalogue.news_among(page.rows)
        rows = await self._indexed_cards(news, until)
        async with self._database.transaction() as tx:
            await tx.catalogue.save(rows)
            await tx.cursors.move(CATALOGUE, str(progress.after_page(page)))
        return page.next_id is not None or await self._fill_products(until)

    async def articles(self) -> bool:
        until = self._end_of_patience()
        async with self._database.transaction() as tx:
            if await self._is_another_office(tx, ARTICLES):
                await tx.knowledge.clear()
            if await self._is_another_model(tx, ARTICLES):
                await tx.knowledge.forget_embeddings()
            progress = Progress.read(await tx.cursors.get(ARTICLES))
        page = await self._library.changed_articles(progress.since)
        async with self._database.transaction() as tx:
            news = [article for article in page.rows if not await tx.knowledge.has(article)]
        for article in news:
            await self._save_article(article, until)
        async with self._database.transaction() as tx:
            await tx.cursors.move(ARTICLES, str(progress.after_page(page)))
            unfinished = await tx.knowledge.without_embedding() if self._embedder else []
        for article in unfinished:
            await self._save_article(article, until)
        return False

    async def _is_another_office(self, tx: Transaction, copy: str) -> bool:
        """The shop has changed BACKOFFICE. What the one before had would stay here for ever."""
        if not await _has_changed(tx, _COPIED_FROM + copy, self._office.name):
            return False
        await tx.cursors.forget(copy)
        return True

    async def _is_another_model(self, tx: Transaction, copy: str) -> bool:
        """The shop has changed EMBEDDINGS_MODEL, and the vectors here are of the one before."""
        if self._embedder is None:
            return False
        return await _has_changed(tx, _EMBEDDED_BY + copy, self._embedder.name)

    def _end_of_patience(self) -> float:
        return asyncio.get_running_loop().time() + self._patience_seconds

    async def _fill_products(self, until: float) -> bool:
        """Embeddings that are missing because the model was down or slow when the product came."""
        if self._embedder is None:
            return False
        async with self._database.transaction() as tx:
            cards = await tx.catalogue.without_embedding(_FILL_AT_ONCE)
        rows = await self._indexed_cards(cards, until)
        filled = [row for row in rows if row.embedding]
        async with self._database.transaction() as tx:
            await tx.catalogue.save(filled)
        return bool(filled) and (len(filled) < len(cards) or len(cards) == _FILL_AT_ONCE)

    async def _indexed_cards(self, cards: Sequence[Card], until: float) -> list[IndexedCard]:
        """Whoever changes what is indexed here adds a migration that empties the table `products`
        and forgets the cursor. A product comes here only when it is new or has changed.
        """
        titles = [f"{card.name} {card.category}" for card in cards]
        texts = [_text(card) for card in cards]
        embeddings = await self._embeddings(
            [f"{title}. {text}" for title, text in zip(titles, texts, strict=True)], until
        )
        # Finding the dictionary form of thousands of words takes a while, and the loop has to go
        # on serving others. The code is among the words, because customers copy it into the chat.
        title_lemmas, text_lemmas = await asyncio.to_thread(
            self._lemmas,
            [f"{title} {card.sku}" for title, card in zip(titles, cards, strict=True)],
            texts,
        )
        return [
            IndexedCard(*row)
            for row in zip(cards, title_lemmas, text_lemmas, embeddings, strict=True)
        ]

    async def _save_article(self, article: Article, until: float) -> None:
        sections: list[Section] = cut(article) if article.active else []
        titles = [f"{section.title} {section.heading}" for section in sections]
        texts = [section.text for section in sections]
        embeddings = await self._embeddings([section.searchable for section in sections], until)
        title_lemmas, text_lemmas = await asyncio.to_thread(self._lemmas, titles, texts)
        rows = [
            IndexedSection(*row)
            for row in zip(sections, title_lemmas, text_lemmas, embeddings, strict=True)
        ]
        async with self._database.transaction() as tx:
            await tx.knowledge.save(article, rows)

    def _lemmas(self, titles: Sequence[str], texts: Sequence[str]) -> tuple[list[str], list[str]]:
        def joined(text: str) -> str:
            return " ".join(self._lemmatizer.lemmas(text))

        return [joined(title) for title in titles], [joined(text) for text in texts]

    async def _embeddings(self, texts: Sequence[str], until: float) -> list[list[float] | None]:
        """As many as are ready by then. Until the others come, their texts are found by words."""
        ready: list[list[float] | None] = []
        if self._embedder and texts:
            try:
                async with asyncio.timeout_at(until):
                    for some in batched(texts, _EMBED_AT_ONCE, strict=False):
                        short = [text[:_LONGEST_TEXT] for text in some]
                        ready += await self._embedder.documents(short)
            except (HubError, TimeoutError) as error:
                log.warning("indexing without embeddings: %s", str(error) or "no answer in time")
        return ready + [None] * (len(texts) - len(ready))


def _text(card: Card) -> str:
    """The features with their names: whoever wants «П'єзопідпал: є» asks for the first word."""
    features = ", ".join(f"{name}: {value}" for name, value in card.attributes.items())
    return ". ".join(part for part in (features, card.description) if part)


async def _has_changed(tx: Transaction, cursor: str, value: str) -> bool:
    """Whether another value was kept there. The new one is kept from now on."""
    before = await tx.cursors.get(cursor)
    if before == value:
        return False
    await tx.cursors.move(cursor, value)
    return before is not None
