from odoo.tests import tagged

from .common import AssistantCase


@tagged("post_install", "-at_install")
class TestParcel(AssistantCase):
    def move(self, picking, code, **more):
        reply = {"Number": picking.carrier_tracking_ref, "StatusCode": code, "Status": f"code {code}", **more}
        with self.nova_poshta({"getStatusDocuments": [reply]}):
            picking.action_novaposhta_track()

    def test_the_customer_hears_of_the_waybill_and_of_the_arrival_once(self):
        conversation = self.sync()
        order = self.quotation(conversation)
        picking = self.ship(order)
        self.move(picking, "5")
        waybill = self.events("parcel")
        self.assertEqual((waybill.payload["state"], waybill.payload["number"]), ("created", "20451111111111"))
        self.move(picking, "7", DatePayedKeeping="2027-01-03 00:00:00")
        self.move(picking, "7", DatePayedKeeping="2027-01-03 00:00:00")
        self.assertEqual(
            (self.events("parcel") - waybill).payload,
            {
                "conversation": conversation.hub_ref, "proposal": order.assistant_proposal_ref, "order": order.name,
                "number": "20451111111111", "state": "arrived", "status": "code 7", "city": "Львів",
                "branch": "Відділення №5 (до 30 кг): вул. Городоцька, 120", "free_until": "2027-01-03",
            },
        )
        answer = self.hub_env["sale.order"].hub_order_status(order.name, "0670000001")
        self.assertEqual((answer["state"], answer["parcel"]["free_until"]), ("arrived", "2027-01-03"))

    def test_an_order_without_a_chat_tells_nobody(self):
        picking = self.ship(self.quotation())
        self.move(picking, "7")
        self.assertFalse(self.events("parcel"))
