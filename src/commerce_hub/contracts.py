"""Words that every part of the hub shares.

Money is a Decimal in hryvnias unless a currency says otherwise, and travels in JSON as text. Times
are aware and in UTC. An "external" id was given by somebody else: a messenger, a marketplace.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

Money = Annotated[
    Decimal, PlainSerializer(lambda value: f"{value:.2f}", return_type=str, when_used="json")
]


class Frozen(BaseModel):
    """A value. Unknown keys are ignored, because other systems add fields without asking."""

    model_config = ConfigDict(frozen=True, extra="ignore")


# Conversations


class Channel(StrEnum):
    WEB = "web"
    TELEGRAM = "telegram"
    INSTAGRAM = "instagram"
    MESSENGER = "messenger"


class Handler(StrEnum):
    """Who answers the customer now."""

    ASSISTANT = "assistant"
    WAITING = "waiting"  # handed over, and no person has answered yet
    OPERATOR = "operator"
    CLOSED = "closed"


class Greeting(StrEnum):
    """What the customer has to hear before the assistant answers next."""

    INTRODUCTION = "introduction"
    BACK_FROM_A_PERSON = "back_from_a_person"


class Author(StrEnum):
    CUSTOMER = "customer"
    ASSISTANT = "assistant"
    OPERATOR = "operator"


class Delivery(StrEnum):
    RECEIVED = "received"
    QUEUED = "queued"
    SENT = "sent"
    FAILED = "failed"


class HandoffReason(StrEnum):
    ASKED_FOR_PERSON = "asked_for_person"
    COMPLAINT = "complaint"
    RETURN = "return"
    ORDER_CHANGE = "order_change"
    UNKNOWN_ANSWER = "unknown_answer"
    ASSISTANT_FAILED = "assistant_failed"
    BUDGET = "budget"


class Button(Frozen):
    title: str
    action: str  # comes back when the button is pressed; Telegram allows 64 bytes


class Incoming(Frozen):
    """A message of a customer, in the one form that every channel is turned into."""

    channel: Channel
    chat_id: str
    event_id: str
    text: str = ""
    action: str | None = None  # of the button that was pressed
    attachment: Literal["photo", "voice", "video", "file", "other"] | None = None
    customer_name: str | None = None
    sent_at: datetime


class AnsweredElsewhere(Frozen):
    """A person of the shop wrote to the customer past the hub, in the messenger's own inbox."""

    channel: Channel
    chat_id: str
    event_id: str
    text: str
    sent_at: datetime


class Conversation(Frozen):
    id: UUID
    channel: Channel
    chat_id: str
    customer_name: str | None
    customer_phone: str | None
    handler: Handler
    revision: int
    handoff_reason: HandoffReason | None
    handoff_summary: str | None
    handoff_at: datetime | None
    episode_started_at: datetime
    greeting: Greeting | None  # None: the customer knows already that a program answers
    last_customer_seq: int | None
    last_customer_at: datetime | None
    answered_seq: int  # the customer's messages up to this one have got their answer

    @property
    def has_unanswered(self) -> bool:
        return self.last_customer_seq is not None and self.last_customer_seq > self.answered_seq


class Message(Frozen):
    id: UUID
    seq: int  # grows within the whole hub, so it orders messages and resumes a stream
    conversation_id: UUID
    author: Author
    text: str
    buttons: tuple[Button, ...] = ()
    delivery: Delivery
    error: str | None = None
    created_at: datetime


# The shop


class Card(Frozen):
    """A product as the catalogue describes it, without price and stock: those are asked live."""

    sku: str
    group: str
    name: str
    category: str = ""
    description: str = ""
    attributes: dict[str, str] = Field(default_factory=dict)
    active: bool = True


class Offer(Frozen):
    """Price and stock at this second."""

    sku: str
    name: str
    price: Money
    currency: str = "UAH"
    available: int | None = None  # None: the shop does not count this product


class Article(Frozen):
    id: str
    title: str
    topic: str
    text: str
    active: bool = True


class Page[Row](Frozen):
    rows: tuple[Row, ...]
    next_id: str | None = None  # where the next part of this round starts, None after the last
    as_of: str | None = None  # where the next round starts
    unreadable: dict[str, str] = Field(default_factory=dict)  # by id, why


# Delivery


class City(Frozen):
    ref: str
    name: str
    area: str = ""
    kind: str = ""


class Branch(Frozen):
    ref: str
    number: str
    name: str
    kind: Literal["branch", "locker"] = "branch"
    max_weight: float | None = None


class DeliveryPrice(Frozen):
    available: bool
    reason: str | None = None
    price: Money | None = None
    paid_by_shop: bool = False
    arrives_on: date | None = None


# Orders


class Payment(StrEnum):
    CASH_ON_DELIVERY = "cash_on_delivery"
    PREPAID = "prepaid"


class OrderLine(Frozen):
    sku: str
    name: str
    quantity: int = Field(ge=1, le=99)
    price: Money

    @property
    def total(self) -> Decimal:
        return self.price * self.quantity


class Proposal(Frozen):
    """An order as the customer sees it before saying yes. What they confirm is exactly this."""

    id: UUID
    conversation_id: UUID
    lines: tuple[OrderLine, ...]
    first_name: str
    last_name: str
    phone: str
    city: City | None = None
    branch: Branch | None = None
    address: str = ""  # where the back office has no directory of branches
    payment: Payment
    delivery_price: Money | None = None
    delivery_paid_by_shop: bool = False

    @property
    def total(self) -> Decimal:
        return sum((line.total for line in self.lines), Decimal(0))

    def asks_for_the_same_as(self, other: "Proposal") -> bool:
        """The price of the delivery may differ: the courier sets it, not the customer."""
        besides = {"id", "delivery_price", "delivery_paid_by_shop"}
        return self.model_dump(exclude=besides) == other.model_dump(exclude=besides)


class PlacedOrder(Frozen):
    number: str = Field(validation_alias="order")
    total: Money


class Parcel(Frozen):
    number: str
    state: str
    status: str = ""
    city: str = ""
    branch: str = ""
    free_until: date | None = None


class OrderStatus(Frozen):
    number: str
    state: str  # a word of Odoo's module, or what the shop calls it in KeyCRM
    total: Money
    currency: str = "UAH"
    parcel: Parcel | None = None


# Marketplaces


class Marketplace(StrEnum):
    ROZETKA = "rozetka"
    PROM = "prom"


class CancelReason(StrEnum):
    """Why the shop cancels an order of a marketplace. A person chooses it in Odoo."""

    NO_STOCK = "no_stock"
    CUSTOMER = "customer"  # changed their mind
    UNREACHABLE = "unreachable"


class MarketplaceLine(Frozen):
    external_id: str
    sku: str = ""
    name: str
    quantity: float
    price: Money


class MarketplaceOrder(Frozen):
    marketplace: Marketplace
    id: str
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    branch_ref: str = ""
    delivery_text: str = ""
    cash_on_delivery: bool | None = None  # None: not clear, so a person has to find out
    payment_text: str = ""
    lines: tuple[MarketplaceLine, ...]
    total: Money
    comment: str = ""
    cancelled: bool = False
    is_sent: bool = False  # the parcel has a waybill or has arrived


class StoredOrder(Frozen):
    """An order of a marketplace in the shop's own system."""

    number: str
    needs_person: bool


class Listing(Frozen):
    """What a marketplace should show for one item."""

    id: int
    external_id: str
    price: Money
    quantity: int


class ListingOutcome(Frozen):
    listing: Listing
    problem: str | None = None

    @classmethod
    def all_accepted(cls, listings: tuple[Listing, ...]) -> tuple[Self, ...]:
        return tuple(cls(listing=listing) for listing in listings)
