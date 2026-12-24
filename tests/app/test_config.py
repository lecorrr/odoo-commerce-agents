"""A shop that is set up wrongly does not start, and hears which variable is to blame."""

from decimal import Decimal

import pytest

from commerce_hub.config import Settings
from commerce_hub.errors import ConfigError
from tests.app.conftest import SECRET
from tests.http_stub import HttpStub

SMALLEST = {
    "DATABASE_URL": "postgresql://hub:hub@localhost/hub",
    "SESSION_SECRET": SECRET,
    "AUTOMATION_TOKEN": SECRET,
    "ODOO_URL": "http://odoo:8069",
    "ODOO_API_KEY": "key",
    "ODOO_WEBHOOK_SECRET": SECRET,
}


@pytest.fixture
def smallest_shop(no_settings: None, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name, value in SMALLEST.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def test_only_odoo_is_needed(smallest_shop: pytest.MonkeyPatch) -> None:
    # Compose passes every variable, and those that are not set as empty ones.
    smallest_shop.setenv("TELEGRAM_BOT_TOKEN", "")
    smallest_shop.setenv("DAILY_BUDGET_USD", "")
    settings = Settings.load()
    assert settings.telegram_bot_token is None
    assert settings.daily_budget_usd == Decimal(20)


def test_everything_can_be_connected(whole_shop: HttpStub) -> None:
    assert Settings.load().meta_app_id == 1


def test_nothing_is_set(no_settings: None) -> None:
    with pytest.raises(ConfigError) as error:
        Settings.load()
    for name in ("DATABASE_URL", "SESSION_SECRET", "AUTOMATION_TOKEN"):
        assert f"{name}: Field required" in str(error.value)


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"ODOO_API_KEY": ""}, "ODOO_API_KEY: needed with odoo"),
        ({"BACKOFFICE": "keycrm"}, "KEYCRM_API_KEY, KEYCRM_SOURCE_ID: needed with keycrm"),
        ({"BACKOFFICE": "bitrix"}, "BACKOFFICE: Input should be 'odoo' or 'keycrm'"),
        (
            {
                "BACKOFFICE": "keycrm",
                "KEYCRM_API_KEY": "k",
                "KEYCRM_SOURCE_ID": "1",
                "PROM_TOKEN": "p",
            },
            "PROM_TOKEN: works only with BACKOFFICE=odoo",
        ),
        ({"TELEGRAM_BOT_TOKEN": "1:x"}, "TELEGRAM_WEBHOOK_SECRET: needed with TELEGRAM_BOT_TOKEN"),
        ({"META_PAGE_ID": "1"}, "META_PAGE_TOKEN, META_APP_ID, META_APP_SECRET, META_VERIFY"),
        ({"ONEC_USER": "1c", "ONEC_PASSWORD": "short"}, "ONEC_PASSWORD: Value should have at"),
        ({"LLM_PROVIDER": "openai"}, "LLM_MODEL: name the model that LLM_PROVIDER=openai"),
        ({"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt"}, "OPENAI_API_KEY: needed with LLM_PROV"),
        ({"LLM_EFFORT": "none"}, "LLM_EFFORT: Claude always thinks"),
        ({"SESSION_SECRET": "guessable"}, "SESSION_SECRET: Value should have at least 32"),
        ({"TIME_ZONE": "Europe/Atlantis"}, "TIME_ZONE: invalid timezone"),
        ({"PRODUCT_PAGE": "https://shop.example/products/"}, "PRODUCT_PAGE: String should match"),
        ({"DAILY_BUDGET_USD": "a lot"}, "DAILY_BUDGET_USD: Input should be a valid decimal"),
    ],
)
def test_the_error_names_the_variable(
    smallest_shop: pytest.MonkeyPatch, changes: dict[str, str], problem: str
) -> None:
    for name, value in changes.items():
        smallest_shop.setenv(name, value)
    with pytest.raises(ConfigError) as error:
        Settings.load()
    assert problem in str(error.value)


def test_a_shop_without_a_bot_keeps_the_secret_that_make_env_wrote(
    smallest_shop: pytest.MonkeyPatch,
) -> None:
    smallest_shop.setenv("TELEGRAM_WEBHOOK_SECRET", SECRET)
    assert Settings.load().telegram_bot_token is None


def test_no_error_and_no_log_shows_a_secret(smallest_shop: pytest.MonkeyPatch) -> None:
    smallest_shop.setenv("SESSION_SECRET", "short-and-private")
    with pytest.raises(ConfigError) as error:
        Settings.load()
    assert "short-and-private" not in str(error.value)
    smallest_shop.setenv("SESSION_SECRET", SECRET)
    assert SECRET not in repr(Settings.load())
