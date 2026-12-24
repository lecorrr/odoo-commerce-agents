"""For our own tools: n8n asks for reminders and numbers, monitoring for health and metrics."""

from collections.abc import Iterator, Mapping
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Query, Response
from fastapi.responses import PlainTextResponse
from pydantic import AwareDatetime

from commerce_hub.api.access import Hub, our_own_tool
from commerce_hub.services.automation import Reminder, ReviewRequest
from commerce_hub.store.statistics import Snapshot
from commerce_hub.wiring import utc_now

public = APIRouter()
router = APIRouter(dependencies=[Depends(our_own_tool)])


@public.get("/health")
async def health() -> dict[str, bool]:
    """The process runs. What it needs is asked by /ready."""
    return {"ok": True}


@public.get("/ready")
async def ready(app: Hub, response: Response) -> dict[str, bool]:
    try:
        await app.database.check()
    except Exception:  # noqa: BLE001  # whatever it is, the answer is the same
        response.status_code = 503
        return {"ok": False}
    return {"ok": True}


@router.post("/automation/notify")
async def notify(
    notice: Annotated[Reminder | ReviewRequest, Body(discriminator="kind")], app: Hub
) -> dict[str, bool]:
    return {"reached": await app.hub.automation.notify(notice)}


@router.get("/automation/digest")
async def digest(
    app: Hub, since: Annotated[AwareDatetime, Query()], until: Annotated[AwareDatetime, Query()]
) -> dict[str, Any]:
    return await app.hub.automation.digest(since, until)


@router.get("/metrics")
async def metrics(app: Hub) -> PlainTextResponse:
    since: datetime = utc_now() - timedelta(hours=1)
    async with app.database.transaction() as tx:
        snapshot = await tx.statistics.snapshot(since)
    return PlainTextResponse(
        "\n".join(_lines(snapshot)) + "\n", media_type="text/plain; version=0.0.4"
    )


def _lines(now: Snapshot) -> Iterator[str]:
    """The text format of Prometheus. All are gauges, read from the tables at this moment."""
    yield from _gauge("jobs", "Jobs by state", "state", {
        "queued": now.jobs_queued, "running": now.jobs_running, "failed": now.jobs_failed,
    })  # fmt: skip
    yield from _gauge("oldest_due_job_seconds", "How far the workers are behind", "", {
        "": now.oldest_due_job_seconds,
    })  # fmt: skip
    yield from _gauge("conversations", "Conversations by who answers", "handler", now.conversations)
    yield from _gauge("longest_wait_seconds", "Of a customer who was promised a person", "", {
        "": now.longest_wait_seconds,
    })  # fmt: skip
    yield from _gauge("messages_failed", "Messages that did not reach a customer", "", {
        "": now.messages_failed,
    })  # fmt: skip
    yield from _gauge("answers_last_hour", "Answers of the assistant", "outcome", now.turns)
    yield from _gauge("answer_seconds", "Time of an answer, last hour", "quantile", {
        "0.5": now.turn_seconds_median, "0.95": now.turn_seconds_p95,
    })  # fmt: skip
    yield from _gauge("model_cost_usd_last_hour", "What the model cost", "", {"": now.cost_usd})


def _gauge(name: str, help_text: str, label: str, values: Mapping[str, float]) -> Iterator[str]:
    yield f"# HELP hub_{name} {help_text}"
    yield f"# TYPE hub_{name} gauge"
    for value, number in values.items():
        labels = f'{{{label}="{value}"}}' if label else ""
        yield f"hub_{name}{labels} {number}"
