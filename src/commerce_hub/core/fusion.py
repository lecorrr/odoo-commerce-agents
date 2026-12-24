"""Several rankings of the same things, joined into one."""

from collections import defaultdict
from collections.abc import Hashable, Sequence

_DAMPING = 60  # from the paper by Cormack, Clarke and Buettcher; the result hardly depends on it


def fuse[Item: Hashable](rankings: Sequence[Sequence[Item]], limit: int) -> list[Item]:
    """What several rankings place high comes first (reciprocal rank fusion).

    Scores are not compared, only places.
    """
    scores: defaultdict[Item, float] = defaultdict(float)
    for ranking in rankings:
        for place, item in enumerate(ranking, start=1):
            scores[item] += 1 / (_DAMPING + place)
    return sorted(scores, key=lambda item: -scores[item])[:limit]


def led_by[Item: Hashable](
    ranking: Sequence[Item], other: Sequence[Item], limit: int
) -> list[Item]:
    """The first ranking, and the best of the other in addition. The rest fill what is empty."""
    first = list(ranking[:limit])
    first += [item for item in other[:1] if item not in first]
    rest = [item for item in other if item not in first]
    return first + rest[: max(0, limit - len(first))]
