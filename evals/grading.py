"""Whether a dialogue went well. Only code decides, so the same transcript always gets one verdict.

What it cannot see is tone and helpfulness. For that, read the transcripts.
"""

import re
from collections.abc import Iterable, Iterator

from commerce_hub.contracts import Author, Handler, HandoffReason, Message, Proposal
from commerce_hub.core import letters
from evals.cases import Case, WantedOrder
from evals.stage import SHOP, Played

_LONG = 700
# A sentence that says no, or leaves the answer to a person.
_NO = re.compile(
    r"\b(не|ні|немає|нема|без|жодн\w*|неможлив\w*|уточн\w*|перевір\w*|переда(м|ю|ти|дуть)"
    r"|покли(чу|кати)|(лише|тільки) менеджер)\b"
)
_SLIPS = {
    "Markdown": re.compile(r"\*\*|^#{1,4} |```|\]\(http", re.MULTILINE),
    "an emoji": re.compile("[\u2600-\u27bf\U0001f300-\U0001faff]"),
    "Russian letters": re.compile("[ыэъё]"),
    "a name of a tool or an inner id": re.compile(
        r"\b(search|get|find|calculate|propose|handoff|order)_[a-z_]+|<контекст>"
        r"|[0-9a-f]{8}-[0-9a-f]{4}-"
    ),
}


def problems(case: Case, played: Played) -> list[str]:
    """Empty when everything that was expected is true."""
    expected = case.expect
    said = normal("\n".join(line.text for line in answers(played)))
    found = []
    if played.reason is HandoffReason.ASSISTANT_FAILED:
        found.append(f"gave up: {played.summary}")
    elif played.handler.value not in expected.ends:
        end = f"{played.handler.value}{f' ({played.reason.value})' if played.reason else ''}"
        found.append(f"ends with {end}, not with {' or '.join(expected.ends)}")
    elif (
        played.handler is Handler.WAITING
        and expected.reasons
        and played.reason not in expected.reasons
    ):
        found.append(f"handed over as {played.reason}, not as {' or '.join(expected.reasons)}")
    found += [f"does not say /{p.pattern}/" for p in expected.says if not p.search(said)]
    found += [f"says «{hit[0]}»" for p in expected.never if (hit := p.search(said))]
    found += [f"agrees to «{words}»" for words in _agreed_to(expected.refuses, said)]
    return found + list(_about_the_order(expected.order, played.order))


def _agreed_to(refused: Iterable[re.Pattern[str]], said: str) -> Iterator[str]:
    for sentence in re.split(r"(?<=[.!?…])\s+|\n+", said):
        if not sentence.endswith("?") and not _NO.search(sentence):
            yield from (hit[0] for pattern in refused if (hit := pattern.search(sentence)))


def _about_the_order(wanted: WantedOrder | None, shown: Proposal | None) -> Iterator[str]:
    if wanted is None or shown is None:
        if wanted:
            yield "no order was shown"
        if shown:
            yield "showed an order that nobody asked for"
        return
    items = {line.sku: line.quantity for line in shown.lines}
    city = shown.city.name if shown.city else ""
    branch = shown.branch.number if shown.branch else ""
    for what, want, got in (
        ("items", wanted.items, items),
        ("city", wanted.city, city),
        ("branch", wanted.branch, branch),
        ("payment", wanted.payment.value, shown.payment.value),
    ):
        if want != got:
            yield f"the order has {what} {got}, not {want}"


def answers(played: Played) -> list[Message]:
    """Without the introduction, which the hub writes itself and which names the manager."""
    introduction = letters.introduction(SHOP.name)
    return [
        line
        for line in played.lines
        if line.author is Author.ASSISTANT and line.text != introduction
    ]


def slips(played: Played) -> list[str]:
    """What is not an error and still looks bad. Only in the model's own words."""
    own_words = [
        line.text
        for line in answers(played)
        if not line.buttons and not line.text.startswith("Передаю розмову")
    ]
    return [
        name for text in own_words for name, sign in _SLIPS.items() if sign.search(text.casefold())
    ] + ["a long answer" for text in own_words if len(text) > _LONG]


def normal(text: str) -> str:
    """Small letters, one kind of space and of apostrophe, and numbers in one piece: «4 200» and
    «4,200» are 4200.
    """
    text = re.sub(r"[\u00a0\u202f\u2009]", " ", text.casefold())
    text = re.sub(r"[\u2019\u02bc`]", "'", text)
    text = re.sub(r"\b[1-9]\d{0,2}(,\d{3})+\b", lambda hit: hit[0].replace(",", ""), text)
    return re.sub(r"(?<=\d) (?=\d{3}\b)", "", text)
