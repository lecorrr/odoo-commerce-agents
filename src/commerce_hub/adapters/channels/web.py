"""The chat on the website. It reads messages itself, so there is nothing to send."""

from commerce_hub.contracts import Message


class WebSender:
    async def send(self, chat_id: str, message: Message, *, is_late: bool) -> None:
        return

    async def show_typing(self, chat_id: str) -> None:
        return
