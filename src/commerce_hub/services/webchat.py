"""The chat on the shop's website. The browser holds a token, and nothing is stored for a visitor
who has not written yet.
"""

import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

from commerce_hub.contracts import Channel, Handler, Incoming, Message
from commerce_hub.core import signing
from commerce_hub.services.desk import Now
from commerce_hub.services.intake import Intake
from commerce_hub.store.database import Database
from commerce_hub.store.signals import Signals, wait_for

_PURPOSE = "web chat"
_AT_ONCE = 100
_LOOK_AGAIN_AFTER = 15


@dataclass(frozen=True, slots=True)
class View:
    """What the visitor's window shows."""

    messages: tuple[Message, ...]
    answering: bool  # the assistant is at it
    with_person: bool


class WebChat:
    def __init__(
        self, database: Database, signals: Signals, intake: Intake, now: Now, *, secret: str
    ) -> None:
        self._database = database
        self._signals = signals
        self._intake = intake
        self._now = now
        self._secret = secret

    def new_token(self) -> str:
        return signing.seal(self._secret, _PURPOSE, secrets.token_hex(16))

    def visitor(self, token: str) -> str | None:
        """Who holds this token. None when we did not make it."""
        return signing.unseal(self._secret, _PURPOSE, token)

    async def write(self, visitor: str, message_id: UUID, text: str, action: str | None) -> None:
        await self._intake.receive(
            Incoming(
                channel=Channel.WEB,
                chat_id=visitor,
                # With the visitor in it, nobody can use up the id of somebody else's message.
                event_id=f"{visitor}:{message_id}",
                text=text,
                action=action,
                sent_at=self._now(),
            )
        )

    async def look(self, visitor: str, after: int) -> View:
        async with self._database.transaction() as tx:
            chat = await tx.conversations.find(Channel.WEB, visitor)
            if chat is None:
                return View((), answering=False, with_person=False)
            messages = await tx.messages.after(chat.id, after, _AT_ONCE)
        return View(
            tuple(messages),
            answering=chat.handler is Handler.ASSISTANT and chat.has_unanswered,
            with_person=chat.handler in {Handler.WAITING, Handler.OPERATOR},
        )

    async def follow(self, visitor: str, after: int) -> AsyncIterator[View]:
        """The view now, and again each time that something in it changes."""
        async with self._signals.expect("job") as news:  # the first message makes one
            while (conversation := await self._conversation_of(visitor)) is None:
                await wait_for(news, _LOOK_AGAIN_AFTER)
        shown: tuple[bool, bool] | None = None
        async with self._signals.expect(f"message:{conversation}") as news:
            while True:
                view = await self.look(visitor, after)
                state = (view.answering, view.with_person)
                if view.messages or state != shown:
                    yield view
                    shown = state
                    after = view.messages[-1].seq if view.messages else after
                await wait_for(news, _LOOK_AGAIN_AFTER)

    async def _conversation_of(self, visitor: str) -> UUID | None:
        async with self._database.transaction() as tx:
            chat = await tx.conversations.find(Channel.WEB, visitor)
        return chat.id if chat else None
