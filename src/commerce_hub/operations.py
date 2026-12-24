"""What a person does with a running hub from the command line."""

import asyncio
import json
from collections.abc import Iterator, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any
from uuid import UUID

from commerce_hub.adapters.channels.telegram import TelegramSender
from commerce_hub.config import Settings
from commerce_hub.errors import ConfigError
from commerce_hub.services.queue import about
from commerce_hub.store import migrate
from commerce_hub.store.database import Database
from commerce_hub.wiring import App, Check

_UPDATES = ["message", "callback_query"]


def refuse_a_foreign_database(settings: Settings) -> None:
    if migrate.pending(settings.database_url.get_secret_value()):
        raise ConfigError("the database is not at the revision of this version: run «hub migrate»")


async def ask_everybody(opening: AbstractAsyncContextManager[App]) -> dict[str, str | None]:
    """What is wrong with each system that is connected, None when it answers and knows us."""
    async with opening as app:
        problems = await asyncio.gather(*(_problem(check) for check in app.checks.values()))
        return dict(zip(app.checks, problems, strict=True))


async def _problem(check: Check) -> str | None:
    try:
        async with asyncio.timeout(20):
            await check()
    except Exception as error:  # noqa: BLE001  # each problem is shown, and the others are asked too
        return f"{type(error).__name__}: {error}"
    return None


async def set_telegram_webhook(telegram: TelegramSender, address: str, secret: str) -> None:
    await telegram.call(
        "setWebhook",
        {
            "url": f"{address.rstrip('/')}/webhooks/telegram",
            "secret_token": secret,
            "allowed_updates": _UPDATES,
        },
    )


async def failed_jobs(database: Database) -> list[dict[str, Any]]:
    async with database.transaction() as tx:
        return await tx.jobs.failed()


async def run_again(database: Database, job_ids: list[int]) -> list[int]:
    """The jobs that were queued again. Others had not failed."""
    async with database.transaction() as tx:
        return [job_id for job_id in job_ids if await tx.jobs.run_again(job_id)]


async def trace(database: Database, conversation: UUID, limit: int) -> list[dict[str, Any]]:
    async with database.transaction() as tx:
        return await tx.traces.of_conversation(conversation, limit)


def show_job(job: Mapping[str, Any]) -> str:
    when: datetime = job["created_at"]
    facts = "".join(f", {name} {value}" for name, value in about(job["payload"]).items())
    return (
        f"{job['id']}  {when:%Y-%m-%d %H:%M}  {job['kind']}{facts}, {job['attempts']} attempts:"
        f" {job['error']}"
    )


def show_trace(turn: Mapping[str, Any]) -> Iterator[str]:
    when: datetime = turn["created_at"]
    yield (
        f"{when:%Y-%m-%d %H:%M:%S}  {turn['outcome']}  {turn['duration_ms']} ms"
        f"  ${turn['cost_usd']}  {turn['model']}, prompt {turn['prompt_version']}"
    )
    for step in turn["steps"]:
        yield f"    {json.dumps(step, ensure_ascii=False)}"
