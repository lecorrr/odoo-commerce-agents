from odoo.tests import tagged

from odoo.addons.delivery_novaposhta.client import NovaPoshtaError

from .common import NovaPoshtaCase


@tagged("post_install", "-at_install")
class TestTracking(NovaPoshtaCase):
    def track(self, picking, code, status="", **more):
        reply = {"Number": picking.carrier_tracking_ref, "StatusCode": code, "Status": status, **more}
        with self.nova_poshta({"getStatusDocuments": [reply]}):
            picking.action_novaposhta_track()

    def test_the_way_of_a_parcel(self):
        picking = self.shipped()
        self.track(picking, "5", "Відправлення прямує до м. Львів")
        self.assertEqual((picking.novaposhta_state, picking.novaposhta_status), ("in_transit", "Відправлення прямує до м. Львів"))
        self.assertEqual(self.calls[0][1]["Documents"], [{"DocumentNumber": "20451111111111", "Phone": "0441112233"}])
        self.track(picking, "7", DatePayedKeeping="2027-01-03 00:00:00")
        arrived = picking.novaposhta_arrived_at
        self.assertTrue(arrived)
        self.assertEqual((picking.novaposhta_state, str(picking.novaposhta_free_until)), ("arrived", "2027-01-03"))
        self.track(picking, "7", DatePayedKeeping="2027-01-03 00:00:00")
        self.assertEqual(picking.novaposhta_arrived_at, arrived)
        self.track(picking, "9")
        self.assertEqual(picking.novaposhta_state, "received")

    def test_a_code_nobody_knows_changes_the_words_only(self):
        picking = self.shipped()
        self.track(picking, "777", "Новий статус")
        self.assertEqual((picking.novaposhta_state, picking.novaposhta_status), ("created", "Новий статус"))

    def test_the_schedule_asks_about_parcels_still_on_the_way(self):
        done, moving = self.shipped(), self.shipped({"getDocumentList": []})
        moving.carrier_tracking_ref = "20452222222222"
        done.novaposhta_state = "received"
        reply = {"Number": "20452222222222", "StatusCode": "8", "Status": "Прибув у поштомат"}
        with self.enter_registry_test_mode(), self.nova_poshta({"getStatusDocuments": [reply]}):
            self.env.ref("delivery_novaposhta.cron_novaposhta_track").method_direct_trigger()
        self.env.invalidate_all()
        self.assertEqual([d["DocumentNumber"] for d in self.calls[0][1]["Documents"]], ["20452222222222"])
        self.assertEqual(moving.novaposhta_state, "arrived")

    def test_a_method_without_its_key_does_not_stop_the_others(self):
        moving, broken = self.shipped(), self.shipped()  # the newest is asked about first
        broken.carrier_id = self.carrier.copy({"novaposhta_api_key": False})
        logger = "odoo.addons.delivery_novaposhta.models.stock_picking"
        arrived = {"getStatusDocuments": [{"Number": moving.carrier_tracking_ref, "StatusCode": "7", "Status": "Прибув"}]}
        with self.nova_poshta(arrived), self.assertLogs(logger, "WARNING"), self.enter_registry_test_mode():
            self.env.ref("delivery_novaposhta.cron_novaposhta_track").method_direct_trigger()
        self.env.invalidate_all()
        self.assertEqual((broken.novaposhta_state, moving.novaposhta_state), ("created", "arrived"))

    def test_silence_of_nova_poshta_leaves_everything_for_the_next_run(self):
        picking = self.shipped()

        def silent(_properties):
            raise NovaPoshtaError("Nova Poshta does not answer.")

        logger = "odoo.addons.delivery_novaposhta.models.stock_picking"
        with self.nova_poshta({"getStatusDocuments": silent}), self.assertLogs(logger, "WARNING"):
            self.env["stock.picking"]._cron_novaposhta_track()
        self.assertEqual((picking.novaposhta_state, picking.novaposhta_checked_at), ("created", False))
