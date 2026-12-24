"""Articles of the shop, cut along their own headings."""

import re
from dataclasses import dataclass

from commerce_hub.contracts import Article

_HEADING = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
LONGEST = 1500


@dataclass(frozen=True, slots=True)
class Section:
    article_id: str
    title: str  # of the article
    heading: str
    text: str

    @property
    def searchable(self) -> str:
        """With its titles: «14 днів» alone does not say that it is about returns."""
        return (
            f"{self.title}. {self.heading}\n{self.text}"
            if self.heading
            else f"{self.title}\n{self.text}"
        )


def cut(article: Article) -> list[Section]:
    pieces = _HEADING.split(article.text)
    named = [("", pieces[0]), *zip(pieces[1::2], pieces[2::2], strict=True)]
    return [
        Section(article.id, article.title, heading, part)
        for heading, body in named
        for part in _parts(body.strip())
    ]


def _parts(text: str) -> list[str]:
    """Paragraphs joined while they fit, so that a rule and its exception stay together."""
    parts: list[str] = []
    for paragraph in filter(None, (p.strip() for p in re.split(r"\n\s*\n", text))):
        if parts and len(parts[-1]) + len(paragraph) < LONGEST:
            parts[-1] += "\n\n" + paragraph
        else:
            parts.append(paragraph)
    return parts
