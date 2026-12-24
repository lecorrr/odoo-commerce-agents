"""Who answers a conversation. One table, so that the assistant can never talk over a person."""

from datetime import datetime, timedelta
from enum import StrEnum

from commerce_hub.contracts import Channel, Greeting, Handler


class DeskEvent(StrEnum):
    CUSTOMER_WROTE = "customer_wrote"
    HANDED_OVER = "handed_over"  # by the assistant
    TAKEN_OVER = "taken_over"  # by a person: they pressed the button or simply answered
    GIVEN_BACK = "given_back"
    CLOSED = "closed"


_MOVES: dict[DeskEvent, dict[Handler, Handler]] = {
    DeskEvent.CUSTOMER_WROTE: {Handler.CLOSED: Handler.ASSISTANT},
    DeskEvent.HANDED_OVER: {
        Handler.ASSISTANT: Handler.WAITING,
        # An order can fail after a person has closed the chat, and then somebody is needed again.
        Handler.CLOSED: Handler.WAITING,
    },
    DeskEvent.TAKEN_OVER: {
        Handler.ASSISTANT: Handler.OPERATOR,
        Handler.WAITING: Handler.OPERATOR,
        Handler.CLOSED: Handler.OPERATOR,
    },
    DeskEvent.GIVEN_BACK: {
        Handler.WAITING: Handler.ASSISTANT,
        Handler.OPERATOR: Handler.ASSISTANT,
    },
    DeskEvent.CLOSED: {
        Handler.ASSISTANT: Handler.CLOSED,
        Handler.WAITING: Handler.CLOSED,
        Handler.OPERATOR: Handler.CLOSED,
    },
}


def after(event: DeskEvent, handler: Handler) -> Handler:
    """Who answers after the event. An event that makes no sense now changes nothing."""
    return _MOVES[event].get(handler, handler)


def ends_the_episode(event: DeskEvent, handler: Handler) -> bool:
    """What is written after a conversation was closed belongs to a new one, with a new history.

    It begins at once and not with the customer's next message: they may well answer the news about
    a parcel that was sent to them in between.
    """
    return event is DeskEvent.CLOSED and handler is not Handler.CLOSED


def greeting_after(
    event: DeskEvent, handler: Handler, greeting: Greeting | None
) -> Greeting | None:
    """A customer always knows whether a person or a program writes to them."""
    if event is DeskEvent.CLOSED:
        return Greeting.INTRODUCTION
    if event is DeskEvent.GIVEN_BACK and handler is Handler.OPERATOR:
        return greeting or Greeting.BACK_FROM_A_PERSON
    return greeting


# Meta lets a shop answer freely for a day after the customer's last message. A person may use the
# Human Agent tag for a week. Automatic messages may not use it.
_META = frozenset({Channel.INSTAGRAM, Channel.MESSENGER})
_FREE_WINDOW = timedelta(hours=24)
_PERSON_WINDOW = timedelta(days=7)


def reply_until(
    channel: Channel, last_customer_at: datetime | None, *, by_person: bool
) -> datetime | None:
    """When the channel stops accepting a reply. None: never, or the customer has not written yet
    and only the messenger can tell.
    """
    if channel not in _META or last_customer_at is None:
        return None
    return last_customer_at + (_PERSON_WINDOW if by_person else _FREE_WINDOW)


_SILENCE_OF_A_PERSON = timedelta(days=1)


def person_has_left(channel: Channel, last_word_at: datetime | None, now: datetime) -> bool:
    """For a shop where nobody gives a chat back. A person can only be writing in the messenger's
    own inbox there, and of our channels those of Meta have one.
    """
    if channel not in _META or last_word_at is None:
        return True
    return now - last_word_at >= _SILENCE_OF_A_PERSON
