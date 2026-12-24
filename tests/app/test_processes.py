"""The two processes as they really run: started, asked, stopped by a signal."""

import asyncio
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from commerce_hub import logs, worker
from commerce_hub.adapters.channels.telegram import TelegramSender
from commerce_hub.heartbeat import is_alive
from tests.app.conftest import SECRET
from tests.house import House
from tests.http_stub import HttpStub


@contextmanager
def running(*arguments: str, temporary: Path) -> Iterator[subprocess.Popen[str]]:
    code = "from commerce_hub.cli import main; main()"
    with subprocess.Popen(  # noqa: S603  # our own program
        [sys.executable, "-c", code, *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, "TMPDIR": str(temporary)},
    ) as process:
        try:
            yield process
        finally:
            process.kill()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


async def wait_for_health(address: str) -> None:
    async with asyncio.timeout(20), httpx.AsyncClient() as client:
        while True:
            try:
                if (await client.get(f"{address}/ready")).status_code == 200:
                    return
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.05)


async def test_a_message_goes_through_both_processes(
    house: House,
    whole_shop: HttpStub,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    for name, value in {
        "DATABASE_URL": database_url,
        "LLM_PROVIDER": "scripted",
        "EMBEDDINGS_MODEL": "",
        "EMBEDDINGS_BASE_URL": "",
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("TELEGRAM_", "META_", "ROZETKA_", "PROM_", "TEAM_"):
        for variable in [variable for variable in os.environ if variable.startswith(name)]:
            monkeypatch.delenv(variable)
    whole_shop.pages |= {
        "/json/2/assistant.conversation/hub_sync": (200, {"id": 1}),
        "/json/2/product.product/hub_catalogue": (
            200,
            {"rows": [], "next_id": None, "as_of": "2026-12-24 10:00:00"},
        ),
        "/json/2/assistant.article/hub_articles": (
            200,
            {"rows": [], "as_of": "2026-12-24 10:00:00"},
        ),
    }
    port = free_port()
    address = f"http://127.0.0.1:{port}"
    with (
        running("api", "--port", str(port), temporary=tmp_path) as api,
        running("worker", temporary=tmp_path) as work,
    ):
        await wait_for_health(address)
        async with asyncio.timeout(20), httpx.AsyncClient(base_url=address) as visitor:
            token = (await visitor.post("/chat/sessions")).json()["token"]
            visitor.headers["authorization"] = f"Bearer {token}"
            sent = await visitor.post("/chat/messages", json={"id": str(uuid4()), "text": "Привіт"})
            assert sent.status_code == 202
            texts: list[str] = []
            while "Вітаю! Що шукаєте для походу?" not in texts:
                await asyncio.sleep(0.1)
                chat = (await visitor.get("/chat/messages")).json()
                texts = [message["text"] for message in chat["messages"]]
        assert is_alive(tmp_path / "hub-worker-heartbeat")
        outputs = {}
        for name, process in {"api": api, "worker": work}.items():
            process.send_signal(signal.SIGTERM)
            output, _ = await asyncio.to_thread(process.communicate, timeout=10)
            # uvicorn finishes its work and then lets the signal have its usual effect.
            assert process.returncode in {0, -signal.SIGTERM}, output
            outputs[name] = [json.loads(line) for line in output.splitlines()]
    assert outputs["api"][-2]["message"] == "Application shutdown complete."
    assert outputs["worker"][-1]["message"] == "the worker has stopped"
    for name, lines in outputs.items():
        assert {line["service"] for line in lines} == {name}
        assert any("is ready" in line["message"] for line in lines)
        assert not any("Привіт" in json.dumps(line, ensure_ascii=False) for line in lines)


async def test_a_worker_works_until_it_is_told_to_stop(house: House, tmp_path: Path) -> None:
    house.model.says("Вітаю! Що шукаєте?")
    await house.customer("Привіт")
    stop = asyncio.Event()
    heartbeat = tmp_path / "heartbeat"
    assert not is_alive(heartbeat)
    async with asyncio.timeout(15), asyncio.TaskGroup() as group:
        group.create_task(worker.serve(house.app(), stop, heartbeat))
        while "Вітаю! Що шукаєте?" not in house.sender.texts:  # noqa: ASYNC110  # a list has no event
            await asyncio.sleep(0.02)
        assert is_alive(heartbeat)
        stop.set()


async def test_a_queue_that_breaks_ends_the_worker(
    house: House, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Docker starts it again. A worker that only looks alive would be worse."""

    async def broken(*_: object) -> None:
        raise RuntimeError("the queue is broken")

    monkeypatch.setattr(house.hub.queue, "serve", broken)
    with pytest.raises(ExceptionGroup) as error:
        async with asyncio.timeout(5):
            await worker.serve(house.app(), asyncio.Event(), tmp_path / "beat")
    assert "the queue is broken" in str(error.value.exceptions[0])


def test_an_old_heartbeat_is_not_a_sign_of_life(tmp_path: Path) -> None:
    heartbeat = tmp_path / "heartbeat"
    heartbeat.write_text(str(time.time() - 61))
    assert not is_alive(heartbeat)
    heartbeat.write_text("")
    assert not is_alive(heartbeat)


def test_the_health_check_does_not_load_the_whole_hub() -> None:
    """Docker asks three times a minute, and loading everything takes seconds of a processor."""
    code = "import sys, commerce_hub.cli, commerce_hub.heartbeat; print(*sys.modules)"
    done = subprocess.run(  # noqa: S603  # our own words
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert not {"openai", "anthropic", "fastapi", "sqlalchemy", "psycopg"} & set(
        done.stdout.split()
    )


@pytest.fixture
def restored_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    for name in ("httpx", "httpx2", "alembic.runtime.migration", "pymorphy3"):
        logging.getLogger(name).setLevel(logging.NOTSET)


async def test_the_token_of_the_bot_is_not_logged(
    stub: HttpStub, capsys: pytest.CaptureFixture[str], restored_logging: None
) -> None:
    logs.set_up("worker", "1.2.3")
    stub.reply({"ok": True, "result": {}})
    async with httpx.AsyncClient() as client:
        await TelegramSender(client, stub.url, SECRET).check()
    try:
        raise ValueError("wrong")
    except ValueError:
        logging.getLogger("commerce_hub.test").exception("something failed")
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert not any(SECRET in json.dumps(line) for line in lines)
    assert lines[-1]["message"] == "something failed"
    assert "ValueError: wrong" in lines[-1]["traceback"]
    assert (lines[-1]["service"], lines[-1]["version"]) == ("worker", "1.2.3")
