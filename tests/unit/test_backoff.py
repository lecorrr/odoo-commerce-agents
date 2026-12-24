import pytest

from commerce_hub.core.backoff import delay


def test_the_wait_grows_and_stops_growing() -> None:
    waits = [delay(attempt, jitter=0) for attempt in range(1, 12)]
    assert waits == sorted(waits)
    assert (waits[0], waits[-1]) == (2, 10_800)


def test_a_service_that_names_a_time_is_obeyed() -> None:
    assert delay(1, retry_after=45, jitter=0) == 45
    assert delay(3, retry_after=1, jitter=0) == 60


def test_the_jitter_only_adds() -> None:
    assert delay(1, retry_after=40, jitter=1) == 50
    with pytest.raises(ValueError, match="counted from 1"):
        delay(0)
