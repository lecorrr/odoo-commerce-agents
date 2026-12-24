"""The copy of the catalogue and of the articles that is searched."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from pgvector import Vector
from psycopg.types.json import Jsonb

from commerce_hub.contracts import Article, Card
from commerce_hub.core.sections import Section
from commerce_hub.store.connection import Connection

_CARD = """
    sku, product_group AS "group", name, category, description, attributes, active
"""


@dataclass(frozen=True, slots=True)
class IndexedCard:
    card: Card
    title_lemmas: str
    text_lemmas: str
    embedding: list[float] | None


@dataclass(frozen=True, slots=True)
class IndexedSection:
    section: Section
    title_lemmas: str
    text_lemmas: str
    embedding: list[float] | None


class Catalogue:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def news_among(self, cards: Sequence[Card]) -> list[Card]:
        """Those that are not here yet, or were different when they were saved."""
        cursor = await self._connection.execute(
            f"SELECT {_CARD} FROM products WHERE sku = ANY(%s)", ([card.sku for card in cards],)
        )
        known = {row["sku"]: Card.model_validate(row) for row in await cursor.fetchall()}
        return [card for card in cards if known.get(card.sku) != card]

    async def clear(self) -> None:
        await self._connection.execute("DELETE FROM products")

    async def forget_embeddings(self) -> None:
        await self._connection.execute(
            "UPDATE products SET embedding = NULL WHERE embedding IS NOT NULL"
        )

    async def save(self, rows: Sequence[IndexedCard]) -> None:
        async with self._connection.cursor() as cursor:
            await cursor.executemany(
                """
                INSERT INTO products (
                    sku, product_group, name, category, description, attributes, active, lemmas,
                    embedding
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    setweight(to_tsvector('simple', %s), 'A')
                        || setweight(to_tsvector('simple', %s), 'C'),
                    %s
                )
                ON CONFLICT (sku) DO UPDATE SET
                    product_group = excluded.product_group, name = excluded.name,
                    category = excluded.category, description = excluded.description,
                    attributes = excluded.attributes, active = excluded.active,
                    lemmas = excluded.lemmas, embedding = excluded.embedding, updated_at = now()
                """,
                [
                    (
                        row.card.sku,
                        row.card.group,
                        row.card.name,
                        row.card.category,
                        row.card.description,
                        Jsonb(row.card.attributes),
                        row.card.active,
                        row.title_lemmas,
                        row.text_lemmas,
                        _vector(row.embedding),
                    )
                    for row in rows
                ],
            )

    async def by_words(self, query: str, limit: int) -> list[str]:
        """Groups of products, best first. The query is in the language of to_tsquery."""
        return await self._groups(
            """
            SELECT product_group FROM products, to_tsquery('simple', %s) AS query
            WHERE active AND lemmas @@ query
            GROUP BY product_group
            ORDER BY max(ts_rank(lemmas, query)) DESC, product_group LIMIT %s
            """,
            (query, limit),
        )

    async def by_similar_name(self, words: Sequence[str], limit: int) -> list[str]:
        """For typos: «спальнік» shares enough letter triples with «спальник»."""
        return await self._groups(
            """
            SELECT product_group FROM (
                SELECT product_group, sum(word_similarity(word, lower(name))) AS score
                FROM products JOIN unnest(%s::text[]) AS word ON word <%% lower(name)
                WHERE active GROUP BY sku
            ) AS found
            GROUP BY product_group ORDER BY max(score) DESC, product_group LIMIT %s
            """,
            (list(words), limit),
        )

    async def by_meaning(self, embedding: list[float], limit: int) -> list[str]:
        return await self._groups(
            """
            SELECT product_group FROM products
            WHERE active AND embedding IS NOT NULL
            GROUP BY product_group
            ORDER BY min(embedding <=> %s), product_group LIMIT %s
            """,
            (Vector(embedding), limit),
        )

    async def of_groups(self, groups: Sequence[str]) -> list[Card]:
        cursor = await self._connection.execute(
            f"SELECT {_CARD} FROM products WHERE active AND product_group = ANY(%s) ORDER BY sku",
            (list(groups),),
        )
        return [Card.model_validate(row) for row in await cursor.fetchall()]

    async def by_sku(self, sku: str) -> list[Card]:
        """The product with this code and its other variants, that one first."""
        cursor = await self._connection.execute(
            f"SELECT {_CARD} FROM products WHERE active AND product_group ="
            " (SELECT product_group FROM products WHERE lower(sku) = lower(%s))"
            " ORDER BY lower(sku) <> lower(%s), sku",
            (sku, sku),
        )
        return [Card.model_validate(row) for row in await cursor.fetchall()]

    async def all_active(self) -> list[Card]:
        cursor = await self._connection.execute(
            f"SELECT {_CARD} FROM products WHERE active ORDER BY category, name, sku"
        )
        return [Card.model_validate(row) for row in await cursor.fetchall()]

    async def without_embedding(self, limit: int) -> list[Card]:
        cursor = await self._connection.execute(
            f"SELECT {_CARD} FROM products"
            " WHERE active AND embedding IS NULL ORDER BY sku LIMIT %s",
            (limit,),
        )
        return [Card.model_validate(row) for row in await cursor.fetchall()]

    async def _groups(self, query: str, values: tuple[object, ...]) -> list[str]:
        cursor = await self._connection.execute(query, values)
        return [row["product_group"] for row in await cursor.fetchall()]


@dataclass(frozen=True, slots=True)
class FoundSection:
    article_id: str
    title: str
    heading: str
    text: str


class Knowledge:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def has(self, article: Article) -> bool:
        """Whether it stands here as it is now. An inactive one is not here when that is so."""
        cursor = await self._connection.execute(
            "SELECT id, title, topic, text FROM articles WHERE id = %s", (article.id,)
        )
        row = await cursor.fetchone()
        return Article.model_validate(row) == article if row else not article.active

    async def clear(self) -> None:
        await self._connection.execute("DELETE FROM articles")

    async def forget_embeddings(self) -> None:
        await self._connection.execute(
            "UPDATE article_sections SET embedding = NULL WHERE embedding IS NOT NULL"
        )

    async def save(self, article: Article, sections: Sequence[IndexedSection]) -> None:
        """Replace an article with its sections. An inactive one is only removed."""
        await self._connection.execute("DELETE FROM articles WHERE id = %s", (article.id,))
        if not article.active:
            return
        await self._connection.execute(
            "INSERT INTO articles (id, title, topic, text) VALUES (%s, %s, %s, %s)",
            (article.id, article.title, article.topic, article.text),
        )
        async with self._connection.cursor() as cursor:
            await cursor.executemany(
                """
                INSERT INTO article_sections
                    (article_id, position, heading, text, lemmas, embedding)
                VALUES (
                    %s, %s, %s, %s,
                    setweight(to_tsvector('simple', %s), 'A')
                        || setweight(to_tsvector('simple', %s), 'C'),
                    %s
                )
                """,
                [
                    (
                        article.id,
                        position,
                        row.section.heading,
                        row.section.text,
                        row.title_lemmas,
                        row.text_lemmas,
                        _vector(row.embedding),
                    )
                    for position, row in enumerate(sections)
                ],
            )

    async def by_words(self, query: str, limit: int) -> list[tuple[str, int]]:
        return await self._keys(
            """
            SELECT article_id, position FROM article_sections, to_tsquery('simple', %s) AS query
            WHERE lemmas @@ query
            ORDER BY ts_rank(lemmas, query) DESC, article_id, position LIMIT %s
            """,
            (query, limit),
        )

    async def by_meaning(self, embedding: list[float], limit: int) -> list[tuple[str, int]]:
        return await self._keys(
            """
            SELECT article_id, position FROM article_sections WHERE embedding IS NOT NULL
            ORDER BY embedding <=> %s, article_id, position LIMIT %s
            """,
            (Vector(embedding), limit),
        )

    async def sections(self, keys: Sequence[tuple[str, int]]) -> list[FoundSection]:
        """In the order that was asked for."""
        cursor = await self._connection.execute(
            """
            SELECT wanted.article_id, title, heading, article_sections.text
            FROM unnest(%s::text[], %s::integer[]) WITH ORDINALITY
                AS wanted (article_id, position, place)
            JOIN article_sections USING (article_id, position)
            JOIN articles ON articles.id = wanted.article_id
            ORDER BY place
            """,
            ([key[0] for key in keys], [key[1] for key in keys]),
        )
        return [FoundSection(**row) for row in await cursor.fetchall()]

    async def articles(self) -> list[Article]:
        cursor = await self._connection.execute(
            "SELECT id, title, topic, text FROM articles ORDER BY topic, title"
        )
        return [Article.model_validate(row) for row in await cursor.fetchall()]

    async def without_embedding(self) -> list[Article]:
        cursor = await self._connection.execute(
            "SELECT id, title, topic, text FROM articles WHERE id IN"
            " (SELECT article_id FROM article_sections WHERE embedding IS NULL) ORDER BY id"
        )
        return [Article.model_validate(row) for row in await cursor.fetchall()]

    async def _keys(self, query: str, values: tuple[object, ...]) -> list[tuple[str, int]]:
        cursor = await self._connection.execute(query, values)
        return [(row["article_id"], row["position"]) for row in await cursor.fetchall()]


class Cursors:
    """How far a copy or a poll has got."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def get(self, name: str) -> str | None:
        cursor = await self._connection.execute(
            "SELECT value FROM cursors WHERE name = %s", (name,)
        )
        row = await cursor.fetchone()
        return row["value"] if row else None

    async def move(self, name: str, value: str) -> None:
        await self._connection.execute(
            "INSERT INTO cursors (name, value) VALUES (%s, %s)"
            " ON CONFLICT (name) DO UPDATE SET value = excluded.value, moved_at = now()",
            (name, value),
        )

    async def pass_once(self, name: str, every: timedelta) -> bool:
        """True for the first caller in each stretch of time."""
        cursor = await self._connection.execute(
            "INSERT INTO cursors (name, value) VALUES (%s, '')"
            " ON CONFLICT (name) DO UPDATE SET moved_at = now()"
            " WHERE cursors.moved_at < now() - %s",
            (name, every),
        )
        return cursor.rowcount == 1

    async def forget_older_than(self, prefix: str, moment: datetime) -> int:
        cursor = await self._connection.execute(
            "DELETE FROM cursors WHERE starts_with(name, %s) AND moved_at < %s", (prefix, moment)
        )
        return cursor.rowcount

    async def forget(self, name: str) -> None:
        await self._connection.execute("DELETE FROM cursors WHERE name = %s", (name,))


def _vector(embedding: list[float] | None) -> Vector | None:
    return None if embedding is None else Vector(embedding)
