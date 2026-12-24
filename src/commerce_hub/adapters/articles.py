"""Articles kept as Markdown files, for a back office that has no place for them."""

import hashlib
from pathlib import Path

from commerce_hub.contracts import Article, Page
from commerce_hub.errors import ConfigError


class ArticleFiles:
    """Each file starts with «topic: …», then the title as a heading, then the text."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    async def changed_articles(self, since: str | None) -> Page[Article]:
        """The time of a round is here the state of the files: their hash, then their names."""
        articles = read_articles(self._directory)
        content = "".join(article.model_dump_json() for article in articles)
        version = hashlib.sha256(content.encode()).hexdigest()
        names = [article.id for article in articles]
        old_version, *old_names = (since or "").split(" ")
        if version == old_version:
            return Page[Article](rows=(), as_of=since)
        gone = [
            Article(id=name, title=name, topic="shop", text="", active=False)
            for name in old_names
            if name not in names
        ]
        return Page[Article](rows=(*articles, *gone), as_of=" ".join([version, *names]))


def read_articles(directory: Path) -> list[Article]:
    articles = [_read(path) for path in sorted(directory.glob("*.md"))]
    if not articles:
        raise ConfigError(f"{directory}: there are no articles here")
    return articles


def _read(path: Path) -> Article:
    head, _, rest = path.read_text(encoding="utf-8").partition("\n\n")
    title, _, text = rest.partition("\n")
    if not head.startswith("topic: ") or not title.startswith("# ") or not text.strip():
        raise ConfigError(f"{path}: expected «topic: …», an empty line, «# title» and a text")
    return Article(
        id=path.stem,
        title=title.removeprefix("# ").strip(),
        topic=head.removeprefix("topic: ").strip(),
        text=text.strip(),
    )
