"""Orders of a marketplace go to Odoo. Decisions, waybills, prices and stock go back."""

from commerce_hub.contracts import CancelReason, MarketplaceOrder
from commerce_hub.ports import MarketplaceShop, ShopSystem
from commerce_hub.services.notices import tell_team
from commerce_hub.services.progress import Progress
from commerce_hub.store.database import Database
from commerce_hub.store.jobs import Job

_FULL_BATCH = 500  # as many listings as Odoo gives at once


class MarketplaceSync:
    def __init__(self, database: Database, system: ShopSystem, shop: MarketplaceShop) -> None:
        self._database = database
        self._system = system
        self._shop = shop
        self._name = shop.marketplace.value
        self._label = self._name.capitalize()

    async def fetch_orders(self) -> bool:
        """One page. True when there is another one."""
        cursor = f"orders:{self._name}"
        async with self._database.transaction() as tx:
            progress = Progress.read(await tx.cursors.get(cursor))
        page = await self._shop.orders(progress.since, progress.after)
        async with self._database.transaction() as tx:
            for order in page.rows:
                # What is on its way needs nothing more. On the first day with the hub it would come
                # in as new, and be sent a second time.
                if order.is_sent and not order.cancelled:
                    continue
                news = "cancelled" if order.cancelled else "new"
                if await tx.messages.is_new_event(self._name, f"{order.id}:{news}"):
                    await tx.jobs.add(
                        "marketplace_order",
                        f"{self._name}:{order.id}",
                        order.model_dump(mode="json"),
                    )
            for order_id, why in page.unreadable.items():
                if await tx.messages.is_new_event(self._name, f"{order_id}:unreadable"):
                    await tell_team(
                        tx,
                        "unreadable_order",
                        f"Замовлення {order_id} з {self._label} треба внести вручну",
                        {"marketplace": self._name, "id": order_id, "why": why},
                    )
            await tx.cursors.move(cursor, str(progress.after_page(page)))
        return page.next_id is not None

    async def push_listings(self) -> bool:
        """Prices and stock that changed in Odoo since the marketplace last heard of them."""
        listings = await self._system.changed_listings(self._shop.marketplace)
        if not listings:
            return False
        outcomes = await self._shop.update_listings(listings)
        await self._system.report_listings(outcomes)
        # Those that were refused come again. A batch of nothing else is not asked for at once.
        return len(listings) >= _FULL_BATCH and any(not outcome.problem for outcome in outcomes)

    async def bring_order(self, job: Job) -> None:
        order = MarketplaceOrder.model_validate(job.payload)
        if order.cancelled:
            stored = await self._system.cancel_marketplace_order(order.marketplace, order.id)
            kind, title = (
                "cancelled_too_late",
                "Покупець скасував замовлення {}, а воно вже поїхало",
            )
        else:
            stored = await self._system.import_marketplace_order(order)
            kind, title = "order_to_check", "Замовлення {} чекає на перевірку"
        if stored and stored.needs_person:
            about = {"marketplace": self._name, "id": order.id, "order": stored.number}
            async with self._database.transaction() as tx:
                await tell_team(tx, kind, title.format(f"{stored.number} з {self._label}"), about)

    async def act(self, job: Job) -> None:
        """What a person decided about an order in Odoo."""
        news = job.payload
        match news["action"]:
            case "accept":
                await self._shop.accept(news["id"])
            case "cancel":
                await self._shop.cancel(news["id"], CancelReason(news["reason"]))
            case "ship":
                await self._shop.ship(news["id"], news["tracking"])


class Marketplaces:
    """Finds the marketplace that a job is about."""

    def __init__(self, syncs: dict[str, MarketplaceSync]) -> None:
        self._syncs = syncs

    async def bring_order(self, job: Job) -> None:
        await self._syncs[job.payload["marketplace"]].bring_order(job)

    async def act(self, job: Job) -> None:
        await self._syncs[job.payload["marketplace"]].act(job)
