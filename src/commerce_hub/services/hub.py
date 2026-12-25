"""All services put together. What they talk to comes from outside, so tests bring stand-ins."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from commerce_hub.contracts import Channel
from commerce_hub.core.prompt import Prompt, Shop
from commerce_hub.ports import (
    BackOffice,
    Callbacks,
    ChannelSender,
    Courier,
    Embedder,
    Inbox,
    LanguageModel,
    Lemmatizer,
    Library,
    MarketplaceShop,
    ShopSystem,
    TeamNotifier,
)
from commerce_hub.services.assistant import Assistant
from commerce_hub.services.automation import Automation
from commerce_hub.services.desk import Desk, Now
from commerce_hub.services.housekeeping import Housekeeping, Retention
from commerce_hub.services.indexing import Indexing
from commerce_hub.services.intake import Intake
from commerce_hub.services.marketplaces import Marketplaces, MarketplaceSync
from commerce_hub.services.notices import Notices
from commerce_hub.services.office_events import OfficeEvents
from commerce_hub.services.onec import OneC
from commerce_hub.services.orders import Orders
from commerce_hub.services.people import Contact, Mirror
from commerce_hub.services.queue import Crew, Queue, Routine, Work
from commerce_hub.services.search import Search
from commerce_hub.services.sending import Sending
from commerce_hub.services.tools import Tools
from commerce_hub.services.turns import Turns
from commerce_hub.store.database import Database
from commerce_hub.store.signals import Signals

_KYIV = ZoneInfo("Europe/Kyiv")
# With the pauses of core.backoff these are days: enough for a system that is down over a weekend.
_UNTIL_IT_IS_BACK = 40


@dataclass(frozen=True, slots=True)
class Outside:
    """The systems around the hub, each behind its port."""

    office: BackOffice
    library: Library
    model: LanguageModel
    lemmatizer: Lemmatizer
    notifier: TeamNotifier
    senders: Mapping[Channel, ChannelSender]
    courier: Courier | None = None
    inbox: Inbox | None = None
    callbacks: Callbacks | None = None
    system: ShopSystem | None = None
    marketplaces: tuple[MarketplaceShop, ...] = ()
    embedder: Embedder | None = None


@dataclass(frozen=True, slots=True)
class Rules:
    """What the shop decides about its own hub."""

    shop: Shop
    prompt_source: str
    time_zone: ZoneInfo = _KYIV
    answer_minutes: int = 15
    messages_per_minute: int = 20
    daily_budget_usd: Decimal = Decimal(20)
    longest_answer: timedelta = timedelta(seconds=60)
    answers_at_once: int = 32
    onec_price_type: str = "Роздрібна"
    index_every: timedelta = timedelta(minutes=1)
    retention: Retention = field(default_factory=Retention)


@dataclass(frozen=True, slots=True)
class Hub:
    intake: Intake
    office_events: OfficeEvents
    automation: Automation
    onec: OneC | None
    queue: Queue
    crews: tuple[Crew, ...]


def build_hub(
    database: Database, signals: Signals, outside: Outside, rules: Rules, now: Now
) -> Hub:
    if (outside.inbox is None) == (outside.callbacks is None):
        raise ValueError("people get either an inbox or requests to call, and exactly one of them")
    desk = Desk(
        rules.shop,
        now,
        answer_minutes=rules.answer_minutes,
        people_answer_here=outside.inbox is not None,
    )
    onec = (
        OneC(database, outside.system, now, price_type=rules.onec_price_type)
        if outside.system
        else None
    )
    works = {
        **_conversation_works(database, desk, outside, rules, now),
        **_system_works(database, outside, onec),
        "notify": Work(Notices(outside.notifier).run, attempts=8),
    }
    routines = _routines(database, outside, rules, now)
    slow = frozenset({"onec_import"} if onec else ()) | frozenset(routines)
    # What people of the shop read. No customer has to wait behind it.
    for_people = frozenset(works) & {"mirror", "contact"}
    return Hub(
        intake=Intake(database, desk, now, messages_per_minute=rules.messages_per_minute),
        office_events=OfficeEvents(database, desk),
        automation=Automation(database, desk, rules.shop, now),
        onec=onec,
        queue=Queue(database, signals, works, routines),
        crews=(
            Crew(rules.answers_at_once, frozenset({"turn"})),
            Crew(8, frozenset(works) - slow - for_people - {"turn"}),
            Crew(4, for_people),
            Crew(3, slow),
        ),
    )


def _conversation_works(
    database: Database, desk: Desk, outside: Outside, rules: Rules, now: Now
) -> dict[str, Work]:
    prompt = Prompt.parse(
        rules.prompt_source, rules.shop, knows_branches=outside.courier is not None
    )
    search = Search(database, outside.lemmatizer, outside.embedder)
    tools = Tools(outside.office, outside.courier, search, rules.shop.product_page)
    turns = Turns(
        database,
        desk,
        Assistant(outside.model, prompt, tools),
        outside.senders,
        now,
        time_zone=rules.time_zone,
        daily_budget_usd=rules.daily_budget_usd,
        longest_answer=rules.longest_answer,
    )
    sending = Sending(database, desk, outside.senders, now)
    orders = Orders(database, desk, outside.office, news_come_here=outside.inbox is not None)
    works = {
        # A customer waits for this one, so after the second failure a person takes over.
        "turn": Work(
            turns.run,
            attempts=2,
            timeout=rules.longest_answer + timedelta(seconds=30),
            give_up=turns.give_up,
        ),
        "send": Work(sending.run, attempts=6, give_up=sending.give_up),
        "place_order": Work(orders.run, attempts=5, give_up=orders.give_up),
    }
    if outside.inbox:
        works["mirror"] = Work(
            Mirror(database, outside.inbox).run,
            attempts=_UNTIL_IT_IS_BACK,
            title="копія чату в Odoo",
        )
    if outside.callbacks:
        contact = Contact(database, desk, outside.callbacks)
        works["contact"] = Work(
            contact.run,
            attempts=_UNTIL_IT_IS_BACK,
            title="прохання зателефонувати клієнтові",
            tell_each=True,
        )
    return works


def _system_works(database: Database, outside: Outside, onec: OneC | None) -> dict[str, Work]:
    works: dict[str, Work] = {}
    if onec:
        works["onec_import"] = Work(
            onec.run, attempts=3, timeout=timedelta(minutes=15), give_up=onec.give_up
        )
    if outside.system and outside.marketplaces:
        marketplaces = Marketplaces(_syncs(database, outside, outside.system))
        works["marketplace_order"] = Work(
            marketplaces.bring_order,
            attempts=_UNTIL_IT_IS_BACK,
            title="записати в Odoo замовлення з маркетплейсу",
            tell_each=True,
        )
        works["marketplace_action"] = Work(
            marketplaces.act,
            attempts=_UNTIL_IT_IS_BACK,
            title="передати рішення про замовлення маркетплейсу",
            tell_each=True,
        )
    return works


def _routines(database: Database, outside: Outside, rules: Rules, now: Now) -> dict[str, Routine]:
    indexing = Indexing(
        database, outside.office, outside.library, outside.lemmatizer, outside.embedder
    )
    housekeeping = Housekeeping(database, now, rules.retention)
    routines = {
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
        "housekeeping": Routine(
            housekeeping.run, timedelta(hours=1), title="видалення старих даних"
        ),
    }
    if outside.system:
        for name, sync in _syncs(database, outside, outside.system).items():
            routines[f"orders_{name}"] = Routine(
                sync.fetch_orders,
                timedelta(minutes=1),
                title=f"отримання замовлень з {name.capitalize()}",
            )
            routines[f"listings_{name}"] = Routine(
                sync.push_listings,
                timedelta(minutes=1),
                title=f"ціни й залишки на {name.capitalize()}",
            )
    return routines


def _syncs(database: Database, outside: Outside, system: ShopSystem) -> dict[str, MarketplaceSync]:
    return {
        shop.marketplace.value: MarketplaceSync(database, system, shop)
        for shop in outside.marketplaces
    }
