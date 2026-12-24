"""Personal data out of what is kept for reading later: logs and traces of the assistant."""

import re

from commerce_hub.core import phone

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){15}\d(?!\d)")
_PERSONAL_KEYS = frozenset({"first_name", "last_name", "customer_name", "phone", "address"})


def mask(text: str) -> str:
    text = _EMAIL.sub("[email]", text)
    text = _CARD.sub("[card]", text)
    for match in phone.IN_TEXT.findall(text):
        if phone.parse(match):
            text = text.replace(match, "[phone]")
    return text


def mask_values(value: object) -> object:
    """The same for a JSON value: every text is masked, and what is personal by its name is cut."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, dict):
        return {
            key: "[personal]" if key in _PERSONAL_KEYS and item else mask_values(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [mask_values(item) for item in value]
    return value
