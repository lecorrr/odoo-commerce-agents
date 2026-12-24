from collections.abc import Iterator

import pytest

from tests.http_stub import HttpStub


@pytest.fixture
def stub() -> Iterator[HttpStub]:
    server = HttpStub()
    server.start()
    yield server
    server.stop()
    assert server.unused == 0, "the adapter asked for less than the test prepared"
