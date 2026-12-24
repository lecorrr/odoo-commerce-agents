"""One way to call a JSON API: what a network does wrong becomes one of our two errors."""

from collections.abc import Mapping
from typing import Any

import httpx

from commerce_hub.errors import Refused, Unavailable

# Trouble that passes. A key that was refused is trouble too: it is ours, and once somebody has put
# in the right one, the work that waited can go on.
_PASSES = frozenset({401, 403, 408, 425, 429, 500, 502, 503, 504, 529})


async def request(
    client: httpx.AsyncClient, service: str, method: str, url: str, **options: Any
) -> httpx.Response:
    """The response, whatever its status. No answer at all is Unavailable."""
    try:
        return await client.request(method, url, **options)
    except httpx.HTTPError as error:
        # The text of the error can hold the address, and an address can hold a token.
        raise Unavailable(f"{service}: {type(error).__name__}") from None


def json_of(service: str, response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        kind = response.headers.get("content-type", "nothing")
        raise Unavailable(
            f"{service}: {response.status_code} with {kind} in place of JSON"
        ) from None


def check(service: str, response: httpx.Response, reason: str = "") -> None:
    """Raise unless the status is a good one."""
    if response.is_success:
        return
    text = f"{service}: {response.status_code} {reason}".rstrip()
    if response.status_code in _PASSES:
        raise Unavailable(text, retry_after(response.headers))
    raise Refused(text)


def retry_after(headers: Mapping[str, str]) -> float | None:
    try:
        return float(headers.get("retry-after", ""))
    except ValueError:
        return None
