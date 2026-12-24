"""What the services need from the outside world. Each protocol has a real adapter and a fake."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

from commerce_hub.contracts import (
    Article,
    Author,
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

# The language model


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] | None  # None when the model did not write valid JSON


@dataclass(frozen=True, slots=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0  # all of them, the cached ones included
    cached_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal(0)

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.cached_tokens + other.cached_tokens,
            self.output_tokens + other.output_tokens,
            self.cost_usd + other.cost_usd,
        )


class Stop(StrEnum):
    ANSWERED = "answered"
    WANTS_TOOLS = "wants_tools"
    REFUSED = "refused"  # by the safety rules of the provider
    CUT = "cut"  # the answer did not fit, so nothing in it can be used


@dataclass(frozen=True, slots=True)
class ModelReply:
    stop: Stop
    text: str = ""
    calls: tuple[ToolCall, ...] = ()
    usage: Usage = Usage()


@dataclass(frozen=True, slots=True)
class Utterance:
    author: Author
    text: str


class Dialogue(Protocol):
    """One answer in the making. It keeps what the provider wants back word for word."""

    async def next(self, results: Sequence[ToolResult] = (), note: str = "") -> ModelReply:
        """Go on after the tools have run, or after a note of the hub."""
        ...


class LanguageModel(Protocol):
    @property
    def name(self) -> str: ...

    async def check(self) -> None:
        """Raise unless the provider answers and knows the key and the model."""
        ...

    def start(
        self, system: str, history: Sequence[Utterance], tools: Sequence[ToolSpec]
    ) -> Dialogue:
        """The history ends with the customer."""
        ...


class Embedder(Protocol):
    @property
    def name(self) -> str:
        """The model: what two of them make of a text cannot be compared."""
        ...

    async def documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One request for all of them, so a few at a time."""
        ...

    async def query(self, text: str) -> list[float]: ...


class Lemmatizer(Protocol):
    def lemmas(self, text: str) -> list[str]:
        """Words in their dictionary form, in the order of the text, without the empty ones."""
        ...


# Channels


class ChannelSender(Protocol):
    async def send(self, chat_id: str, message: Message, *, is_late: bool) -> None:
        """Refused: the customer cannot be reached. Unavailable: later may work.

        Late: the time in which the messenger lets everybody reply is over.
        """
        ...

    async def show_typing(self, chat_id: str) -> None: ...


# The shop


class BackOffice(Protocol):
    """Products and orders: Odoo or KeyCRM."""

    name: str

    async def changed_cards(self, since: str | None, after: str | None) -> Page[Card]:
        """A part of the cards that changed. The next part starts after next_id, the next round
        starts since as_of. Without since: all of them.
        """
        ...

    async def offers(self, skus: Sequence[str]) -> list[Offer]: ...

    async def place_order(self, proposal: Proposal) -> PlacedOrder:
        """Safe to repeat: one proposal makes one order."""
        ...

    async def order_status(self, number: str, phone: str) -> OrderStatus | None:
        """None when there is no such order for this phone."""
        ...


class Library(Protocol):
    async def changed_articles(self, since: str | None) -> Page[Article]: ...


class Courier(Protocol):
    """Where a parcel can go and what that costs."""

    async def cities(self, query: str) -> list[City]: ...

    async def branches(self, city_ref: str, query: str) -> list[Branch]: ...

    async def delivery_price(
        self, items: Sequence[tuple[str, int]], city_ref: str, branch_ref: str | None
    ) -> DeliveryPrice: ...


class Inbox(Protocol):
    """Where people of the shop read conversations and answer them."""

    async def mirror(
        self,
        conversation: Conversation,
        messages: Sequence[Message],
        reply_until: datetime | None,
    ) -> None:
        """Bring the copy there up to date. Safe to repeat."""
        ...


class Callbacks(Protocol):
    """Where people find a customer to contact, when they cannot answer the chat itself."""

    async def ask_to_contact(
        self, conversation: Conversation, messages: Sequence[Message]
    ) -> None: ...


class ShopSystem(Protocol):
    """What only a full shop system does. KeyCRM talks to marketplaces and 1C by itself."""

    async def import_marketplace_order(self, order: MarketplaceOrder) -> StoredOrder:
        """It needs a person when something in it is odd. Until then it is not confirmed."""
        ...

    async def cancel_marketplace_order(
        self, marketplace: Marketplace, order_id: str
    ) -> StoredOrder | None:
        """It needs a person when the goods have left already. None: it never came here."""
        ...

    async def changed_listings(self, marketplace: Marketplace) -> list[Listing]: ...

    async def report_listings(self, outcomes: Sequence[ListingOutcome]) -> None: ...

    async def import_products(self, session: str, rows: list[dict[str, Any]]) -> list[str]:
        """The problems, in words for the person who looks after 1C."""
        ...

    async def import_offers(self, session: str, rows: list[dict[str, Any]]) -> list[str]: ...

    async def orders_for_1c(self) -> list[dict[str, Any]]: ...

    async def orders_taken_by_1c(self, session: str, ids: list[int]) -> None: ...


# Marketplaces


class MarketplaceShop(Protocol):
    marketplace: Marketplace

    async def orders(self, since: str | None, after: str | None) -> Page[MarketplaceOrder]:
        """A part of the orders that are open or were cancelled lately. An order may come again."""
        ...

    async def accept(self, order_id: str) -> None: ...

    async def cancel(self, order_id: str, reason: CancelReason) -> None: ...

    async def ship(self, order_id: str, tracking: str) -> None: ...

    async def update_listings(self, listings: Sequence[Listing]) -> list[ListingOutcome]: ...


# People


class TeamNotifier(Protocol):
    async def notify(self, kind: str, title: str, details: dict[str, Any]) -> None:
        """Tell the shop's people. How they are reached is decided in n8n."""
        ...
