"""python -m tests.load 50 100 200: so many customers at once in the running demo. See make load."""

import argparse
import asyncio
import random
import resource
import sys
import time
from collections.abc import Sequence

import httpx

from tests.load.crowd import Crowd, levels_from
from tests.load.report import Row, failures, table
from tests.load.visit import Goods, What
from tests.stack.conftest import Shopkeeper, settings_of_the_shop

# Of customers who were interrupted just after they had said yes.
_LAST_ORDERS_COME_WITHIN = 10
_CLOSED_AT_ONCE = 8


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.load", description=__doc__)
    parser.add_argument("customers", type=int, nargs="+", help="at once, from fewer to more")
    sizes = parser.parse_args().customers
    if sizes[0] < 1 or sorted(set(sizes)) != sizes:
        parser.error("name the numbers of customers from fewer to more")
    _allow_connections(sizes[-1])
    return asyncio.run(_load(sizes, settings_of_the_shop()))


def _allow_connections(customers: int) -> None:
    """A terminal starts with 1,024 open files, and each browser takes two or three."""
    needed = 100 + 4 * customers
    allowed, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    if allowed < needed:
        resource.setrlimit(resource.RLIMIT_NOFILE, (needed, most))


async def _load(sizes: Sequence[int], settings: dict[str, str]) -> int:
    def at(port: str) -> str:
        return f"http://127.0.0.1:{settings[port]}"

    async with httpx.AsyncClient(base_url=at("ODOO_PORT"), timeout=120, trust_env=False) as odoo:
        shopkeeper = Shopkeeper(odoo)
        await shopkeeper.sign_in(settings["ODOO_ADMIN_PASSWORD"])
        phones = f"+38067{random.randrange(1000):03}"
        crowd = Crowd(at("WEB_PORT"), await _goods(at("HUB_PORT")), phones)
        levels = levels_from(time.monotonic(), sizes)
        stopped = False
        try:
            await crowd.fill(levels)
        except asyncio.CancelledError:  # Ctrl+C: what was measured so far is worth reading
            stopped = True
            await asyncio.sleep(_LAST_ORDERS_COME_WITHIN)
        orders = await shopkeeper.find(
            "sale.order", [("novaposhta_phone", "=like", f"{phones}%")],
            "name", "novaposhta_phone", "partner_id", "assistant_conversation_id",
        )  # fmt: skip
        problems = failures(crowd.visits, orders)
        print(f"\n{table(levels, crowd.visits)}\n")
        print("\n".join(["This went wrong:", *problems]) if problems else _praise(crowd, orders))
        await _tidy_up(shopkeeper, orders)
    if problems:
        return 1
    return 130 if stopped else 0


def _praise(crowd: Crowd, orders: Sequence[Row]) -> str:
    served = sum(wait.what is not What.PAGE for visit in crowd.visits for wait in visit.waits)
    return f"All {served} messages were answered. {len(orders)} orders are in Odoo, each once."


async def _goods(hub: str) -> list[Goods]:
    async with httpx.AsyncClient(trust_env=False) as http:
        products = (await http.get(f"{hub}/shop/products")).raise_for_status().json()
    return [
        Goods(f"/products/{product['id']}", variant["sku"])
        for product in products
        for variant in product["variants"]
        if variant["available"] > 0
    ]


async def _tidy_up(shopkeeper: Shopkeeper, orders: Sequence[Row]) -> None:
    """Nobody wants to look for an order of their own among hundreds of these. The chats are closed
    and stay, because Odoo lets nobody delete one.
    """
    chats = iter([chat[0] for order in orders if (chat := order["assistant_conversation_id"])])

    async def close() -> None:
        for chat in chats:
            await shopkeeper.call("assistant.conversation", "action_close", [chat])

    async with asyncio.TaskGroup() as group:
        for _ in range(_CLOSED_AT_ONCE):
            group.create_task(close())
    await shopkeeper.call("sale.order", "unlink", [order["id"] for order in orders])
    customers = {order["partner_id"][0] for order in orders}
    await shopkeeper.call("res.partner", "unlink", sorted(customers))


if __name__ == "__main__":
    sys.exit(main())
