from datetime import UTC, datetime, timedelta

import pytest

from commerce_hub.contracts import Channel, Greeting, Handler
from commerce_hub.core.desk import (
    DeskEvent,
    after,
    ends_the_episode,
    greeting_after,
    reply_until,
)

ASSISTANT, WAITING, OPERATOR, CLOSED = Handler


@pytest.mark.parametrize(
    ("event", "handler", "expected"),
    [
        (DeskEvent.HANDED_OVER, ASSISTANT, WAITING),
        (DeskEvent.TAKEN_OVER, ASSISTANT, OPERATOR),
        (DeskEvent.TAKEN_OVER, WAITING, OPERATOR),
        (DeskEvent.GIVEN_BACK, OPERATOR, ASSISTANT),
        (DeskEvent.CLOSED, OPERATOR, CLOSED),
        (DeskEvent.CUSTOMER_WROTE, CLOSED, ASSISTANT),
        # The assistant finished its answer after a person had taken the chat over.
        (DeskEvent.HANDED_OVER, OPERATOR, OPERATOR),
        # An order failed after a person had closed the chat.
        (DeskEvent.HANDED_OVER, CLOSED, WAITING),
        # A customer who writes again does not bring the assistant back.
        (DeskEvent.CUSTOMER_WROTE, WAITING, WAITING),
        (DeskEvent.CUSTOMER_WROTE, OPERATOR, OPERATOR),
        (DeskEvent.GIVEN_BACK, CLOSED, CLOSED),
    ],
)
def test_who_answers_next(event: DeskEvent, handler: Handler, expected: Handler) -> None:
    assert after(event, handler) is expected


def test_an_episode_ends_once_when_the_chat_is_closed() -> None:
    assert ends_the_episode(DeskEvent.CLOSED, OPERATOR)
    assert not ends_the_episode(DeskEvent.CLOSED, CLOSED)
    assert not ends_the_episode(DeskEvent.CUSTOMER_WROTE, CLOSED)
    assert not ends_the_episode(DeskEvent.GIVEN_BACK, OPERATOR)


def test_a_customer_is_told_when_a_program_answers_again() -> None:
    introduction, back = Greeting
    assert greeting_after(DeskEvent.CLOSED, OPERATOR, None) is introduction
    assert greeting_after(DeskEvent.GIVEN_BACK, OPERATOR, None) is back
    # Nobody had answered yet, so nothing changed for the customer.
    assert greeting_after(DeskEvent.GIVEN_BACK, WAITING, None) is None
    # A person wrote first, so the assistant has not introduced itself at all.
    assert greeting_after(DeskEvent.GIVEN_BACK, OPERATOR, introduction) is introduction
    assert greeting_after(DeskEvent.CUSTOMER_WROTE, ASSISTANT, None) is None


def test_meta_closes_the_window_and_telegram_does_not() -> None:
    wrote = datetime(2026, 12, 24, 10, tzinfo=UTC)
    instagram = Channel.INSTAGRAM
    assert reply_until(instagram, wrote, by_person=False) == wrote + timedelta(hours=24)
    assert reply_until(instagram, wrote, by_person=True) == wrote + timedelta(days=7)
    assert reply_until(Channel.TELEGRAM, wrote, by_person=False) is None
    assert reply_until(instagram, None, by_person=True) is None
