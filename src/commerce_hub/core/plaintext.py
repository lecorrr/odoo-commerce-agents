"""What a model writes, made ready for a messenger: no Markdown, and no part too long to send."""

import re
from collections.abc import Callable

from commerce_hub.contracts import Channel

# Instagram counts bytes, and a Ukrainian letter takes two.
_LIMITS = {
    Channel.TELEGRAM: (4096, False),
    Channel.MESSENGER: (2000, False),
    Channel.INSTAGRAM: (1000, True),
    Channel.WEB: (4000, False),
}


_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
# «Вибачте, я не повинен був називати суму.», «Дякую за уточнення.», «Ви маєте рацію.»
_EXCUSE = re.compile(
    r"\A(?:[^.!?\n\d«]*\bя (?:не повин|не ма(?:в|ла) (?:на меті|наміру)|помили)[^.!?\n\d«]*"
    r"|[^,.!?\n\d«]*\bза (?:помилк|неточн|плутанин|уточнен|зауважен|виправлен)[^,.!?\n\d«]*"
    r"|ви маєте рацію)[.!]\s+(?=\S)",
    re.IGNORECASE,
)


def cleaned(text: str, limit: int) -> str:
    """Text from outside without what no letter is made of. PostgreSQL refuses a zero byte, and half
    of a pair of surrogates cannot be written as UTF-8 at all.
    """
    readable = text.encode("utf-8", "replace").decode("utf-8")
    return _CONTROL.sub("", readable.replace("\r\n", "\n")).strip()[:limit]


def plain(text: str) -> str:
    """Messengers would show the marks of Markdown as they are."""
    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", _link, text)
    text = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^(\s*)[*-]\s+", r"\1• ", text, flags=re.MULTILINE)
    text = text.replace("`", "")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def without_excuse(text: str) -> str:
    """A corrected answer without «Перепрошую за неточність»: the customer never saw the first one,
    but small models take the hub's note for the customer's words. A sentence that names a thing or
    a number stays.
    """
    return _EXCUSE.sub("", text)


def _link(match: re.Match[str]) -> str:
    title, address = match.groups()
    return address if title in address else f"{title}: {address}"


def split_for(channel: Channel, text: str) -> list[str]:
    """The text in parts that the channel accepts, cut between paragraphs, sentences or words."""
    limit, in_bytes = _LIMITS[channel]

    def size(part: str) -> int:
        return len(part.encode()) if in_bytes else len(part)

    parts = []
    rest = text.strip()
    while size(rest) > limit:
        room = _characters_that_fit(rest, limit, size)
        cut = _best_cut(rest[:room])
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return [*parts, rest] if rest else parts


def _characters_that_fit(text: str, limit: int, size: Callable[[str], int]) -> int:
    count = min(len(text), limit)
    while size(text[:count]) > limit:
        count -= max(1, (size(text[:count]) - limit) // 4)
    return count


def _best_cut(text: str) -> int:
    for separator in ("\n\n", "\n", ". ", " "):
        position = text.rfind(separator)
        if position > len(text) // 3:
            return position + len(separator)
    return len(text)
