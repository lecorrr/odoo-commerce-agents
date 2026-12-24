"""How long to wait before trying again."""

import random

_SECONDS = (2, 10, 60, 300, 900, 3600, 10_800)


def delay(attempt: int, retry_after: float | None = None, jitter: float | None = None) -> float:
    """Seconds to wait after the given attempt, counted from 1.

    A service that names a time is obeyed. The jitter keeps a hundred jobs that failed together
    from coming back together.
    """
    if attempt < 1:
        raise ValueError("attempts are counted from 1")
    share = random.random() if jitter is None else jitter  # noqa: S311  # not a secret
    return max(retry_after or 0.0, _planned(attempt)) * (1 + share / 4)


def trouble_lasts(attempt: int, longest_pause: float) -> float:
    """Seconds at least from the first failure to the one of the given attempt."""
    return sum(min(_planned(earlier), longest_pause) for earlier in range(1, attempt))


def _planned(attempt: int) -> float:
    return float(_SECONDS[min(attempt, len(_SECONDS)) - 1])
