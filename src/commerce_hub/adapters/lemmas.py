"""Ukrainian words in their dictionary form, so that «наметів» finds «намет»."""

import re
from functools import lru_cache

import pymorphy3

_WORD = re.compile(r"[^\W_]+(?:['ʼ’`][^\W_]+)*")
_EMPTY_PARTS = frozenset({"PREP", "CONJ", "PRCL", "INTJ", "NPRO"})


class UkrainianLemmatizer:
    def __init__(self) -> None:
        analyzer = pymorphy3.MorphAnalyzer(lang="uk")

        @lru_cache(maxsize=50_000)
        def lemma(word: str) -> str:
            """The word itself when the dictionary does not know it, "" when it says nothing.

            «До» is a preposition and also a note of the scale. One empty reading is enough.
            """
            readings = analyzer.parse(word)
            if any(reading.tag.POS in _EMPTY_PARTS for reading in readings):
                return ""
            # Many people type «г» for «ґ», and both have to find «Ґорґани».
            return str(readings[0].normal_form).replace("ґ", "г")

        self._lemma = lemma

    def lemmas(self, text: str) -> list[str]:
        words = (re.sub("[ʼ’`]", "'", word) for word in _WORD.findall(text.lower()))
        return [lemma for word in words if (lemma := self._lemma(word))]
