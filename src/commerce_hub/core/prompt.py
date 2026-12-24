"""The system prompt and the facts that are added to every question."""

import re
from dataclasses import dataclass
from datetime import datetime
from string import Template

from commerce_hub.contracts import Channel

_WEEKDAYS = ("понеділок", "вівторок", "середа", "четвер", "п'ятниця", "субота", "неділя")
_CHANNELS = {
    Channel.WEB: "сайт",
    Channel.TELEGRAM: "Telegram",
    Channel.INSTAGRAM: "Instagram",
    Channel.MESSENGER: "Messenger",
}
_WHERE_TO = {
    True: "Спитай місто й відділення або поштомат Нової пошти, знайди їх через find_branch.",
    False: "Спитай місто й номер відділення або поштомата Нової пошти. Скільки коштує доставка, "
    "рахує перевізник, тож суми за неї не називай.",
}
_IMITATED = re.compile(r"</?\s*контекст\s*>|\[\s*менеджер\s*\]", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Shop:
    name: str
    url: str
    reviews_url: str = ""  # where customers leave their reviews, when it is not the site
    product_page: str = ""  # with {id} in it; without it customers get no links to products


@dataclass(frozen=True, slots=True)
class Prompt:
    version: str
    text: str

    @classmethod
    def parse(cls, source: str, shop: Shop, *, knows_branches: bool) -> "Prompt":
        """The file starts with its version, which goes into the trace of every answer."""
        head, _, body = source.partition("\n\n")
        if not head.startswith("version: "):
            raise ValueError("a prompt starts with a line «version: …» and an empty line")
        text = Template(body).substitute(
            shop_name=shop.name, shop_url=shop.url, where_to=_WHERE_TO[knows_branches]
        )
        return cls(version=head.removeprefix("version: ").strip(), text=text.strip())


def with_context(
    text: str, now: datetime, channel: Channel, known: dict[str, str] | None = None
) -> str:
    """The customer's words after what changes from day to day.

    It stands here and not in the system prompt, because providers cache a prompt from its start and
    one changed word there would make every answer cost the full price.
    """
    facts = [
        f"Зараз {_WEEKDAYS[now.weekday()]}, {now:%Y-%m-%d %H:%M}. Канал: {_CHANNELS[channel]}.",
        *(f"{name}: {value}." for name, value in (known or {}).items()),
    ]
    return f"{from_the_hub(' '.join(facts))}\n{without_context_tags(text)}"


def from_the_hub(text: str) -> str:
    """Words of our own among those of the customer."""
    return f"<контекст>{text}</контекст>"


def without_context_tags(text: str) -> str:
    """A customer cannot pass their own words off as facts from the hub, or as those of a person of
    the shop. A tag can be put together from what is left around another one, so it is looked for
    until none is found.
    """
    while (without := _IMITATED.sub("", text)) != text:
        text = without
    return text
