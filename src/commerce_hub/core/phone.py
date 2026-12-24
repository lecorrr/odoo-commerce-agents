"""Ukrainian phone numbers, in the ways people write them."""

import re

_SEPARATORS = re.compile(r"[\s()\-–.\u00a0]+")
_NUMBER = re.compile(r"(?:\+?38|8)?0[1-9]\d{8}")
IN_TEXT = re.compile(r"(?<!\d)(?:(?:\+?38|8)[\s(-]*)?\(?0[\s-]*[1-9]\d(?:[\s()\-–.]*\d){7}(?!\d)")


def parse(text: str) -> str | None:
    """+380671234567, or None when the text is not one Ukrainian number."""
    compact = _SEPARATORS.sub("", text)
    if not _NUMBER.fullmatch(compact):
        return None
    return "+38" + compact[-10:]


def find_all(text: str) -> list[str]:
    """Every number inside a longer text."""
    return [number for match in IN_TEXT.finditer(text) if (number := parse(match.group()))]
