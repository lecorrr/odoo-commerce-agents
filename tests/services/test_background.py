"""What the hub does without being asked: copies, marketplaces, 1C, reminders, cleaning."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from commerce_hub.adapters.lemmas import UkrainianLemmatizer
from commerce_hub.contracts import (
    Article,
    Channel,
    Listing,
    MarketplaceLine,
    MarketplaceOrder,
    Page,
    Parcel,
)
from commerce_hub.errors import BadExchange, Refused, Unavailable
from commerce_hub.services.automation import Reminder, ReviewRequest
from commerce_hub.services.indexing import Indexing
from commerce_hub.services.search import Search
from commerce_hub.store.database import Database
from tests.fakes import FakeEmbedder, FakeOffice, tent
from tests.house import House

PRODUCTS = frozenset({"index_products"})
ARTICLES = frozenset({"index_articles"})
ORDERS = frozenset({"orders_prom"})
LISTINGS = frozenset({"listings_prom"})


async def run(house: House, kinds: frozenset[str]) -> None:
    await house.everything_is_due()
    assert await house.hub.queue.run_next(kinds)


# The index


def search(house: House, embedder: FakeEmbedder | None = None) -> Search:
    return Search(house.database, house.outside["lemmatizer"], embedder)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("query", "first"),
    [
        ("намету на двох", "Намет «Край 2»"),  # another form of the word
        ("намт край", "Намет «Край 2»"),  # a typo
        ("доброго дня, а намети двумісні у вас є?", "Намет «Край 2»"),  # and one in a sentence
        ("TENT-2-OR ще є?", "Намет «Край 2»"),
        ("ґазовий", "Газовий балон 230 г"),
        ("газ для пальника", "Газовий балон 230 г"),
        ("а які є кольори?", "Намет «Край 2»"),  # the name of a feature
        ("'; DROP TABLE products; --", None),
        ("& | ! ( ) : * \\ '", None),
        ("до", None),
    ],
)
async def test_products_are_found_by_words(house: House, query: str, first: str | None) -> None:
    groups = await search(house).products(query, 5)
    assert (groups[0][0].name if groups else None) == first


async def test_products_are_found_by_meaning(house: House) -> None:
    class Synonyms(FakeEmbedder):
        async def query(self, text: str) -> list[float]:
            return await super().query("намет" if text == "палатка" else text)

    assert await search(house).products("палатка", 5) == []
    groups = await search(house, Synonyms()).products("палатка", 5)
    assert groups[0][0].category == "Намети"


async def test_variants_come_together_and_the_wanted_one_first(house: House) -> None:
    assert [card.sku for card in await search(house).variants("tent-2-or")] == [
        "TENT-2-OR",
        "TENT-2-GR",
    ]
    assert await search(house).variants("TENT-99") == []


async def test_an_answer_is_found_in_the_right_section(house: House) -> None:
    (best, *_) = await search(house, FakeEmbedder()).articles("коли повернете гроші", 3)
    assert (best.title, best.heading, best.text) == (
        "Повернення",
        "Гроші",
        "Повертаємо за 3 дні.",
    )


async def test_articles_are_found_by_meaning_and_the_best_by_words_is_with_them(
    house: House,
) -> None:
    question = "передумав, а рахунок уже є"

    class Synonyms(FakeEmbedder):
        async def query(self, text: str) -> list[float]:
            return await super().query("повернути" if text == question else text)

    house.build(embedder=FakeEmbedder())
    await run(house, ARTICLES)
    by_words = await search(house).articles(question, 1)
    assert [(s.title, s.heading) for s in by_words] == [("Оплата", "")]
    both = await search(house, Synonyms()).articles(question, 1)
    assert [(s.title, s.heading) for s in both] == [("Повернення", ""), ("Оплата", "")]


async def test_two_words_of_a_question_weigh_more_than_a_short_text(house: House) -> None:
    text = """## Скільки коштує

Замовлення від 3000 грн відправляємо безкоштовно, лишається тільки комісія за переказ, якщо платите
при отриманні. Для менших діє тариф перевізника, він залежить від ваги, міста й відділення.

## За кордон

Ні."""
    house.office.pages = [Page(rows=(), as_of="later")]
    house.office.articles = [Article(id="delivery", title="Доставка", topic="delivery", text=text)]
    async with house.database.transaction() as tx:
        await tx.cursors.move("articles", "{}")
    await run(house, ARTICLES)
    found = await search(house).articles("Скільки коштує доставка?", 2)
    assert [section.heading for section in found] == ["Скільки коштує", "За кордон"]


async def test_an_article_without_an_embedding_yet_is_found_by_its_words(house: House) -> None:
    found = await search(house, FakeEmbedder()).articles("оплатити за рахунком", 2)
    assert found[0].title == "Оплата"


async def test_a_product_that_is_gone_is_not_found(house: House) -> None:
    gone = tent("TENT-2-GR", "зелений").model_copy(update={"active": False})
    house.office.pages = [Page(rows=(gone,), as_of="later still")]
    await run(house, PRODUCTS)
    assert [card.sku for card in await search(house).variants("TENT-2-OR")] == ["TENT-2-OR"]


async def test_a_long_catalogue_comes_page_by_page(house: House) -> None:
    seen: list[tuple[str | None, str | None]] = []
    pages = {
        None: Page(rows=(tent("T-1", "синій"),), next_id="1", as_of="10:00"),
        "1": Page(rows=(tent("T-2", "синій"),), next_id="2", as_of="10:01"),
        "2": Page(rows=(tent("T-3", "синій"),), as_of="10:02"),
    }

    async def changed_cards(since: str | None, after: str | None) -> object:
        seen.append((since, after))
        return pages[after]

    house.office.changed_cards = changed_cards  # type: ignore[assignment,method-assign]
    for _ in range(4):
        await run(house, PRODUCTS)
    # The next round starts from the time of the first page: later pages may have missed changes.
    assert seen == [("later", None), ("later", "1"), ("later", "2"), ("10:00", None)]
    assert len(await search(house).variants("T-1")) == 5


async def test_only_what_is_different_is_indexed_again(house: House) -> None:
    """Every round looks back a few minutes, and KeyCRM always gives everything."""
    embedder = FakeEmbedder()
    house.build(embedder=embedder)
    await run(house, ARTICLES)
    await run(house, PRODUCTS)  # what the house was built with has its embeddings now
    embedder.embedded.clear()
    card = tent("T-1", "синій", group="9")
    article = Article(id="new", title="Самовивіз", topic="delivery", text="Щодня до 19:00.")
    for text in ("Щодня до 19:00.", "Щодня до 19:00.", "Щодня до 20:00."):
        house.office.pages = [Page(rows=(card.model_copy(update={"description": text}),))]
        house.office.articles = [article.model_copy(update={"text": text})]
        async with house.database.transaction() as tx:
            await tx.cursors.move("articles", "{}")
        await run(house, PRODUCTS)
        await run(house, ARTICLES)
    assert len(embedder.embedded) == 4
    gone = article.model_copy(update={"active": False})
    house.office.articles = [gone]
    async with house.database.transaction() as tx:
        await tx.cursors.move("articles", "{}")
    await run(house, ARTICLES)
    async with house.database.transaction() as tx:
        assert "new" not in {known.id for known in await tx.knowledge.articles()}


async def test_another_model_reads_everything_again(house: House) -> None:
    """Vectors of two models cannot be compared, and nothing would say why the search is so bad."""
    seen = []
    for name in ("one", "one", "another"):
        embedder = FakeEmbedder(name)
        house.build(embedder=embedder)
        for _ in range(2):
            await run(house, PRODUCTS)
            await run(house, ARTICLES)
        seen.append(len(embedder.embedded))
    assert seen[1] == 0
    assert seen[2] == len(house.office.cards) + 3, "and the three sections of the articles"


async def test_the_copy_of_another_back_office_is_thrown_away(house: House) -> None:
    """A shop that moves from KeyCRM to Odoo must not answer from the articles it had before."""
    office = FakeOffice()
    office.name = "another"
    office.pages = [Page(rows=(tent("T-1", "синій", group="9"),), as_of="now")]
    office.articles = [Article(id="1", title="Самовивіз", topic="delivery", text="До 19:00.")]
    house.build(office=office, library=office)
    for _ in range(2):  # the second time there is nothing to throw away
        await run(house, PRODUCTS)
        await run(house, ARTICLES)
        async with house.database.transaction() as tx:
            assert [card.sku for card in await tx.catalogue.all_active()] == ["T-1"]
            assert [article.title for article in await tx.knowledge.articles()] == ["Самовивіз"]


async def test_embeddings_that_were_missed_are_filled_in(house: House) -> None:
    embedder = FakeEmbedder()
    embedder.trouble += [Unavailable("embeddings: 503")] * 2
    house.build(embedder=embedder)
    house.office.pages = [Page(rows=(tent("T-1", "синій", group="9"),), as_of="later")]
    await run(house, PRODUCTS)
    async with house.database.transaction() as tx:
        assert [card.sku for card in await tx.catalogue.without_embedding(10)] == ["T-1"]
    await run(house, PRODUCTS)
    async with house.database.transaction() as tx:
        assert await tx.catalogue.without_embedding(10) == []


class Stuck(FakeEmbedder):
    """A server that answers so many requests and takes the next ones without a word."""

    def __init__(self, answers: int = 0) -> None:
        super().__init__()
        self._answers = answers

    async def documents(self, texts: Sequence[str]) -> list[list[float]]:
        await self._wait()
        return [await super(Stuck, self).query(text) for text in texts]

    async def query(self, text: str) -> list[float]:
        await self._wait()
        return await super().query(text)

    async def _wait(self) -> None:
        if not self._answers:
            await asyncio.Event().wait()
        self._answers -= 1


async def test_a_customer_does_not_wait_for_a_model_that_hangs(house: House) -> None:
    lemmatizer = house.outside["lemmatizer"]
    searching = Search(house.database, lemmatizer, Stuck(), patience_seconds=0.05)  # type: ignore[arg-type]
    async with asyncio.timeout(5):
        articles = await searching.articles("коли повернете гроші", 3)
        products = await searching.products("намет", 5)
    assert (articles[0].heading, products[0][0].category) == ("Гроші", "Намети")


async def test_a_model_that_hangs_does_not_hide_the_shop(
    database: Database, lemmatizer: UkrainianLemmatizer
) -> None:
    office = FakeOffice()
    cards = tuple(tent(f"T-{number:02}", "синій", group=str(number)) for number in range(20))
    office.pages = [Page(rows=cards, as_of="later")]

    def indexing(embedder: FakeEmbedder) -> Indexing:
        return Indexing(database, office, office, lemmatizer, embedder, patience_seconds=0.05)

    async def bare() -> tuple[int, int]:
        async with database.transaction() as tx:
            products = await tx.catalogue.without_embedding(100)
            return len(products), len(await tx.knowledge.without_embedding())

    assert not await indexing(Stuck()).products()
    await indexing(Stuck()).articles()
    by_words = Search(database, lemmatizer, None)
    assert len(await by_words.products("намет", 50)) == 20
    assert [found.title for found in await by_words.articles("оплатити рахунок", 5)] == ["Оплата"]
    assert await bare() == (20, 2)

    # A slow one gets there too: what it has answered is kept, and the rest is asked for at once.
    assert await indexing(Stuck(answers=1)).products()
    assert await bare() == (4, 2)
    assert not await indexing(FakeEmbedder()).products()
    await indexing(FakeEmbedder()).articles()
    assert await bare() == (0, 0)


async def test_an_outage_never_stops_a_routine(house: House) -> None:
    house.office.trouble += [Unavailable("Odoo: 502"), Refused("Odoo: 401")]
    for _ in range(3):
        await run(house, PRODUCTS)
    assert ("index_products", "queued", 0) in {
        (job["kind"], job["state"], job["attempts"]) for job in await house.jobs()
    }


# Marketplaces


def order(number: str, **more: object) -> MarketplaceOrder:
    values = {
        "marketplace": "prom",
        "id": number,
        "lines": (MarketplaceLine(external_id="7", name="Намет", quantity=1, price=Decimal(4200)),),
        "total": Decimal(4200),
        **more,
    }
    return MarketplaceOrder.model_validate(values)


async def test_an_order_is_brought_to_odoo_once(house: House) -> None:
    house.marketplace.pages = [
        Page(rows=(order("1"), order("2")), next_id="0", as_of="10:00"),
        Page(rows=(order("0"),), as_of="10:01"),
        Page(rows=(order("2"),), as_of="10:05"),  # the times overlap on purpose
    ]
    for _ in range(3):
        await run(house, ORDERS)
    await house.work()
    assert [found.id for found in house.office.marketplace_orders] == ["1", "2", "0"]
    assert house.notifier.notices == []
    assert house.marketplace.asked == [(None, None), (None, "0"), ("10:00", None)]


async def test_a_cancelled_order_is_cancelled_in_odoo(house: House) -> None:
    house.marketplace.pages = [
        Page(rows=(order("1"),)),
        Page(rows=(order("1", cancelled=True),)),
        Page(rows=(order("1", cancelled=True),)),
    ]
    for _ in range(3):
        await run(house, ORDERS)
    await house.work()
    assert [found.id for found in house.office.marketplace_orders] == ["1"]
    assert house.office.cancelled_orders == ["1"]


async def test_an_order_can_be_cancelled_after_the_hub_has_forgotten_it(house: House) -> None:
    house.marketplace.pages = [Page(rows=(order("1"),)), Page(rows=(order("1", cancelled=True),))]
    await run(house, ORDERS)
    house.clock.advance(days=8)
    await run(house, frozenset({"housekeeping"}))
    await run(house, ORDERS)
    await house.work()
    # Odoo hears of it in any case, and only Odoo knows whether the order is there.
    assert house.office.cancelled_orders == ["1"]


async def test_an_order_that_was_sent_before_the_hub_came_stays_where_it_is(house: House) -> None:
    house.marketplace.pages = [
        Page(rows=(order("1", is_sent=True), order("2"), order("3", is_sent=True, cancelled=True)))
    ]
    await run(house, ORDERS)
    await house.work()
    assert [found.id for found in house.office.marketplace_orders] == ["2"]
    assert house.office.cancelled_orders == ["3"]


async def test_an_order_that_odoo_does_not_take_is_named_to_the_team(house: House) -> None:
    house.marketplace.pages = [Page(rows=(order("1"), order("2")))]
    house.office.trouble += [Refused("Odoo: 422 order.phone"), Refused("Odoo: 422 order.lines")]
    await run(house, ORDERS)
    await house.work()
    told = {(d["marketplace"], d["id"], d["error"]) for _, _, d in house.notifier.notices}
    assert told == {("prom", "1", "Odoo: 422 order.phone"), ("prom", "2", "Odoo: 422 order.lines")}


async def test_an_order_that_cannot_be_read_is_told_once(house: House) -> None:
    house.marketplace.pages = [Page(rows=(), unreadable={"5": "no lines"})] * 2
    for _ in range(2):
        await run(house, ORDERS)
    await house.work()
    ((kind, title, details),) = house.notifier.notices
    assert (kind, details["why"]) == ("unreadable_order", "no lines")
    assert "Замовлення 5 з Prom" in title


async def test_an_order_that_needs_a_person_is_told_to_the_team(house: House) -> None:
    house.office.orders_need_a_person = True
    house.marketplace.pages = [
        Page(rows=(order("1"), order("2", cancelled=True))),
        Page(rows=(order("1", cancelled=True),)),
    ]
    for _ in range(2):
        await run(house, ORDERS)
    await house.work()
    # The second one was cancelled before it came to Odoo, and that is nobody's trouble.
    (kind, title, details), (then, late, _) = house.notifier.notices
    assert (kind, title) == ("order_to_check", "Замовлення S00001 з Prom чекає на перевірку")
    assert details == {"marketplace": "prom", "id": "1", "order": "S00001"}
    assert (then, late) == (
        "cancelled_too_late",
        "Покупець скасував замовлення S00001 з Prom, а воно вже поїхало",
    )


async def test_what_a_person_decided_reaches_the_marketplace_in_order(house: House) -> None:
    house.marketplace.trouble.append(Unavailable("Prom: 503"))
    about = {"marketplace": "prom", "id": "1", "order": "S00001"}
    await house.odoo("marketplace_accepted", **about)  # type: ignore[arg-type]
    await house.odoo("marketplace_shipped", **about, tracking="2045")  # type: ignore[arg-type]
    await house.odoo("marketplace_cancelled", **{**about, "id": "2"}, reason="no_stock")  # type: ignore[arg-type]
    await house.work()
    of_first = [call for call in house.marketplace.calls if call[1] == "1"]
    assert of_first == [("accept", "1"), ("ship", "1", "2045")]
    assert ("cancel", "2", "no_stock") in house.marketplace.calls


async def test_prices_and_stock_go_out_and_problems_come_back(house: House) -> None:
    house.office.listings = [
        Listing(id=1, external_id="a", price=Decimal(100), quantity=3),
        Listing(id=2, external_id="b", price=Decimal(200), quantity=0),
    ]
    house.marketplace.problems = {2: "price is too low"}
    await run(house, LISTINGS)
    assert [(o.listing.id, o.problem) for o in house.office.listing_outcomes] == [
        (1, None),
        (2, "price is too low"),
    ]
    await run(house, LISTINGS)
    assert len(house.office.listing_outcomes) == 2


@pytest.mark.parametrize(("refused", "comes_back_at_once"), [(499, True), (500, False)])
async def test_a_full_batch_of_refused_prices_is_not_sent_in_a_loop(
    house: House, refused: int, comes_back_at_once: bool
) -> None:
    house.office.listings = [
        Listing(id=number, external_id=str(number), price=Decimal(100), quantity=3)
        for number in range(500)
    ]
    house.marketplace.problems = dict.fromkeys(range(refused), "not found")
    await run(house, LISTINGS)
    async with house.database.transaction() as tx:
        cursor = await tx.connection.execute(
            "SELECT run_at <= now() AS due FROM jobs WHERE kind = 'listings_prom'"
        )
        assert await cursor.fetchone() == {"due": comes_back_at_once}


# 1C

IMPORT = """<?xml version="1.0" encoding="UTF-8"?><КоммерческаяИнформация ВерсияСхемы="2.05">
<Каталог><Товары><Товар><Ид>p1</Ид><Артикул>TENT-2</Артикул><Наименование>Намет</Наименование>
</Товар></Товары></Каталог></КоммерческаяИнформация>""".encode()


async def test_a_file_of_1c_goes_to_odoo(house: House) -> None:
    onec = house.hub.onec
    assert onec
    house.office.onec_problems = ["p1: no price"]
    await onec.upload("s1", "import.xml", IMPORT[:100])
    await onec.upload("s1", "import.xml", IMPORT[100:])
    assert (await onec.import_file("s1", "import.xml")).state == "uploading"
    assert (await onec.import_file("s1", "import.xml")).state == "queued"
    await house.work()
    assert (await onec.import_file("s1", "import.xml")).state == "done"
    ((kind, row),) = house.office.onec_rows
    assert (kind, row["sku"]) == ("product", "TENT-2")
    ((notice, title, details),) = house.notifier.notices
    assert (notice, details["problems"]) == ("onec_problems", ["p1: no price"])
    assert "не прийнято рядків: 1" in title


async def test_1c_is_told_what_was_wrong_with_a_file(house: House) -> None:
    onec = house.hub.onec
    assert onec
    await onec.upload("s1", "import.xml", b"<not xml")
    await onec.import_file("s1", "import.xml")
    await house.work()
    file = await onec.import_file("s1", "import.xml")
    assert file.state == "failed"
    assert "XML" in (file.error or "")
    with pytest.raises(BadExchange, match="was not uploaded"):
        await onec.import_file("s1", "offers.xml")


async def test_a_file_can_be_too_large(house: House, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("commerce_hub.services.onec.LARGEST_FILE", 1024 * 1024)
    onec = house.hub.onec
    assert onec
    await onec.upload("s1", "import.xml", b"x" * 1024 * 1024)
    with pytest.raises(BadExchange, match="larger than 1 MB"):
        await onec.upload("s1", "import.xml", b"x")


async def test_orders_count_as_taken_only_after_1c_says_so(house: House) -> None:
    onec = house.hub.onec
    assert onec
    house.office.onec_documents = [
        {
            "id": 7, "number": "S00007", "date": "2026-12-24", "time": "12:00:00",
            "currency": "UAH", "total": "4200.00", "cancelled": False,
            "customer": {"id": 1, "name": "Олена Коваль", "phone": "+380671112233"},
            "comment": "", "lines": [],
        }
    ]  # fmt: skip
    assert "S00007" in (await onec.orders("s1")).decode()
    assert house.office.onec_taken == []
    await onec.orders_taken("s2")  # another session took nothing
    assert house.office.onec_taken == []
    await onec.orders_taken("s1")
    await onec.orders_taken("s1")
    assert house.office.onec_taken == [7]


# Reminders for n8n

PARCEL = Parcel(number="2045", state="arrived", city="Львів", branch="Відділення №5")


async def test_a_reminder_reaches_the_customer_once(house: House) -> None:
    house.model.says("Вітаю!")
    await house.ask("Привіт")
    chat = await house.chat()
    notice = Reminder(kind="parcel_waits", conversation=chat.id, order="S1", parcel=PARCEL)
    assert await house.hub.automation.notify(notice)
    assert await house.hub.automation.notify(notice)
    review = ReviewRequest(kind="review", conversation=chat.id, order="S1")
    assert await house.hub.automation.notify(review)
    await house.work()
    assert ["досі чекає" in text for text in house.sender.texts[-2:]] == [True, False]
    assert "відгук: https://nebokrai.example." in house.sender.texts[-1]


async def test_a_reminder_that_cannot_arrive_is_left_to_a_person(house: House) -> None:
    house.model.says("Вітаю!")
    await house.ask("Привіт", channel=Channel.MESSENGER)
    chat = await house.chat(channel=Channel.MESSENGER)
    house.clock.advance(hours=25)
    notice = Reminder(kind="parcel_waits", conversation=chat.id, order="S1", parcel=PARCEL)
    assert not await house.hub.automation.notify(notice)
    unknown = notice.model_copy(update={"conversation": uuid4()})
    assert not await house.hub.automation.notify(unknown)


async def test_the_numbers_of_a_day(house: House) -> None:
    house.model.says("Вітаю!")
    await house.ask("Привіт")
    house.model.calls("handoff_to_operator", reason="asked_for_person", summary="Хоче людину")
    await house.ask("Людину!")
    start = house.clock() - timedelta(hours=1)
    digest = await house.hub.automation.digest(start, start + timedelta(days=1))
    assert digest == {
        "conversations": {"telegram": 1},
        "answers": {"replied": 1, "handed_over": 1},
        "cost_usd": 0.02,
        "waiting_now": 1,
        "failed_jobs": 0,
    }
    assert (await house.hub.automation.digest(start - timedelta(days=1), start))["answers"] == {}


# Cleaning


async def test_old_things_are_forgotten(house: House, caplog: pytest.LogCaptureFixture) -> None:
    house.model.says("Вітаю!")
    await house.ask("Привіт")
    await house.customer("Свіже", chat_id="43")
    old = house.clock() - timedelta(days=400)
    async with house.database.transaction() as tx:
        await tx.connection.execute(
            "UPDATE conversations SET last_customer_at = %s, episode_started_at = %s"
            " WHERE chat_id = '42'",
            (old, old),
        )
        await tx.connection.execute("UPDATE inbound_events SET received_at = %s", (old,))
        await tx.cursors.move("onec_orders:s1", "[1]")
        await tx.connection.execute(
            "UPDATE cursors SET moved_at = %s WHERE name LIKE 'onec%%'", (old,)
        )
    with caplog.at_level(logging.INFO):
        await run(house, frozenset({"housekeeping"}))
    assert "forgot 1 conversations, 2 events, 1 exchanges of 1C" in caplog.text
    async with house.database.transaction() as tx:
        assert await tx.conversations.find(Channel.TELEGRAM, "42") is None
        assert await tx.conversations.find(Channel.TELEGRAM, "43") is not None
        assert await tx.cursors.get("catalogue") is not None
