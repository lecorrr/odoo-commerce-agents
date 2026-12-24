"""The command `hub`."""

import asyncio
import sys
import tempfile
from collections.abc import Awaitable, Callable
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import typer

from commerce_hub.errors import HubError

app = typer.Typer(no_args_is_help=True, add_completion=False, help="The commerce hub.")
_HEARTBEAT = Path(tempfile.gettempdir()) / "hub-worker-heartbeat"


@app.command()
def api(
    host: str = "127.0.0.1",
    port: int = 8060,
    trusted_proxies: Annotated[
        str, typer.Option(envvar="TRUSTED_PROXIES", help="Whose X-Forwarded-For to believe")
    ] = "127.0.0.1",
) -> None:
    """Serve the webhooks, the website and 1C."""
    import uvicorn

    from commerce_hub import logs, operations
    from commerce_hub.api.app import create_api
    from commerce_hub.config import Settings
    from commerce_hub.wiring import VERSION, open_app

    logs.set_up("api", VERSION)
    settings = Settings.load()
    operations.refuse_a_foreign_database(settings)
    uvicorn.run(
        create_api(open_app(settings, "api")),
        host=host,
        port=port,
        proxy_headers=True,
        forwarded_allow_ips=trusted_proxies,
        log_config=None,
        # Its lines would hold what Meta puts into the address when it verifies the webhook.
        access_log=False,
        server_header=False,
        timeout_graceful_shutdown=20,
    )


@app.command()
def worker() -> None:
    """Answer customers, send messages, copy orders: everything that takes time."""
    from commerce_hub import logs, operations
    from commerce_hub import worker as process
    from commerce_hub.config import Settings
    from commerce_hub.wiring import VERSION

    logs.set_up("worker", VERSION)
    settings = Settings.load()
    operations.refuse_a_foreign_database(settings)
    asyncio.run(process.run(settings, _HEARTBEAT))


@app.command()
def healthy() -> None:
    """For the health check of the worker's container."""
    from commerce_hub.heartbeat import is_alive

    raise typer.Exit(0 if is_alive(_HEARTBEAT) else 1)


@app.command()
def migrate(
    url: Annotated[str, typer.Option(envvar="MIGRATIONS_DATABASE_URL", show_default=False)],
    to: Annotated[str, typer.Option(help="A revision, to go back to it")] = "head",
) -> None:
    """Bring the database to the version that this code needs, or back."""
    from commerce_hub.store import migrate as migrations

    if to == "head":
        migrations.upgrade(url)
    else:
        migrations.downgrade(url, to)
    print("the database is ready")


@app.command()
def check() -> None:
    """Ask every connected system whether it answers and knows our key."""
    from commerce_hub import operations
    from commerce_hub.config import Settings
    from commerce_hub.wiring import open_app

    problems = asyncio.run(operations.ask_everybody(open_app(Settings.load(), "api")))
    for name, problem in problems.items():
        print(f"{'FAILED' if problem else 'ok':<8}{name}{f': {problem}' if problem else ''}")
    raise typer.Exit(1 if any(problems.values()) else 0)


@app.command()
def failed() -> None:
    """List the jobs that were given up."""
    from commerce_hub import operations

    jobs = _with_database(operations.failed_jobs)
    print("\n".join(map(operations.show_job, jobs)) or "no failed jobs")


@app.command()
def retry(job_ids: list[int]) -> None:
    """Do failed jobs again, after what was wrong has been repaired."""
    from commerce_hub import operations

    queued = _with_database(lambda database: operations.run_again(database, job_ids))
    print(f"queued again: {', '.join(map(str, queued)) or 'none, these jobs have not failed'}")


@app.command()
def trace(conversation: UUID, limit: int = 20) -> None:
    """Show what the assistant did in a conversation, step by step."""
    from commerce_hub import operations

    turns = _with_database(lambda database: operations.trace(database, conversation, limit))
    lines = [line for turn in reversed(turns) for line in operations.show_trace(turn)]
    print("\n".join(lines) or "the assistant has not answered in this conversation")


@app.command()
def telegram_webhook(address: str) -> None:
    """Tell Telegram where the hub is, for example https://hub.nebokrai.example."""
    import httpx

    from commerce_hub import operations
    from commerce_hub.adapters.channels.telegram import TelegramSender
    from commerce_hub.config import Settings
    from commerce_hub.errors import ConfigError

    settings = Settings.load()
    token, secret = settings.telegram_bot_token, settings.telegram_webhook_secret
    if token is None or secret is None:
        raise ConfigError("TELEGRAM_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET: needed for Telegram")

    async def set_it() -> None:
        async with httpx.AsyncClient(timeout=20) as client:
            telegram = TelegramSender(client, settings.telegram_url, token.get_secret_value())
            await operations.set_telegram_webhook(telegram, address, secret.get_secret_value())

    asyncio.run(set_it())
    print("Telegram knows the address")


@app.command("version")
def show_version() -> None:
    print(version("odoo-commerce-agents"))


def _with_database[Result](do: Callable[[Any], Awaitable[Result]]) -> Result:
    from commerce_hub.config import Settings
    from commerce_hub.store.database import Database

    async def run() -> Result:
        database = Database(Settings.load().database_url.get_secret_value(), connections=1)
        await database.open()
        try:
            return await do(database)
        finally:
            await database.close()

    return asyncio.run(run())


def main() -> None:
    try:
        app()
    except HubError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
