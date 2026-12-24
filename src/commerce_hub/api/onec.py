"""The exchange that 1C has built in for websites. It speaks HTTP in its own way: every step is a
GET or a POST to one address, and the answer is a few lines of text that start with one word.
"""

import base64
import binascii
import logging
import secrets
import time
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response

from commerce_hub.api.access import Doors, Guard, Hub, address_of, read_body
from commerce_hub.core import signing
from commerce_hub.errors import BadExchange, HubError
from commerce_hub.services.onec import OneC
from commerce_hub.store.exchange import ExchangeFile
from commerce_hub.wiring import App

log = logging.getLogger(__name__)
router = APIRouter()
_COOKIE = "exchange"
_PURPOSE = "1c"
_SESSION_SECONDS = 12 * 3600
_LARGEST_PIECE = 2_000_000
_CODES = {"uploading": "progress", "queued": "progress", "done": "success", "failed": "failure"}


@router.get("/1c/exchange")
@router.post("/1c/exchange")
async def exchange(
    request: Request,
    app: Hub,
    doors: Guard,
    kind: Annotated[str, Query(alias="type")],
    mode: str,
    filename: str = "",
) -> Response:
    onec = app.hub.onec
    if onec is None or app.settings.onec_password is None:
        raise HTTPException(404)
    if kind not in {"catalog", "sale"}:
        return _text("failure", f"This shop does not know type={kind}")
    if mode == "checkauth":
        return _new_session(request, app, doors)
    session = _session(request, app)
    try:
        return await _step(request, onec, session, kind, mode, filename)
    except HubError as error:
        log.warning("1C, %s, %s: %s", kind, mode, error)
        return _text("failure", str(error))


async def _step(
    request: Request, onec: OneC, session: str, kind: str, mode: str, filename: str
) -> Response:
    match kind, mode:
        case _, "init":
            return _text("zip=no", f"file_limit={_LARGEST_PIECE}")
        case "catalog", "file":
            # 1C also sends pictures, one by one. Nothing here shows them.
            if filename.lower().endswith(".xml"):
                await onec.upload(session, filename, await read_body(request, _LARGEST_PIECE))
            return _text("success")
        case "catalog", "import":
            return _outcome(await onec.import_file(session, filename))
        case "sale", "query":
            return Response(await onec.orders(session), media_type="application/xml; charset=utf-8")
        case "sale", "success":
            await onec.orders_taken(session)
            return _text("success")
        case "sale", "file":
            raise BadExchange("Orders are changed in Odoo. Switch off sending them back in 1C.")
    raise BadExchange(f"This shop does not know mode={mode}")


def _outcome(file: ExchangeFile) -> Response:
    return _text(_CODES[file.state], file.error or f"{file.name}, {file.size} bytes")


def _text(*lines: str) -> Response:
    return Response("\n".join(lines), media_type="text/plain; charset=utf-8")


def _new_session(request: Request, app: App, doors: Doors) -> Response:
    address = address_of(request)
    # Before the password is looked at, or the limit would not stop the guess that is right.
    doors.wrong_passwords.check(address)
    if not _knows_password(request, app):
        doors.wrong_passwords.use(address)
        raise HTTPException(401, "a wrong name or password", {"WWW-Authenticate": "Basic"})
    value = f"{secrets.token_hex(8)}-{int(time.time())}"
    token = signing.seal(app.settings.session_secret.get_secret_value(), _PURPOSE, value)
    return _text("success", _COOKIE, token)


def _session(request: Request, app: App) -> str:
    """After the first step 1C shows only the cookie that it was given."""
    token = request.cookies.get(_COOKIE, "")
    value = signing.unseal(app.settings.session_secret.get_secret_value(), _PURPOSE, token)
    if value is None or time.time() - int(value.split("-")[1]) > _SESSION_SECONDS:
        raise HTTPException(401, "no session", {"WWW-Authenticate": "Basic"})
    return value


def _knows_password(request: Request, app: App) -> bool:
    scheme, _, encoded = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic" or app.settings.onec_password is None:
        return False
    try:
        given = base64.b64decode(encoded, validate=True).decode()
    except (binascii.Error, UnicodeDecodeError):
        return False
    expected = f"{app.settings.onec_user}:{app.settings.onec_password.get_secret_value()}"
    return signing.same(expected, given)
