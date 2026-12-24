"""What a person types, and what they read."""

import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
from typer.testing import CliRunner, Result

from commerce_hub import cli
from commerce_hub.errors import ConfigError
from commerce_hub.store import migrate
from commerce_hub.store.database import Database
from tests.app.conftest import SECRET
from tests.house import House
from tests.http_stub import HttpStub


def hub(*arguments: str) -> Result:
    return CliRunner().invoke(cli.app, list(arguments))


@pytest.fixture
def shop(whole_shop: HttpStub, database_url: str, monkeypatch: pytest.MonkeyPatch) -> HttpStub:
    monkeypatch.setenv("DATABASE_URL", database_url)
    return whole_shop


def test_every_system_is_asked_whether_it_knows_us(shop: HttpStub) -> None:
    result = hub("check")
    assert result.exit_code == 0, result.output
    assert [line.split(maxsplit=1) for line in result.output.splitlines()] == [
        ["ok", name]
        for name in (
            "database", "odoo", "model shop-chat", "embeddings", "telegram", "meta", "rozetka",
            "prom",
        )
    ]  # fmt: skip
    keys = {request.path: request.headers.get("authorization") for request in shop.requests}
    assert keys["/json/2/product.product/hub_offers"] == "bearer odoo-key"
    assert keys["/orders/list"] == "Bearer prom-token"


def test_one_wrong_key_does_not_hide_the_others(shop: HttpStub) -> None:
    shop.pages["/bot77:telegram-token/getMe"] = (401, {"ok": False, "description": "Unauthorized"})
    shop.pages["/v1/models/shop-chat"] = (404, {"error": {"message": "no such model"}})
    result = hub("check")
    assert result.exit_code == 1
    failed = [line for line in result.output.splitlines() if line.startswith("FAILED")]
    assert len(failed) == 2
    assert "no such model" in failed[0]
    assert failed[1].startswith("FAILED  telegram: ")
    assert "telegram-token" not in result.output


def test_the_other_way_to_run_a_shop(shop: HttpStub, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ROZETKA_USERNAME",
        "ROZETKA_PASSWORD",
        "PROM_TOKEN",
        "ONEC_USER",
        "ONEC_PASSWORD",
    ):
        monkeypatch.delenv(name)
    for name, value in {
        "BACKOFFICE": "keycrm",
        "KEYCRM_URL": shop.url,
        "KEYCRM_API_KEY": "crm-key",
        "KEYCRM_SOURCE_ID": "3",
        "LLM_PROVIDER": "scripted",
        "EMBEDDINGS_MODEL": "",
        "EMBEDDINGS_BASE_URL": "",
    }.items():
        monkeypatch.setenv(name, value)
    shop.pages["/offers"] = (200, {"data": [], "current_page": 1, "total": 0, "per_page": 50})
    result = hub("check")
    names = [line.split(maxsplit=1)[1] for line in result.output.splitlines()]
    assert names == ["database", "keycrm", "model scripted", "telegram", "meta"]
    assert result.exit_code == 0


def test_telegram_is_told_where_we_are(shop: HttpStub) -> None:
    result = hub("telegram-webhook", "https://hub.nebokrai.example/")
    assert result.output == "Telegram knows the address\n"
    assert shop.requests[-1].json == {
        "url": "https://hub.nebokrai.example/webhooks/telegram",
        "secret_token": SECRET,
        "allowed_updates": ["message", "callback_query"],
    }


def test_telegram_needs_its_keys(shop: HttpStub, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET")
    result = hub("telegram-webhook", "https://hub.nebokrai.example")
    assert isinstance(result.exception, ConfigError)
    assert "TELEGRAM_BOT_TOKEN" in str(result.exception)


def test_claude_needs_its_key(
    shop: HttpStub, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Whoever runs the tests may be signed in, and that would do as well.
    for name in [name for name in os.environ if name.startswith("ANTHROPIC_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("LLM_MODEL", "")
    result = hub("check")
    assert isinstance(result.exception, ConfigError)
    assert "ANTHROPIC_API_KEY" in str(result.exception)


def test_an_empty_database_is_prepared_and_taken_back(database_url: str) -> None:
    parts = conninfo_to_dict(database_url)
    name = f"hub_cli_{uuid4().hex[:8]}"
    url = "postgresql://{user}:{password}@{host}:{port}/{name}".format(**{**parts, "name": name})
    with psycopg.connect(database_url, autocommit=True) as connection:
        connection.execute(f"CREATE DATABASE {name}")
        try:
            assert migrate.pending(url)
            assert hub("migrate", "--url", url).output == "the database is ready\n"
            assert not migrate.pending(url)
            with psycopg.connect(url) as shop:
                shop.execute("UPDATE alembic_version SET version_num = '9999'")
            for direction in ([], ["--to", "base"]):
                refusal = hub("migrate", "--url", url, *direction).exception
                assert isinstance(refusal, ConfigError)
                assert "a newer version of the program has changed the database" in str(refusal)
            with psycopg.connect(url) as shop:
                shop.execute("UPDATE alembic_version SET version_num = %s", (migrate.newest(),))
            assert hub("migrate", "--url", url, "--to", "base").exit_code == 0
            assert migrate.pending(url)
        finally:
            connection.execute(f"DROP DATABASE {name} WITH (FORCE)")


async def test_failed_jobs_are_listed_and_done_again(house: House, shop: HttpStub) -> None:
    async with house.database.transaction() as tx:
        cursor = await tx.connection.execute(
            "INSERT INTO jobs (kind, lane, payload, state, attempts, error) VALUES"
            " ('marketplace_order', 'prom:77', %s, 'failed', 40, 'Odoo: 422 no stock')"
            " RETURNING id",
            (Jsonb({"marketplace": "prom", "id": "77", "phone": "0671112233"}),),
        )
        (row,) = await cursor.fetchall()
    listed = await asyncio.to_thread(hub, "failed")
    assert f"{row['id']}  " in listed.output
    assert "marketplace_order, marketplace prom, id 77, 40 attempts: Odoo: 422" in listed.output
    assert "0671112233" not in listed.output
    again = await asyncio.to_thread(hub, "retry", str(row["id"]), "999999")
    assert again.output == f"queued again: {row['id']}\n"
    (job,) = [job for job in await house.jobs() if job["kind"] == "marketplace_order"]
    assert job["state"] == "queued"
    assert (await asyncio.to_thread(hub, "retry", "999999")).output.startswith("queued again: none")


async def test_what_the_assistant_did_can_be_read(house: House, shop: HttpStub) -> None:
    house.model.calls("search_products", query="намет", max_price=None)
    house.model.says("Є намет «Край 2» за 4 200 грн.")
    await house.ask("Є намети? Мій номер 0671112233")
    chat = await house.chat()
    shown = (await asyncio.to_thread(hub, "trace", str(chat.id))).output.splitlines()
    assert "replied" in shown[0]
    steps = [json.loads(line) for line in shown[1:]]
    assert any("search_products" in json.dumps(step) for step in steps)
    assert not any("0671112233" in line or "671112233" in line for line in shown)
    nothing = await asyncio.to_thread(hub, "trace", str(uuid4()))
    assert nothing.output == "the assistant has not answered in this conversation\n"


def test_the_version() -> None:
    assert hub("version").output.count(".") == 2


def test_an_error_of_ours_is_one_line(
    no_settings: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["hub", "check"])
    with pytest.raises(SystemExit) as end:
        cli.main()
    assert end.value.code == 1
    assert "DATABASE_URL: Field required" in capsys.readouterr().err


async def test_an_old_database_is_refused(database: Database) -> None:
    """Checked by the API and the worker before they start."""
    assert not await asyncio.to_thread(migrate.pending, database.url)
