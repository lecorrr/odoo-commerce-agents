from pathlib import Path

import pytest

from commerce_hub.adapters.articles import ArticleFiles, read_articles
from commerce_hub.errors import ConfigError


async def test_articles_are_read_again_only_when_a_file_changed(tmp_path: Path) -> None:
    file = tmp_path / "payment.md"
    file.write_text("topic: payment\n\n# Оплата\n\nПри отриманні або наперед.\n", encoding="utf-8")
    files = ArticleFiles(tmp_path)
    first = await files.changed_articles(None)
    assert [(a.id, a.title, a.topic, a.text) for a in first.rows] == [
        ("payment", "Оплата", "payment", "При отриманні або наперед.")
    ]
    assert (await files.changed_articles(first.as_of)).rows == ()
    file.write_text("topic: payment\n\n# Оплата\n\nЛише наперед.\n", encoding="utf-8")
    assert len((await files.changed_articles(first.as_of)).rows) == 1


async def test_an_article_whose_file_is_gone_is_taken_down(tmp_path: Path) -> None:
    for name in ("payment", "returns"):
        text = f"topic: {name}\n\n# {name}\n\nТекст.\n"
        (tmp_path / f"{name}.md").write_text(text, encoding="utf-8")
    files = ArticleFiles(tmp_path)
    first = await files.changed_articles(None)
    (tmp_path / "returns.md").unlink()
    second = await files.changed_articles(first.as_of)
    assert {article.id: article.active for article in second.rows} == {
        "payment": True,
        "returns": False,
    }


def test_a_file_that_is_not_an_article(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="there are no articles"):
        read_articles(tmp_path)
    (tmp_path / "notes.md").write_text("Просто нотатка", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"notes\.md: expected «topic"):
        read_articles(tmp_path)
