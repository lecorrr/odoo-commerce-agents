"""The settings of a whole shop, with a stub in place of every system outside."""

import os
from collections.abc import Iterator

import pytest

from commerce_hub.config import Settings
from tests.http_stub import HttpStub

SECRET = "not-a-real-secret-only-for-the-tests-of-the-hub"


@pytest.fixture
def stub() -> Iterator[HttpStub]:
    server = HttpStub()
    server.start()
    yield server
    server.stop()


@pytest.fixture
def no_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing that the machine of the tests happens to have set."""
    for name in {field.upper() for field in Settings.model_fields} & set(os.environ):
        monkeypatch.delenv(name)


@pytest.fixture
def whole_shop(no_settings: None, monkeypatch: pytest.MonkeyPatch, stub: HttpStub) -> HttpStub:
    """Everything is connected, and every system answers."""
    for name, value in {
        "DATABASE_URL": "postgresql://hub:hub@127.0.0.1:1/hub",
        "SESSION_SECRET": SECRET,
        "AUTOMATION_TOKEN": SECRET,
        "ODOO_URL": stub.url,
        "ODOO_API_KEY": "odoo-key",
        "ODOO_WEBHOOK_SECRET": SECRET,
        "LLM_PROVIDER": "openai",
        "LLM_MODEL": "shop-chat",
        "LLM_BASE_URL": f"{stub.url}/v1",
        "LLM_PRICES": "0/0/0/0",
        "EMBEDDINGS_BASE_URL": f"{stub.url}/v1",
        "EMBEDDINGS_MODEL": "embeddinggemma",
        "TELEGRAM_URL": stub.url,
        "TELEGRAM_BOT_TOKEN": "77:telegram-token",
        "TELEGRAM_WEBHOOK_SECRET": SECRET,
        "META_URL": stub.url,
        "META_PAGE_ID": "page",
        "META_PAGE_TOKEN": "page-token",
        "META_APP_ID": "1",
        "META_APP_SECRET": "app-secret",
        "META_VERIFY_TOKEN": "verify",
        "ROZETKA_URL": stub.url,
        "ROZETKA_USERNAME": "shop",
        "ROZETKA_PASSWORD": "password",
        "PROM_URL": stub.url,
        "PROM_TOKEN": "prom-token",
        "ONEC_USER": "1c",
        "ONEC_PASSWORD": "a-long-password",
        "TEAM_WEBHOOK_URL": f"{stub.url}/webhook/team",
        "TEAM_WEBHOOK_TOKEN": SECRET,
    }.items():
        monkeypatch.setenv(name, value)
    vector = {"object": "embedding", "index": 0, "embedding": [0.1] * 768}
    model = {"id": "shop-chat", "object": "model", "created": 1, "owned_by": "us"}
    stub.pages = {
        "/json/2/product.product/hub_offers": (200, []),
        "/v1/models/shop-chat": (200, model),
        "/v1/embeddings": (
            200,
            {
                "object": "list",
                "data": [vector],
                "model": "embeddinggemma",
                "usage": {"prompt_tokens": 1, "total_tokens": 1},
            },
        ),
        "/bot77:telegram-token/getMe": (200, {"ok": True, "result": {}}),
        "/bot77:telegram-token/setWebhook": (200, {"ok": True, "result": True}),
        "/page": (200, {"id": "page"}),
        "/sites": (200, {"success": True, "content": {"access_token": "token"}}),
        "/orders/list": (200, {"orders": []}),
    }
    return stub
