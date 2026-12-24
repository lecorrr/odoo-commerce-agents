"""1C's exchange, the tools of our own, and a look at every door at once."""

import base64
import re
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import pytest

from commerce_hub.api.app import create_api
from tests.api.conftest import Door
from tests.house import SECRETS
from tests.services.test_background import IMPORT

TOOL = {"Authorization": f"Bearer {SECRETS['automation_token']}"}
EXCHANGE = "/1c/exchange"


def basic(password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"1c:{password}".encode()).decode()}


async def session(door: Door) -> dict[str, str]:
    response = await door.http.get(
        f"{EXCHANGE}?type=catalog&mode=checkauth", headers=basic(SECRETS["onec_password"])
    )
    word, name, value = response.text.split("\n")
    assert word == "success"
    return {"Cookie": f"{name}={value}"}


async def step(door: Door, who: dict[str, str], query: str, content: bytes | None = None) -> str:
    method = "GET" if content is None else "POST"
    url = f"{EXCHANGE}?{query}"
    response = await door.http.request(method, url, headers=who, content=content)
    assert response.status_code == 200
    return response.text


async def test_1c_uploads_its_catalogue(door: Door) -> None:
    who = await session(door)
    assert await step(door, who, "type=catalog&mode=init") == "zip=no\nfile_limit=2000000"
    file = "type=catalog&mode=file&filename=import.xml"
    assert await step(door, who, file, IMPORT[:200]) == "success"
    assert await step(door, who, file, IMPORT[200:]) == "success"
    assert await step(door, who, "type=catalog&mode=file&filename=a/b.jpg", b"\xff") == "success"
    ask = "type=catalog&mode=import&filename=import.xml"
    assert (await step(door, who, ask)).startswith("progress\nimport.xml")
    assert (await step(door, who, ask)).startswith("progress")
    await door.house.work()
    assert (await step(door, who, ask)).startswith("success")
    assert [row["sku"] for _, row in door.house.office.onec_rows] == ["TENT-2"]


async def test_1c_takes_orders(door: Door) -> None:
    who = await session(door)
    door.house.office.onec_documents = [
        {
            "id": 7, "number": "S00007", "date": "2026-12-24", "time": "12:00:00",
            "currency": "UAH", "total": "4200.00", "cancelled": False,
            "customer": {"id": 1, "name": "Олена", "phone": "+380671112233"},
            "comment": "", "lines": [],
        }
    ]  # fmt: skip
    assert "S00007" in await step(door, who, "type=sale&mode=query")
    assert await step(door, who, "type=sale&mode=success") == "success"
    assert door.house.office.onec_taken == [7]


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("type=sale&mode=file&filename=o.xml", "Orders are changed in Odoo"),
        ("type=catalog&mode=deactivate", "does not know mode=deactivate"),
        ("type=reference&mode=init", "does not know type=reference"),
        ("type=catalog&mode=import&filename=x.xml", "x.xml was not uploaded"),
    ],
)
async def test_1c_shows_its_user_why_a_step_failed(door: Door, query: str, reason: str) -> None:
    answer = await step(door, await session(door), query)
    assert answer.startswith("failure\n")
    assert reason in answer


async def test_only_1c_can_exchange(door: Door) -> None:
    url = f"{EXCHANGE}?type=catalog&mode=init"
    for headers in ({}, {"Cookie": "exchange=x-1.00"}, basic(SECRETS["onec_password"])):
        assert (await door.http.get(url, headers=headers)).status_code == 401
    # A token of the website's chat is signed with the same secret, and is still not a session.
    token = (await door.http.post("/chat/sessions")).json()["token"]
    headers = {"Cookie": f"exchange={token}"}
    assert (await door.http.get(url, headers=headers)).status_code == 401


async def test_a_session_of_1c_ends(door: Door, monkeypatch: pytest.MonkeyPatch) -> None:
    who = await session(door)
    monkeypatch.setattr("commerce_hub.api.onec._SESSION_SECONDS", -1)
    response = await door.http.get(f"{EXCHANGE}?type=catalog&mode=init", headers=who)
    assert response.status_code == 401


async def test_the_password_of_1c_cannot_be_guessed_at_speed(door: Door) -> None:
    url = f"{EXCHANGE}?type=catalog&mode=checkauth"
    guesses = [*map(str, range(10)), SECRETS["onec_password"]]
    statuses = [(await door.http.get(url, headers=basic(guess))).status_code for guess in guesses]
    assert statuses == [401] * 10 + [429], "the right one is not told apart from the others"


# Our own tools


async def test_n8n_reminds_a_customer(door: Door) -> None:
    await door.house.customer("Привіт")
    chat = await door.house.chat()
    notice = {
        "kind": "parcel_waits",
        "conversation": str(chat.id),
        "order": "S00001",
        "parcel": {"number": "2045", "state": "arrived", "city": "Львів", "branch": "№5"},
    }
    response = await door.http.post("/automation/notify", json=notice, headers=TOOL)
    assert (response.status_code, response.json()) == (200, {"reached": True})
    wrong = {**notice, "kind": "advert"}
    response = await door.http.post("/automation/notify", json=wrong, headers=TOOL)
    assert response.status_code == 422


async def test_the_numbers_of_a_day_for_n8n(door: Door) -> None:
    await door.house.customer("Привіт")
    now = datetime.now(tz=UTC)
    period = {
        "since": (now - timedelta(days=1)).isoformat(),
        "until": (now + timedelta(minutes=1)).isoformat(),
    }
    response = await door.http.get("/automation/digest", params=period, headers=TOOL)
    assert response.json()["conversations"] == {"telegram": 1}
    period["since"] = "2026-12-24T00:00:00"  # whose midnight?
    response = await door.http.get("/automation/digest", params=period, headers=TOOL)
    assert response.status_code == 422


async def test_metrics_for_prometheus(door: Door) -> None:
    await door.house.customer("Привіт")
    text = (await door.http.get("/metrics", headers=TOOL)).text
    assert 'hub_conversations{handler="assistant"} 1\n' in text
    assert re.search(r'^hub_jobs\{state="queued"\} \d+$', text, re.MULTILINE)
    for line in text.splitlines():
        assert re.fullmatch(r'# (HELP|TYPE) \S+ .+|hub_\w+(\{\w+="[\w.]+"\})? [\d.e+-]+', line)


async def test_health_and_readiness(door: Door, monkeypatch: pytest.MonkeyPatch) -> None:
    assert (await door.http.get("/health")).json() == {"ok": True}
    assert (await door.http.get("/ready")).status_code == 200

    async def broken() -> None:
        raise ConnectionError

    monkeypatch.setattr(door.house.database, "check", broken)
    assert (await door.http.get("/ready")).status_code == 503
    assert (await door.http.get("/health")).status_code == 200


PUBLIC = {
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/shop/products"),
    ("GET", "/shop/products/{product_id}"),
    ("GET", "/shop/articles"),
    ("POST", "/chat/sessions"),
}


async def test_every_door_is_closed_unless_we_opened_it(door: Door) -> None:
    """A new route is in this test by itself, and fails it until somebody decides who may come."""
    schema = create_api(nullcontext(door.app)).openapi()
    routes = {
        (method.upper(), path) for path, methods in schema["paths"].items() for method in methods
    }
    assert len(routes) > 15
    assert routes >= PUBLIC
    for method, path in routes - PUBLIC:
        query = {"type": "sale", "mode": "query"} if path == EXCHANGE else {}
        response = await door.http.request(method, path, params=query)
        assert response.status_code in {401, 403}, f"{method} {path} is open"


async def test_nobody_is_told_how_the_api_looks(door: Door) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (await door.http.get(path)).status_code == 404
