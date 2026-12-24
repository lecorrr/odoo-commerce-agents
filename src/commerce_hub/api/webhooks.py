"""Messengers and Odoo bring news here. A 200 means that it is stored."""

import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import ValidationError

from commerce_hub.adapters.channels import meta, telegram
from commerce_hub.api.access import Hub, read_body
from commerce_hub.contracts import Incoming
from commerce_hub.core import signing
from commerce_hub.errors import BadExchange
from commerce_hub.services.office_events import Event
from commerce_hub.wiring import utc_now

log = logging.getLogger(__name__)
router = APIRouter()
_LARGEST = 1024 * 1024


@router.post("/webhooks/telegram")
async def telegram_update(request: Request, app: Hub) -> dict[str, str]:
    secret = app.settings.telegram_webhook_secret
    if secret is None or app.settings.telegram_bot_token is None:
        raise HTTPException(404)
    given = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not signing.same(secret.get_secret_value(), given):
        raise HTTPException(401, "a wrong secret")
    body = await read_body(request, _LARGEST)
    try:
        incoming = telegram.parse(body, utc_now())
    except BadExchange as error:
        # An error would make Telegram send this update for hours and hold back all later ones.
        log.error("an update was left out: %s", error)
        return {}
    if incoming:
        await app.hub.intake.receive(incoming)
    return telegram.stop_the_spinner(body) or {}


@router.get("/webhooks/meta")
async def meta_verification(request: Request, app: Hub) -> PlainTextResponse:
    """Meta asks this once, when somebody enters the address in the settings of the app."""
    token = app.settings.meta_verify_token
    if token is None:
        raise HTTPException(404)
    query = request.query_params
    given = query.get("hub.verify_token", "")
    if query.get("hub.mode") != "subscribe" or not signing.same(token.get_secret_value(), given):
        raise HTTPException(403, "a wrong token")
    return PlainTextResponse(query.get("hub.challenge", ""))


@router.post("/webhooks/meta")
async def meta_events(request: Request, app: Hub) -> PlainTextResponse:
    secret, app_id = app.settings.meta_app_secret, app.settings.meta_app_id
    if secret is None or app_id is None:
        raise HTTPException(404)
    body = await read_body(request, _LARGEST)
    signature = request.headers.get("x-hub-signature-256", "")
    if not signing.is_signed_by_meta(secret.get_secret_value(), body, signature):
        raise HTTPException(401, "a wrong signature")
    try:
        events = meta.parse(body, app_id)
    except BadExchange as error:
        # After many errors Meta switches the whole subscription off.
        log.error("a notification was left out: %s", error)
        events = []
    for event in events:
        if isinstance(event, Incoming):
            await app.hub.intake.receive(event)
        else:
            await app.hub.intake.answered_elsewhere(event)
    return PlainTextResponse("EVENT_RECEIVED")


@router.post("/hooks/odoo")
async def odoo_event(request: Request, app: Hub) -> dict[str, Any]:
    secret = app.settings.odoo_webhook_secret
    if secret is None:
        raise HTTPException(404)
    body = await read_body(request, _LARGEST)
    signature = request.headers.get("x-commerce-signature", "")
    if not signing.is_signed(secret.get_secret_value(), body, signature, time.time()):
        raise HTTPException(401, "a wrong signature")
    try:
        event = Event.model_validate_json(body)
    except ValidationError as error:
        raise BadExchange(f"not an event: {error.error_count()} errors") from error
    await app.hub.office_events.handle(event)
    return {"ok": True}
