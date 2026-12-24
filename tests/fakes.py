"""Stand-ins for everything outside the hub. They keep what they were given, so a test can look."""

from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from commerce_hub.contracts import (
    Article,
    Branch,
    CancelReason,
    Card,
    City,
    Conversation,
    DeliveryPrice,
    Listing,
    ListingOutcome,
    Marketplace,
    MarketplaceOrder,
    Message,
    Offer,
    OrderStatus,
    Page,
    PlacedOrder,
    Proposal,
    StoredOrder,
)
from commerce_hub.errors import HubError
from commerce_hub.ports import (
    Dialogue,
    ModelReply,
    Stop,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
    Utterance,
)

LVIV = City(ref="city-lviv", name="Львів", area="Львівська")
BRANCH = Branch(ref="branch-5", number="5", name="Відділення №5: вул. Городоцька, 120")
LOCKER = Branch(ref="locker-77", number="77", name="Поштомат №77", kind="locker", max_weight=20)


def tent(sku: str, color: str, *, group: str = "1", name: str = "Намет «Край 2»") -> Card:
    return Card(
        sku=sku,
        group=group,
        name=name,
        category="Намети",
        description="Двомісний намет для літніх походів, вага 2,1 кг.",
        attributes={"Колір": color, "Місць": "2"},
    )


GOODS = [
    (tent("TENT-2-GR", "зелений"), "4200.00", 5),
    (tent("TENT-2-OR", "помаранчевий"), "4200.00", 1),
    (tent("TENT-4", "сірий", group="2", name="Намет «Край 4»"), "7900.00", 0),
    (
        Card(sku="GAS-230", group="3", name="Газовий балон 230 г", category="Пальники і газ"),
        "149.50",
        None,
    ),
]
ARTICLES = [
    Article(
        id="returns",
        title="Повернення",
        topic="returns",
        text="Повернути товар можна протягом 14 днів.\n\n## Гроші\n\nПовертаємо за 3 дні.",
    ),
    Article(
        id="payment",
        title="Оплата",
        topic="payment",
        text="Оплатити можна при отриманні або наперед за рахунком.",
    ),
]


class Fallible:
    """Raises the trouble it was given, as often as it was told to."""

    def __init__(self) -> None:
        self.trouble: list[HubError] = []

    def _maybe_fail(self) -> None:
        if self.trouble:
            raise self.trouble.pop(0)


class FakeOffice(Fallible):
    """A shop in memory. It plays every port that Odoo does."""

    name = "fake"

    def __init__(self) -> None:
        super().__init__()
        self.cards = {card.sku: card for card, _, _ in GOODS}
        self.offered = {
            card.sku: Offer(sku=card.sku, name=card.name, price=Decimal(price), available=stock)
            for card, price, stock in GOODS
        }
        self.articles = list(ARTICLES)
        self.pages: list[Page[Card]] = []
        self.proposals: list[Proposal] = []
        self.statuses: dict[tuple[str, str], OrderStatus] = {}
        self.quote = DeliveryPrice(
            available=True, price=Decimal("95.00"), arrives_on=date(2026, 12, 27)
        )
        self.chats: dict[UUID, Conversation] = {}
        self.messages: dict[UUID, Message] = {}
        self.reply_until: datetime | None = None
        self.contacts: list[tuple[Conversation, list[str]]] = []
        self.marketplace_orders: list[MarketplaceOrder] = []
        self.cancelled_orders: list[str] = []
        self.orders_need_a_person = False
        self.listings: list[Listing] = []
        self.listing_outcomes: list[ListingOutcome] = []
        self.onec_rows: list[tuple[str, dict[str, Any]]] = []
        self.onec_problems: list[str] = []
        self.onec_documents: list[dict[str, Any]] = []
        self.onec_taken: list[int] = []

    async def changed_cards(self, since: str | None, after: str | None) -> Page[Card]:
        self._maybe_fail()
        if self.pages:
            return self.pages.pop(0)
        return Page[Card](rows=() if since else tuple(self.cards.values()), as_of="later")

    async def changed_articles(self, since: str | None) -> Page[Article]:
        self._maybe_fail()
        return Page[Article](rows=() if since else tuple(self.articles), as_of="later")

    async def offers(self, skus: Sequence[str]) -> list[Offer]:
        self._maybe_fail()
        return [self.offered[sku] for sku in skus if sku in self.offered]

    async def place_order(self, proposal: Proposal) -> PlacedOrder:
        self._maybe_fail()
        if proposal not in self.proposals:
            self.proposals.append(proposal)
        number = self.proposals.index(proposal) + 1
        return PlacedOrder(order=f"S{number:05}", total=proposal.total)

    async def order_status(self, number: str, phone: str) -> OrderStatus | None:
        self._maybe_fail()
        return self.statuses.get((number, phone))

    async def cities(self, query: str) -> list[City]:
        self._maybe_fail()
        return [LVIV] if query.casefold().startswith("льв") else []

    async def branches(self, city_ref: str, query: str) -> list[Branch]:
        self._maybe_fail()
        return [branch for branch in (BRANCH, LOCKER) if query in branch.name]

    async def delivery_price(
        self, items: Sequence[tuple[str, int]], city_ref: str, branch_ref: str | None
    ) -> DeliveryPrice:
        self._maybe_fail()
        return self.quote

    async def mirror(
        self,
        conversation: Conversation,
        messages: Sequence[Message],
        reply_until: datetime | None,
    ) -> None:
        self._maybe_fail()
        self.chats[conversation.id] = conversation
        self.messages.update({message.id: message for message in messages})
        self.reply_until = reply_until

    async def ask_to_contact(self, conversation: Conversation, messages: Sequence[Message]) -> None:
        self._maybe_fail()
        self.contacts.append((conversation, [message.text for message in messages]))

    async def import_marketplace_order(self, order: MarketplaceOrder) -> StoredOrder:
        self._maybe_fail()
        self.marketplace_orders.append(order)
        return StoredOrder(number="S00001", needs_person=self.orders_need_a_person)

    async def cancel_marketplace_order(
        self, marketplace: Marketplace, order_id: str
    ) -> StoredOrder | None:
        self._maybe_fail()
        self.cancelled_orders.append(order_id)
        if order_id not in [order.id for order in self.marketplace_orders]:
            return None
        return StoredOrder(number="S00001", needs_person=self.orders_need_a_person)

    async def changed_listings(self, marketplace: Marketplace) -> list[Listing]:
        self._maybe_fail()
        listings, self.listings = self.listings[:500], self.listings[500:]
        return listings

    async def report_listings(self, outcomes: Sequence[ListingOutcome]) -> None:
        self._maybe_fail()
        self.listing_outcomes += outcomes

    async def import_products(self, session: str, rows: list[dict[str, Any]]) -> list[str]:
        self._maybe_fail()
        self.onec_rows += [("product", row) for row in rows]
        return self.onec_problems if rows else []

    async def import_offers(self, session: str, rows: list[dict[str, Any]]) -> list[str]:
        self._maybe_fail()
        self.onec_rows += [("offer", row) for row in rows]
        return []

    async def orders_for_1c(self) -> list[dict[str, Any]]:
        self._maybe_fail()
        return self.onec_documents

    async def orders_taken_by_1c(self, session: str, ids: list[int]) -> None:
        self._maybe_fail()
        self.onec_taken += ids


class FakeSender(Fallible):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[Message] = []
        self.late: list[bool] = []
        self.typing = 0

    async def send(self, chat_id: str, message: Message, *, is_late: bool) -> None:
        self._maybe_fail()
        self.sent.append(message)
        self.late.append(is_late)

    async def show_typing(self, chat_id: str) -> None:
        self.typing += 1

    @property
    def texts(self) -> list[str]:
        return [message.text for message in self.sent]


class FakeMarketplace(Fallible):
    marketplace = Marketplace.PROM

    def __init__(self) -> None:
        super().__init__()
        self.pages: list[Page[MarketplaceOrder]] = []
        self.asked: list[tuple[str | None, str | None]] = []
        self.calls: list[tuple[str, ...]] = []
        self.problems: dict[int, str] = {}

    async def orders(self, since: str | None, after: str | None) -> Page[MarketplaceOrder]:
        self._maybe_fail()
        self.asked.append((since, after))
        return self.pages.pop(0) if self.pages else Page[MarketplaceOrder](rows=())

    async def accept(self, order_id: str) -> None:
        self._maybe_fail()
        self.calls.append(("accept", order_id))

    async def cancel(self, order_id: str, reason: CancelReason) -> None:
        self.calls.append(("cancel", order_id, reason.value))

    async def ship(self, order_id: str, tracking: str) -> None:
        self.calls.append(("ship", order_id, tracking))

    async def update_listings(self, listings: Sequence[Listing]) -> list[ListingOutcome]:
        self._maybe_fail()
        return [
            ListingOutcome(listing=listing, problem=self.problems.get(listing.id))
            for listing in listings
        ]


class FakeNotifier(Fallible):
    def __init__(self) -> None:
        super().__init__()
        self.notices: list[tuple[str, str, dict[str, Any]]] = []

    async def notify(self, kind: str, title: str, details: dict[str, Any]) -> None:
        self._maybe_fail()
        self.notices.append((kind, title, details))


class FakeEmbedder(Fallible):
    """Texts that share a word are close to each other."""

    words = ("намет", "газ", "повернути", "оплатити")

    def __init__(self, name: str = "fake") -> None:
        super().__init__()
        self.name = name
        self.embedded: list[str] = []

    async def documents(self, texts: Sequence[str]) -> list[list[float]]:
        self._maybe_fail()
        self.embedded += texts
        return [await self.query(text) for text in texts]

    async def query(self, text: str) -> list[float]:
        vector = [0.01] * 768
        for place, word in enumerate(self.words):
            if word in text.casefold():
                vector[place] = 1.0
        return vector


type Scripted = ModelReply | HubError | Callable[[Sequence[ToolResult]], ModelReply]


class Puppet:
    """A model that says what the test tells it to, and remembers what it was shown."""

    name = "puppet"

    def __init__(self) -> None:
        self.script: list[Scripted] = []
        self.histories: list[list[Utterance]] = []
        self.results: list[ToolResult] = []
        self.notes: list[str] = []
        self.system = ""
        self.tools: tuple[str, ...] = ()
        self.on_step: Callable[[], Any] | None = None

    async def check(self) -> None:
        return

    def says(self, text: str) -> None:
        self.script.append(
            ModelReply(Stop.ANSWERED, text, usage=Usage(100, 50, 20, Decimal("0.01")))
        )

    def calls(self, tool: str, **arguments: Any) -> None:
        call = ToolCall(f"call_{uuid4().hex[:6]}", tool, arguments)
        usage = Usage(100, 0, 20, Decimal("0.01"))
        self.script.append(ModelReply(Stop.WANTS_TOOLS, "", (call,), usage))

    def stops(self, stop: Stop) -> None:
        self.script.append(ModelReply(stop))

    def start(
        self, system: str, history: Sequence[Utterance], tools: Sequence[ToolSpec]
    ) -> Dialogue:
        self.system = system
        self.histories.append(list(history))
        self.tools = tuple(tool.name for tool in tools)
        return _PuppetDialogue(self)


class _PuppetDialogue:
    def __init__(self, puppet: Puppet) -> None:
        self._puppet = puppet

    async def next(self, results: Sequence[ToolResult] = (), note: str = "") -> ModelReply:
        puppet = self._puppet
        puppet.results += results
        if note:
            puppet.notes.append(note)
        if puppet.on_step:
            action, puppet.on_step = puppet.on_step, None
            await action()
        if not puppet.script:
            raise AssertionError("the model was asked once more than the test expected")
        planned = puppet.script.pop(0)
        if isinstance(planned, HubError):
            raise planned
        return planned if isinstance(planned, ModelReply) else planned(results)
