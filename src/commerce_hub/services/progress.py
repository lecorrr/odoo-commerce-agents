"""How far a round over the pages of another system has got. It survives a restart in `cursors`."""

import json
from dataclasses import asdict, dataclass
from typing import Any

from commerce_hub.contracts import Page


@dataclass(frozen=True, slots=True)
class Progress:
    since: str | None = None  # this round asks for what changed after this moment
    after: str | None = None  # where its next page starts
    next_since: str | None = None  # when its first page was read: there the next round starts

    @classmethod
    def read(cls, text: str | None) -> "Progress":
        return cls(**json.loads(text)) if text else cls()

    def after_page(self, page: Page[Any]) -> "Progress":
        # A change made while the pages were being read is caught by the next round, because that
        # one starts from the time of the first page and not of the last.
        next_since = self.next_since or page.as_of
        if page.next_id is not None:
            return Progress(self.since, page.next_id, next_since)
        return Progress(since=next_since)

    def __str__(self) -> str:
        return json.dumps(asdict(self))
