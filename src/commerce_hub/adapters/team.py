"""Tells the shop's people that something needs them. n8n decides whom and through what."""

import logging
from typing import Any

import httpx

from commerce_hub.adapters.http import check, request

log = logging.getLogger(__name__)


class N8nNotifier:
    def __init__(self, client: httpx.AsyncClient, url: str, token: str) -> None:
        self._client = client
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}"}

    async def notify(self, kind: str, title: str, details: dict[str, Any]) -> None:
        response = await request(
            self._client,
            "n8n",
            "POST",
            self._url,
            json={"kind": kind, "title": title, "details": details},
            headers=self._headers,
        )
        check("n8n", response)


class NobodyToTell:
    """For a hub without n8n: the news goes into the log."""

    async def notify(self, kind: str, title: str, details: dict[str, Any]) -> None:
        log.warning("for the team: %s: %s %s", kind, title, details)
