import psycopg2

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import MarketplaceCase


@tagged("post_install", "-at_install")
class TestListing(MarketplaceCase):
    def changed(self, marketplace="rozetka"):
        self.env.invalidate_all()
        return self.hub_env["marketplace.listing"].hub_listings_changed(marketplace)

    def sent(self, rows):
        self.hub_env["marketplace.listing"].hub_listings_sent([{k: row[k] for k in ("id", "price", "quantity")} for row in rows])

    def test_only_differences_are_sent(self):
        rows = self.changed()
        self.assertEqual(rows, [{"id": self.listing.id, "external_id": "9001", "price": "4704.00", "quantity": 4}])
        self.sent(rows)
        self.assertEqual(self.changed(), [])
        order = self.order()
        order.action_confirm()
        self.assertEqual(self.changed()[0]["quantity"], 3)
        self.assertEqual(self.changed("prom"), [])

    def test_a_change_during_the_sending_is_not_lost(self):
        rows = self.changed()
        self.tent.list_price = 5000
        self.sent(rows)
        self.assertEqual(self.changed()[0]["price"], "5600.00")

    def test_a_refusal_stays_visible_and_is_tried_again(self):
        self.hub_env["marketplace.listing"].hub_listings_sent([{"id": self.listing.id, "problem": "Item is blocked"}])
        self.assertEqual(self.listing.problem, "Item is blocked")
        self.assertEqual(len(self.changed()), 1)

    def test_those_that_were_refused_do_not_keep_the_others_out(self):
        stove = self.env["product.product"].create({"name": "Пальник", "type": "consu", "list_price": 850})
        other = self.listing.create({"marketplace": "rozetka", "product_id": stove.id, "external_id": "9002"})
        self.listing.problem = "Item is blocked"
        first = self.hub_env["marketplace.listing"].hub_listings_changed("rozetka", limit=1)
        self.assertEqual([row["id"] for row in first], [other.id])

    def test_what_is_withdrawn_here_is_no_longer_sold_there(self):
        self.sent(self.changed())
        for record, change in (
            (self.tent, {"active": False}), (self.tent, {"sale_ok": False}), (self.tent, {"list_price": 0}), (self.listing, {"active": False}),
        ):  # fmt: skip
            with self.subTest(change=change):
                before = {name: record[name] for name in change}
                record.write(change)
                rows = self.changed()
                self.assertEqual([(row["price"], row["quantity"]) for row in rows], [("4704.00", 0)])
                self.sent(rows)
                self.assertEqual(self.changed(), [])
                record.write(before)
                rows = self.changed()
                self.assertEqual([row["quantity"] for row in rows], [4])
                self.sent(rows)

    def test_what_was_never_offered_is_not_taken_back(self):
        self.listing.active = False
        self.assertEqual(self.changed(), [])

    def test_a_listing_is_archived_and_not_deleted(self):
        manager = new_test_user(self.env, "manager", groups="sales_team.group_sale_manager")
        with self.assertRaises(AccessError):
            self.listing.with_user(manager).unlink()
        with mute_logger("odoo.sql_db"), self.assertRaises(psycopg2.IntegrityError), self.env.cr.savepoint():
            self.tent.unlink()

    def test_the_reserve_never_shows_a_negative_stock(self):
        self.listing.reserve = 50
        self.assertEqual(self.changed()[0]["quantity"], 0)

    def test_what_the_database_refuses(self):
        for values in ({"external_id": "9001", "marketplace": "rozetka"}, {"reserve": -1}, {"markup": -100}):
            with self.subTest(values=values), mute_logger("odoo.sql_db"), self.assertRaises(psycopg2.IntegrityError), self.env.cr.savepoint():
                self.env["marketplace.listing"].create({"marketplace": "prom", "external_id": "1", "product_id": self.tent.id, **values})
