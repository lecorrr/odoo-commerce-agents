"""Everything that differs between one shop and another. It comes from environment variables, whose
names are the names of the fields in capitals, and it is checked once, before anything starts.
"""

from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from commerce_hub.errors import ConfigError

# Secrets that we make up ourselves. make env writes 48 random characters.
OurSecret = Annotated[SecretStr, Field(min_length=32)]

_TOGETHER = (
    ("meta_page_id", "meta_page_token", "meta_app_id", "meta_app_secret", "meta_verify_token"),
    ("rozetka_username", "rozetka_password"),
    ("onec_user", "onec_password"),
    ("team_webhook_url", "team_webhook_token"),
    ("embeddings_base_url", "embeddings_model"),
)
_NEEDED_BY = {
    "odoo": ("odoo_url", "odoo_api_key", "odoo_webhook_secret"),
    "keycrm": ("keycrm_api_key", "keycrm_source_id"),
}
# These systems meet in Odoo's own modules, so they need it.
_ONLY_WITH_ODOO = ("rozetka_username", "prom_token", "onec_user")


class Settings(BaseSettings):
    # Compose passes a variable that is not set as an empty one.
    model_config = SettingsConfigDict(env_ignore_empty=True, extra="ignore", frozen=True)

    database_url: SecretStr
    # Signs the tokens of the chat on the website and the sessions of 1C.
    session_secret: OurSecret
    # n8n and monitoring come with this one.
    automation_token: OurSecret

    shop_name: str = "Небокрай"
    shop_url: str = "https://nebokrai.example"
    reviews_url: str = ""
    product_page: str = Field(default="", pattern=r"^(https?://\S+\{id\}\S*)?$")
    time_zone: ZoneInfo = ZoneInfo("Europe/Kyiv")
    answer_minutes: int = Field(default=15, ge=1, le=1440)
    messages_per_minute: int = Field(default=20, ge=1, le=1000)
    daily_budget_usd: Decimal = Field(default=Decimal(20), ge=0)

    backoffice: Literal["odoo", "keycrm"] = "odoo"
    odoo_url: str | None = None
    odoo_database: str = "odoo"
    odoo_api_key: SecretStr | None = None
    odoo_webhook_secret: OurSecret | None = None
    keycrm_url: str = "https://openapi.keycrm.app/v1"
    keycrm_api_key: SecretStr | None = None
    keycrm_source_id: int | None = None
    keycrm_pipeline_id: int | None = None
    knowledge_dir: Path = Path("knowledge")

    llm_provider: Literal["claude", "openai", "scripted"] = "claude"
    llm_model: str = "claude-haiku-5-5"
    llm_base_url: str | None = None  # of another server with OpenAI's API, such as Ollama
    llm_effort: Literal["none", "low", "medium", "high"] = "medium"
    llm_prices: str = ""
    llm_scripted_seconds: float = Field(default=0, ge=0, le=30)
    longest_answer_seconds: int = Field(default=60, ge=10, le=900)
    answers_at_once: int = Field(default=32, ge=1, le=200)
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    embeddings_base_url: str | None = None
    embeddings_model: str | None = None
    embeddings_api_key: SecretStr | None = None

    telegram_url: str = "https://api.telegram.org"
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: OurSecret | None = None
    meta_url: str = "https://graph.facebook.com/v27.0"
    meta_page_id: str | None = None
    meta_page_token: SecretStr | None = None
    meta_app_id: int | None = None
    meta_app_secret: SecretStr | None = None
    meta_verify_token: SecretStr | None = None

    rozetka_url: str = "https://api-seller.rozetka.com.ua"
    rozetka_username: str | None = None
    rozetka_password: SecretStr | None = None
    prom_url: str = "https://my.prom.ua/api/v1"
    prom_token: SecretStr | None = None
    onec_user: str | None = None
    onec_password: Annotated[SecretStr, Field(min_length=12)] | None = None
    onec_price_type: str = "Роздрібна"

    team_webhook_url: str | None = None
    team_webhook_token: OurSecret | None = None

    @classmethod
    def load(cls, **given: str) -> Self:
        """From the environment, what is given going first. The error names every variable that is
        wrong, and no value.
        """
        try:
            return cls.model_validate(given)
        except ValidationError as error:
            problems = [
                f"{'.'.join(map(str, item['loc'])).upper()}: {item['msg']}".removeprefix(": ")
                for item in error.errors(include_input=False, include_url=False)
            ]
            raise ConfigError("\n".join(problems)) from None

    @model_validator(mode="after")
    def _is_complete(self) -> Self:
        def missing(names: tuple[str, ...]) -> list[str]:
            return [name.upper() for name in names if getattr(self, name) is None]

        problems = [
            f"{', '.join(absent)}: needed with {self.backoffice}"
            for absent in [missing(_NEEDED_BY[self.backoffice])]
            if absent
        ]
        problems += [
            f"{', '.join(absent)}: needed with the rest of {', '.join(group).upper()}. "
            "A service that the shop goes without has them all empty"
            for group in _TOGETHER
            if 0 < len(absent := missing(group)) < len(group)
        ]
        # `make env` writes this secret for everybody, so it does not ask for a bot by itself.
        if self.telegram_bot_token is not None and self.telegram_webhook_secret is None:
            problems.append("TELEGRAM_WEBHOOK_SECRET: needed with TELEGRAM_BOT_TOKEN")
        if self.backoffice != "odoo":
            present = [n.upper() for n in _ONLY_WITH_ODOO if getattr(self, n) is not None]
            problems += [f"{name}: works only with BACKOFFICE=odoo" for name in present]
        if self.llm_provider == "openai" and self.llm_model.startswith("claude"):
            problems.append("LLM_MODEL: name the model that LLM_PROVIDER=openai should use")
        if self.llm_provider == "openai" and not (self.openai_api_key or self.llm_base_url):
            problems.append("OPENAI_API_KEY: needed with LLM_PROVIDER=openai without LLM_BASE_URL")
        if self.llm_provider == "claude" and self.llm_effort == "none":
            problems.append("LLM_EFFORT: Claude always thinks before it answers; low is the least")
        if problems:
            raise ValueError("; ".join(problems))
        return self
