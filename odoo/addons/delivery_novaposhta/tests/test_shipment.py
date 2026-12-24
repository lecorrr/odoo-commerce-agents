from unittest.mock import Mock, patch

import requests
from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.modules.neutralize import neutralize_database
from odoo.tests import new_test_user, tagged

from odoo.addons.delivery_novaposhta.client import NovaPoshtaClient, NovaPoshtaError

from .common import WAYBILL, NovaPoshtaCase

POST = "odoo.addons.delivery_novaposhta.client.requests.post"


class TestClient(NovaPoshtaCase):
    def ask(self, **reply):
        with patch(POST, **reply) as post:
            result = NovaPoshtaClient(self.env, "", "test-key").call("Address", "getCities", Page="1")
        return result, post

    def test_the_request_has_the_form_of_the_documentation(self):
        result, post = self.ask(return_value=Mock(json=lambda: {"success": True, "data": [{"Ref": "x"}]}))
        self.assertEqual(result, [{"Ref": "x"}])
        self.assertEqual(post.call_args.args, ("https://api.novaposhta.ua/v2.0/json/",))
        self.assertEqual(
            post.call_args.kwargs["json"],
            {"apiKey": "test-key", "modelName": "Address", "calledMethod": "getCities", "methodProperties": {"Page": "1"}},
        )

    def test_a_refusal_arrives_with_status_200(self):
        with self.assertRaisesRegex(NovaPoshtaError, "API key expired"):
            self.ask(return_value=Mock(json=lambda: {"success": False, "data": [], "errors": ["API key expired"]}))

    def test_silence_and_nonsense_become_one_message(self):
        broken = Mock(json=Mock(side_effect=ValueError))
        for reply in ({"side_effect": requests.ReadTimeout()}, {"return_value": broken}):
            with self.subTest(reply=reply), self.assertRaisesRegex(NovaPoshtaError, "does not answer"):
                with self.assertLogs("odoo.addons.delivery_novaposhta.client", "WARNING"):
                    self.ask(**reply)


@tagged("post_install", "-at_install")
class TestShipment(NovaPoshtaCase):
    PRICE = {
        "getDocumentPrice": [{"Cost": 95, "AssessedCost": 4200}],
        "getDocumentDeliveryDate": [{"DeliveryDate": {"date": "2026-12-27 00:00:00.000000", "timezone": "Europe/Kiev"}}],
    }

    def test_the_price_of_a_delivery(self):
        order = self.order()
        with self.nova_poshta(self.PRICE):
            rate = self.carrier.rate_shipment(order)
        self.assertEqual((rate["success"], rate["price"], rate["arrives_on"]), (True, 95.0, "2026-12-27"))
        asked = self.called("getDocumentPrice")[0]
        self.assertEqual(
            (asked["CitySender"], asked["CityRecipient"], asked["Weight"], asked["Cost"], asked["ServiceType"]),
            ("city-kyiv", "city-lviv", "2.40", "4200", "WarehouseWarehouse"),
        )

    def test_a_locker_is_another_service(self):
        with self.nova_poshta(self.PRICE):
            self.carrier.rate_shipment(self.order(novaposhta_branch_id=self.locker.id))
        self.assertEqual(self.called("getDocumentPrice")[0]["ServiceType"], "WarehousePostomat")

    def test_no_city_and_a_heavy_parcel_are_explained_without_asking_nova_poshta(self):
        heavy = self.order(novaposhta_branch_id=self.locker.id)
        heavy.order_line.product_uom_qty = 10
        with self.nova_poshta({}):
            rate = self.carrier.rate_shipment(self.order(novaposhta_city_id=False, novaposhta_branch_id=False))
            self.assertIn("Choose the recipient's city", rate["error_message"])
            self.assertIn("takes parcels up to 20 kg, and this one weighs 24 kg", self.carrier.rate_shipment(heavy)["error_message"])

    def test_validating_the_delivery_creates_the_waybill(self):
        picking = self.shipped(novaposhta_cash_on_delivery=True)
        self.assertEqual((picking.carrier_tracking_ref, picking.novaposhta_ref), ("20451111111111", "waybill-1"))
        self.assertEqual((picking.novaposhta_state, picking.carrier_price), ("created", 95.0))
        self.assertIn("20451111111111", picking.carrier_tracking_url)
        recipient, waybill = self.called("save")
        self.assertEqual((recipient["LastName"], recipient["Phone"]), ("Коваленко", "380670000001"))
        self.assertEqual(
            (waybill["Recipient"], waybill["ContactRecipient"], waybill["RecipientAddress"], waybill["SendersPhone"]),
            ("recipient", "recipient-contact", "lviv-5", "380441112233"),
        )
        self.assertEqual((waybill["AfterpaymentOnGoodsCost"], waybill["Cost"]), ("4200", "4200"))
        self.assertRegex(waybill["InfoRegClientBarcodes"], f"^{picking.name} [0-9a-f]{{8}}$")

    def test_a_paid_order_asks_for_no_money_at_the_branch(self):
        self.shipped()
        self.assertNotIn("AfterpaymentOnGoodsCost", self.called("save")[1])

    def test_each_parcel_of_an_order_asks_for_the_money_of_its_own_goods(self):
        service = self.env["product.product"].create({"name": "Перевірка", "type": "service", "list_price": 150, "taxes_id": False})
        order = self.order(
            novaposhta_cash_on_delivery=True,
            order_line=[(0, 0, {"product_id": self.tent.id, "product_uom_qty": 3}), (0, 0, {"product_id": service.id, "product_uom_qty": 1})],
        )
        order.action_confirm()
        first = order.picking_ids
        first.move_ids.quantity = 2
        with self.nova_poshta(WAYBILL):
            self.env["stock.backorder.confirmation"].with_context(button_validate_picking_ids=first.ids).create(
                {"pick_ids": [(4, first.id)]}
            ).process()
        asked = [(waybill["AfterpaymentOnGoodsCost"], waybill["Cost"]) for waybill in self.called("save")[1:]]
        self.assertEqual(asked, [("8550", "8400")], "two tents and the service")
        second = order.picking_ids - first
        second.move_ids.quantity = 1
        with self.nova_poshta(WAYBILL):
            second.button_validate()
        asked = [(waybill["AfterpaymentOnGoodsCost"], waybill["Cost"]) for waybill in self.called("save")[1:]]
        self.assertEqual(asked, [("4200", "4200")], "the third tent")

    def test_nobody_pays_for_the_delivery_twice(self):
        delivery = self.env.ref("delivery_novaposhta.product_delivery_novaposhta")
        lines = [(0, 0, {"product_id": self.tent.id, "product_uom_qty": 1}), (0, 0, {"product_id": delivery.id, "price_unit": 95, "is_delivery": True})]
        for payer, sum_to_pay in (("Recipient", "4200"), ("Sender", "4295")):
            with self.subTest(payer=payer):
                self.carrier.novaposhta_payer = payer
                self.shipped(novaposhta_cash_on_delivery=True, order_line=lines)
                self.assertEqual(self.called("save")[1]["AfterpaymentOnGoodsCost"], sum_to_pay)

    def test_the_parcel_goes_to_the_phone_given_for_the_order(self):
        self.shipped(novaposhta_phone="+380500000009")
        recipient, waybill = self.called("save")
        self.assertEqual((recipient["Phone"], waybill["RecipientsPhone"]), ("380500000009", "380500000009"))

    def test_the_shop_pays_for_large_orders(self):
        self.shipped()
        self.assertEqual(self.called("save")[1]["PayerType"], "Recipient")
        self.carrier.write({"free_over": True, "amount": 3000})
        self.shipped()
        self.assertEqual(self.called("save")[1]["PayerType"], "Sender")

    def test_a_waybill_left_by_a_request_that_timed_out_is_found_again(self):
        order = self.order()
        order.action_confirm()
        picking = order.picking_ids
        left = {"Ref": "waybill-0", "IntDocNumber": "20450000000000", "CostOnSite": "95", "InfoRegClientBarcodes": picking._novaposhta_mark()}
        # The number alone says nothing: after a restore from a backup it is given out again.
        same_number = {**left, "Ref": "other", "InfoRegClientBarcodes": f"{picking.name} 00000000"}
        picking.move_ids.quantity = 1
        with self.nova_poshta({"getDocumentList": [same_number, left]}):
            picking.button_validate()
        self.assertEqual((picking.carrier_tracking_ref, picking.novaposhta_ref), ("20450000000000", "waybill-0"))
        self.assertFalse(self.called("save"))

    def test_a_waybill_is_looked_for_since_the_day_of_the_delivery(self):
        order = self.order()
        order.action_confirm()
        picking = order.picking_ids
        for made, asked_from in (("2026-12-20 23:30:00", "21.12.2026"), ("2026-10-01 08:00:00", "24.11.2026")):
            self.env.cr.execute("UPDATE stock_picking SET create_date = %s WHERE id = %s", (made, picking.id))
            picking.invalidate_recordset(["create_date"])
            with self.subTest(made=made), freeze_time("2026-12-24 10:00:00"), self.nova_poshta({"getDocumentList": []}):
                self.carrier.with_context(tz="Europe/Kyiv")._novaposhta_find(self.carrier._novaposhta_client(), picking)
            asked = self.called("getDocumentList")[0]
            self.assertEqual((asked["DateTimeFrom"], asked["DateTimeTo"]), (asked_from, "24.12.2026"))

    def test_what_is_missing_is_named_before_anything_is_sent(self):
        order = self.order(novaposhta_last_name=False)
        order.partner_id.phone = False
        order.action_confirm()
        with self.nova_poshta({}), self.assertRaisesRegex(UserError, "first and last name, the recipient's phone"):
            self.carrier.novaposhta_send_shipping(order.picking_ids)

    def test_deleting_the_waybill(self):
        picking = self.shipped()
        with self.nova_poshta({"delete": [{"Ref": "waybill-1"}]}):
            picking.cancel_shipment()
        self.assertEqual(self.calls, [("delete", {"DocumentRefs": "waybill-1"})])
        self.assertFalse(picking.novaposhta_ref or picking.carrier_tracking_ref or picking.novaposhta_state)

    def test_a_branch_belongs_to_the_city_of_the_order(self):
        with self.assertRaisesRegex(ValidationError, "is in another city"):
            self.order(novaposhta_city_id=self.kyiv.id)

    def test_the_sender_comes_from_the_account(self):
        answers = {
            "getCounterparties": [{"Ref": "new-sender", "Description": "ТОВ «Небокрай»"}],
            "getCounterpartyContactPersons": [{"Ref": "new-contact", "Phones": "380441112233"}],
        }
        with self.nova_poshta(answers):
            self.carrier.action_novaposhta_load_sender()
        self.assertEqual(self.carrier.novaposhta_sender_ref, "new-sender")
        with self.nova_poshta({"getCounterparties": []}), self.assertRaisesRegex(UserError, "has no sender"):
            self.carrier.action_novaposhta_load_sender()
        storekeeper = new_test_user(self.env, "storekeeper", groups="base.group_user")
        with self.nova_poshta({}), self.assertRaises(AccessError):
            self.carrier.with_user(storekeeper).action_novaposhta_load_sender()

    def test_the_answers_of_the_script_match_the_documented_fields(self):
        self.assertEqual(set(WAYBILL), {"getDocumentList", "save"})

    def test_a_copy_of_the_shop_has_no_key(self):
        """`odoo neutralize`, or the copy would order parcels in the shop's own account."""
        self.env.flush_all()
        neutralize_database(self.env.cr)
        self.env.invalidate_all()
        self.assertFalse(self.carrier.novaposhta_api_key)
        self.assertFalse(self.carrier.active)
