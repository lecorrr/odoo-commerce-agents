"""Addresses of products on the shop's website: how they are written, and how they are recognised.

`page` is the pattern from the settings, such as `https://shop.example/products/{id}`.
"""

import re
from urllib.parse import quote, unquote

_ID = r"([^\s/?#&\"'<>()«»]+)"
_ENDS_ADDRESS = re.compile(r"[/?#&]")


def product_link(page: str, group: str) -> str:
    return page.replace("{id}", quote(group, safe=""))


def linked_groups(page: str, text: str) -> list[str]:
    """Which products the text links to, in its order. People paste links with and without https."""
    before, _, after = page.partition("{id}")
    address = before.partition("://")[2]
    if not address:
        return []
    ending = _ENDS_ADDRESS.split(after, maxsplit=1)[0]
    found = (
        unquote(written.rstrip(".,;:!").removesuffix(ending))
        for written in re.findall(re.escape(address) + _ID, text)
    )
    return [group for group in found if group.isprintable() and group]
