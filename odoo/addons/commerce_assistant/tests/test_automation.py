from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, ConcurrencyError, ValidationError
from odoo.sql_db import db_connect
from odoo.tests import tagged

from .common import AssistantCase


@tagged("post_install", "-at_install")
class TestAutomation(AssistantCase):
    def test_what_runs_out_soon(self):
        order = self.order(order_line=[(0, 0, {"product_id": self.stove.id, "product_uom_qty": 1})])
        order.action_confirm()
        order.date_order = self.days_ago(3)
        rows = {row["sku"]: row for row in self.automation_env["product.product"].automation_low_stock(days=30)}
        self.assertNotIn("STOVE-1", rows, "one left, one sold a month: exactly 30 days, not fewer")
        self.stock(self.stove, -1)
        rows = {row["sku"]: row for row in self.automation_env["product.product"].automation_low_stock(days=7)}
        self.assertEqual((rows["STOVE-1"]["left"], rows["STOVE-1"]["days_left"]), (0, 0.0))
        self.assertNotIn("TENT-2", rows)

    def test_a_parcel_nobody_collects_is_reminded_of_once(self):
        with_chat, without = self.ship(self.quotation(self.sync())), self.ship(self.quotation())
        (with_chat | without).write({"novaposhta_state": "arrived", "novaposhta_arrived_at": self.days_ago(4)})
        pickings = self.automation_env["stock.picking"]
        rows = pickings.automation_uncollected(days=3)
        self.assertEqual({row["id"] for row in rows}, {with_chat.id, without.id})
        self.assertEqual([bool(row["conversation"]) for row in rows if row["id"] == with_chat.id], [True])
        self.assertTrue(pickings.automation_reminded(with_chat.id, reached=True))
        self.assertTrue(pickings.automation_reminded(without.id, reached=False))
        self.assertFalse(pickings.automation_reminded(without.id, reached=False))
        self.assertEqual(pickings.automation_uncollected(days=3), [])
        self.assertFalse(with_chat.activity_ids)
        self.assertEqual((len(without.activity_ids), without.activity_ids.user_id), (1, self.operator))

    def test_a_review_is_asked_for_once_and_only_in_a_chat(self):
        order, silent = self.quotation(self.sync()), self.quotation()
        for picking in (self.ship(order), self.ship(silent)):
            picking.write({"novaposhta_state": "received", "novaposhta_checked_at": self.days_ago(8)})
        orders = self.automation_env["sale.order"]
        self.assertEqual([row["order"] for row in orders.automation_reviews_due(days=7)], [order.name])
        self.assertEqual(orders.automation_reviews_due(days=9), [])
        self.assertTrue(orders.automation_review_asked(order.id))
        self.assertEqual(orders.automation_reviews_due(days=7), [])

    def test_the_morning_numbers(self):
        orders, day = self.automation_env["sale.order"], {"since": f"{self.days_ago(1)}", "until": f"{self.days_ago(-1)}"}
        before = orders.automation_digest(**day)
        parcel = self.ship(self.quotation(self.sync()))
        self.quotation(self.waiting(channel="web"))
        after = orders.automation_digest(**day)
        grown = {key: after[key] - before[key] for key in ("orders", "orders_from_assistant", "conversations", "handed_over", "drafts_to_check")}
        self.assertEqual(grown, {"orders": 1, "orders_from_assistant": 1, "conversations": 2, "handed_over": 1, "drafts_to_check": 1})
        self.assertEqual(float(after["revenue"]) - float(before["revenue"]), 5900.0)
        self.assertEqual(after["by_channel"].get("web", 0) - before["by_channel"].get("web", 0), 1)
        # An old parcel that came back today is news of today, and the order of today is not of yesterday.
        parcel.write({"novaposhta_state": "refused", "novaposhta_checked_at": self.days_ago(3)})
        self.assertEqual(orders.automation_digest(**day)["parcels_refused"], before["parcels_refused"])
        then = orders.automation_digest(since=f"{self.days_ago(4)}", until=f"{self.days_ago(2)}")
        self.assertEqual((then["orders"], then["parcels_refused"]), (0, 1))

    def test_the_morning_numbers_say_when_the_next_key_ends(self):
        def days_left():
            return self.automation_env["sale.order"].automation_digest("2026-12-24 00:00:00", "2026-12-25 00:00:00")["keys_end_in_days"]

        accounts = self.hub_user | self.automation_env.user
        self.env["res.users.apikeys"].search([("user_id.share", "=", True)]).unlink()
        self.assertIsNone(days_left())
        for user, days in zip(accounts, (80, 9), strict=True):
            end = fields.Datetime.now() + timedelta(days=days, hours=1)
            self.env["res.users.apikeys"].with_user(user).sudo()._generate("rpc", "test", end)
        self.assertEqual(days_left(), 9)

    def test_a_request_from_the_site_becomes_a_lead_and_a_second_one_joins_it(self):
        leads = self.automation_env["crm.lead"]
        form = {"name": "Петро", "phone": "050 000 00 07", "message": "Потрібно 20 наметів для табору", "page": "/tents"}
        first = leads.automation_create_lead(form)
        self.assertEqual(leads.automation_create_lead({**form, "message": "Ще й спальники"}), {"id": first["id"], "created": False})
        lead = self.env["crm.lead"].browse(first["id"])
        self.assertEqual((lead.contact_name, lead.phone_sanitized), ("Петро", "+380500000007"))
        self.assertIn("Ще й спальники", lead.message_ids[0].body)
        with self.assertRaisesRegex(ValidationError, "is not a phone number"):
            leads.automation_create_lead({**form, "phone": "дзвоніть"})

    def test_a_button_pressed_twice_makes_no_second_lead(self):
        """The second request comes while the first one is still being stored."""
        with db_connect(self.env.cr.dbname).cursor() as first:
            first.execute("SELECT pg_advisory_xact_lock(hashtextextended('+380500000007', 0))")
            with self.assertRaises(ConcurrencyError):
                self.automation_env["crm.lead"].automation_create_lead({"name": "Петро", "phone": "050 000 00 07"})

    def test_n8n_cannot_do_what_the_hub_can(self):
        with self.assertRaises(AccessError):
            self.automation_env["sale.order"].hub_create_quotation(self.proposal())
        with self.assertRaises(AccessError):
            self.hub_env["sale.order"].automation_digest("2026-12-24 00:00:00", "2026-12-25 00:00:00")
