"""The same methods over HTTP, the way the hub reaches them."""

import json
import uuid
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from .common import AssistantCase


@tagged("post_install", "-at_install")
class TestApi(AssistantCase, HttpCase):
    def key(self, user):
        until = fields.Datetime.now() + timedelta(days=1)
        return self.env["res.users.apikeys"].with_user(user).sudo()._generate("rpc", "test", until)

    def ask(self, method, key, **arguments):
        headers = {"Content-Type": "application/json"} | ({"Authorization": f"bearer {key}"} if key else {})
        return self.url_open(f"/json/2/{method}", data=json.dumps(arguments), headers=headers)

    def test_the_hub_works_with_its_key_and_reads_nothing_else(self):
        key = self.key(self.hub_user)
        offers = self.ask("product.product/hub_offers", key, skus=["TENT-2"])
        self.assertEqual((offers.status_code, offers.json()[0]["price"]), (200, "4200.00"))
        update = {"conversation": {"id": str(uuid.uuid4()), "channel": "web", "state": "assistant", "revision": 1}, "messages": [self.message()]}
        self.assertEqual(self.ask("assistant.conversation/hub_sync", key, update=update).status_code, 200)
        orders = self.ask("sale.order/search_read", key, domain=[], fields=["name", "amount_total"])
        self.assertNotIn("S0", orders.text)
        self.assertEqual(self.ask("assistant.conversation/search_read", key, domain=[], fields=["customer_name"]).status_code, 403)

    def test_without_the_key_or_with_the_wrong_one(self):
        self.assertEqual(self.ask("product.product/hub_offers", None, skus=["TENT-2"]).status_code, 401)
        self.assertEqual(self.ask("product.product/hub_offers", "wrong", skus=["TENT-2"]).status_code, 401)
        self.assertEqual(self.ask("product.product/hub_offers", self.key(self.operator), skus=["TENT-2"]).status_code, 403)

    def test_mistakes_have_their_own_status(self):
        key = self.key(self.hub_user)
        wrong = self.ask("sale.order/hub_create_quotation", key, proposal={"id": "x"})
        self.assertEqual(wrong.status_code, 422)
        self.assertIn("proposal.id", wrong.json()["message"])
        self.assertEqual(self.ask("sale.order/hub_order_status", key, number="S1").status_code, 422)
