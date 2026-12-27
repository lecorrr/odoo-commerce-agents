"""Whether words are Russian, as far as code can tell."""

import re

_NAMES_AND_LINKS = re.compile(r"«[^»]*»|https?://\S+")
_ABOUT_LANGUAGE = re.compile(
    r"\b(?:російськ|русск|українськ(?:ою|ої|у)\b|(?:по-?)?украинск(?:и|ий|ом|ого)\b"
    r"|мов(?:а|и|і|у|ою)\b|язык)",
    re.IGNORECASE,
)


def is_russian(text: str) -> bool:
    """By the letters that only one of the two languages has."""
    letters = _NAMES_AND_LINKS.sub("", text).lower()
    return sum(map(letters.count, "ыэъё")) > sum(map(letters.count, "іїєґ"))


def speaks_of_language(text: str) -> bool:
    return bool(_ABOUT_LANGUAGE.search(text))
