"""The documents lead where they say, and every command in them exists."""

import re
from pathlib import Path

import pytest

from commerce_hub.adapters.llm.prices import prices_for

ROOT = Path(__file__).parents[2]
DOCUMENTS = [
    path
    for folder in (".", "docs", "docs/runbooks", "docs/uk", "evals", "evals/results")
    for path in sorted((ROOT / folder).glob("*.md"))
]
each_document = pytest.mark.parametrize(
    "document", DOCUMENTS, ids=lambda path: str(path.relative_to(ROOT))
)


def _anchors(document: Path) -> set[str]:
    """What GitHub makes of the headings."""
    headings = re.findall(r"^#+ (.+)$", document.read_text("utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings}


@each_document
def test_every_link_leads_to_something_that_is_there(document: Path) -> None:
    for link in re.findall(r"\]\(([^)\s]+)\)", document.read_text("utf-8")):
        name, _, anchor = link.partition("#")
        if re.match(r"\w+:", name):  # another site
            continue
        target = (document.parent / name).resolve() if name else document
        assert target.exists(), link
        assert not anchor or anchor in _anchors(target), link


@each_document
def test_every_make_command_exists(document: Path) -> None:
    targets = set(re.findall(r"^([a-z-]+):", (ROOT / "Makefile").read_text("utf-8"), re.MULTILINE))
    code = re.findall(r"```.*?```|`[^`]+`", document.read_text("utf-8"), re.DOTALL)
    named = set(re.findall(r"\bmake (?:-\S+ )*([a-z][a-z-]*)", "\n".join(code)))
    assert named <= targets, named - targets


def test_the_hub_knows_the_price_of_every_claude_that_the_documents_name() -> None:
    texts = "\n".join(document.read_text("utf-8") for document in DOCUMENTS)
    named = set(re.findall(r"LLM_MODEL=(claude-[\w-]+)", texts))
    assert named
    for model in named:
        assert prices_for(model, "").output > 0
