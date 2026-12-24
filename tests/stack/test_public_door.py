"""What the internet reaches: Caddy as in a public shop, in front of the running one."""

import json
import os
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest

from tests.stack.conftest import ROOT

pytestmark = pytest.mark.stack

SHOP, DESK = "http://shop.test", "http://odoo.test"
ANYBODY, SOMEBODY_ELSE = "0.0.0.0/0", "203.0.113.0/24"


def docker(*words: str, **environment: str) -> str:
    done = subprocess.run(  # noqa: S603  # our own words
        ["docker", *words],  # noqa: S607
        cwd=ROOT, env={**os.environ, **environment}, check=False, capture_output=True, text=True,
        timeout=120,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@contextmanager
def public_door(allowed: str) -> Iterator[httpx.Client]:
    """The service of compose.public.yaml, without certificates and on a port of its own."""
    names = {"SHOP_DOMAIN": SHOP, "ODOO_DOMAIN": DESK, "ODOO_ALLOWED_IPS": allowed}
    files = ("--file", "compose.yaml", "--file", "compose.public.yaml")
    shop = json.loads(docker("compose", *files, "config", "--format", "json", **names))
    container = docker(
        "run", "--rm", "--detach", "--publish", "127.0.0.1::80",
        "--network", shop["networks"]["default"]["name"],
        "--volume", f"{ROOT}/caddy/Caddyfile:/etc/caddy/Caddyfile:ro",
        *(word for name in names for word in ("--env", name)),
        shop["services"]["caddy"]["image"],
        **names,
    )  # fmt: skip
    try:
        address = docker("port", container, "80/tcp")
        with httpx.Client(base_url=f"http://{address}") as client:
            wait_for_an_answer(client)
            yield client
    finally:
        docker("stop", "--time", "1", container)


def wait_for_an_answer(door: httpx.Client, seconds: float = 30) -> None:
    """Docker takes connections before Caddy listens behind it, and then drops them."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            door.get("/")
        except httpx.TransportError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)
        else:
            return


@pytest.fixture(scope="module")
def door(settings: dict[str, str]) -> Iterator[httpx.Client]:
    with public_door(ANYBODY) as client:
        yield client


def ask(door: httpx.Client, method: str, site: str, path: str) -> httpx.Response:
    return door.request(method, path, headers={"Host": site.removeprefix("http://")})


def test_customers_open_the_website(door: httpx.Client, settings: dict[str, str]) -> None:
    page = ask(door, "GET", SHOP, "/")
    assert (page.status_code, settings["SHOP_NAME"] in page.text) == (200, True)


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("POST", "/webhooks/telegram", 401),
        ("GET", "/webhooks/meta", 403),
        ("POST", "/webhooks/meta", 401),
        ("GET", "/1c/exchange?type=catalog&mode=checkauth", 401),
    ],
)
def test_services_reach_the_hub_and_have_to_prove_who_they_are(
    door: httpx.Client, method: str, path: str, status: int
) -> None:
    assert ask(door, method, SHOP, path).status_code == status


@pytest.mark.parametrize("path", ["/metrics", "/hooks/odoo", "/chat/sessions", "/shop/products"])
def test_the_rest_of_the_hub_stays_inside(door: httpx.Client, path: str) -> None:
    answer = ask(door, "GET", SHOP, path)
    assert (answer.status_code, "Стежка тут закінчується" in answer.text) == (404, True)


def test_people_of_the_shop_open_odoo(door: httpx.Client) -> None:
    assert "oe_login_form" in ask(door, "GET", DESK, "/web/login").text


@pytest.mark.parametrize(
    "path",
    [
        "/json/2/res.partner/search",
        "/jsonrpc",
        "/jsonrpc/",
        "/xmlrpc/2/common",
        "/web/database/manager",
        "/web/database/selector",
        "/web//database/manager",
    ],
)
def test_nobody_reaches_the_doors_of_programs_in_odoo(door: httpx.Client, path: str) -> None:
    answer = ask(door, "POST", DESK, path)
    assert (answer.status_code, answer.content) == (404, b"")


def test_a_stranger_gets_no_answer_from_odoo(settings: dict[str, str]) -> None:
    with public_door(SOMEBODY_ELSE) as door:
        assert ask(door, "GET", SHOP, "/robots.txt").status_code == 200
        with pytest.raises(httpx.RemoteProtocolError):
            ask(door, "GET", DESK, "/web/login")
        claim = {"Host": "odoo.test", "X-Forwarded-For": "203.0.113.7"}
        with pytest.raises(httpx.RemoteProtocolError):
            door.get("/web/login", headers=claim)
