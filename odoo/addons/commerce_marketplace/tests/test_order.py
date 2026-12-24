from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged
from odoo.tools import html2plaintext

from odoo.addons.delivery_novaposhta.tests.common import WAYBILL

from .common import MarketplaceCase


@tagged("post_install", "-at_install")
class TestMarketplaceOrder(MarketplaceCase):
    def bought(self, **changes):
        order = {
            "marketplace": "rozetka",
            "id": "812345678",
            "customer": {"first_name": "Іван", "last_name": "Мельник", "phone": "380670000003"},
            "delivery": {"branch_ref": "lviv-5", "cash_on_delivery": True, "text": "Львів, відділення №5"},
            "lines": [{"external_id": "9001", "name": "Намет 2-місний", "quantity": 1, "price": "4704.00"}],
            "total": "4704.00",
            **changes,
        }
        reply = self.hub_env["sale.order"].hub_import_marketplace_order(order)
        return reply, self.env["sale.order"].search([("name", "=", reply["order"])])

    def test_a_clean_order_is_confirmed_and_reserves_the_goods(self):
        reply, order = self.bought()
        self.assertEqual((reply["state"], reply["created"], order.amount_total), ("sale", True, 4704.0))
        self.assertEqual((order.novaposhta_branch_id, order.novaposhta_cash_on_delivery), (self.branch, True))
        self.assertEqual((order.novaposhta_last_name, order.novaposhta_phone), ("Мельник", "+380670000003"))
        self.assertEqual(self.tent.free_qty, 4)
        self.assertEqual(self.events("marketplace_accepted").payload["id"], "812345678")

    def test_the_same_order_twice_is_one_order(self):
        first, _order = self.bought()
        second, _order = self.bought()
        self.assertEqual(second, {"order": first["order"], "state": "sale", "created": False})

    def test_an_odd_order_is_kept_for_a_person(self):
        strange = {"external_id": "7", "name": "Набір посуду", "quantity": 2, "price": "300"}
        ours = {"external_id": "9001", "name": "Намет", "quantity": 9, "price": "4704"}
        _reply, order = self.bought(
            lines=[strange, ours], total="42936", customer={"phone": "немає"},
            delivery={"text": "Кур'єр, вул. Зелена, 1", "cash_on_delivery": None, "payment": "Частинами"},
        )
        self.assertEqual((order.state, order.partner_id.name), ("draft", "Customer of a marketplace"))
        for problem in ("Unknown product: Набір посуду, 2 pcs", "phone number is missing", "вул. Зелена", "how the customer pays: Частинами",
                        "5 in stock, 9 ordered", "42936.00"):
            with self.subTest(problem=problem):
                self.assertIn(problem, order.marketplace_note)
        self.assertFalse(self.events())

    def test_a_sales_person_finds_the_order_that_waits_and_confirms_it(self):
        seller = new_test_user(self.env, "seller", groups="sales_team.group_sale_salesman")
        _reply, order = self.bought(total="1")
        waiting = [("marketplace", "!=", False), ("state", "in", ("draft", "sent"))]
        self.assertIn(order, self.env["sale.order"].with_user(seller).search(waiting))
        order.with_user(seller).action_confirm()
        self.assertEqual((order.state, len(self.events("marketplace_accepted"))), ("sale", 1))

    def test_one_product_in_two_lines_is_counted_once(self):
        line = {"external_id": "9001", "name": "Намет", "quantity": 3, "price": "4704"}
        _reply, order = self.bought(lines=[line, line], total="28224")
        self.assertIn("5 in stock, 6 ordered", order.marketplace_note)

    def test_nothing_that_a_customer_writes_stops_the_order(self):
        customer = {"first_name": "І" * 200, "last_name": " ", "phone": "0" * 99}
        _reply, order = self.bought(customer=customer, comment="Дзвоніть <після 18>, " + "а" * 5000)
        self.assertEqual((len(order.novaposhta_first_name), order.novaposhta_last_name), (60, ""))
        self.assertIn("Дзвоніть <після 18>, а", html2plaintext(order.note))
        self.assertFalse(self.bought(id="2", comment=" ")[1].note)

    def test_a_product_is_found_by_its_code_when_the_item_is_not_linked(self):
        _reply, order = self.bought(marketplace="prom", lines=[{"external_id": "55", "sku": "TENT-2", "name": "x", "quantity": 1, "price": "4704"}])
        self.assertEqual((order.order_line.product_id, order.state), (self.tent, "sale"))

    def test_the_waybill_goes_to_the_marketplace(self):
        _reply, order = self.bought()
        picking = order.picking_ids
        picking.move_ids.quantity = 1
        with self.nova_poshta(WAYBILL):
            picking.button_validate()
        self.assertEqual(self.events("marketplace_shipped").payload["tracking"], "20451111111111")

    def test_a_cancellation_on_the_marketplace(self):
        _reply, order = self.bought()
        cancel = self.hub_env["sale.order"].hub_cancel_marketplace_order
        for _ in range(2):
            self.assertEqual(cancel("rozetka", "812345678"), {"order": order.name, "state": "cancel"})
        self.assertEqual(self.tent.free_qty, 5)
        self.assertFalse(self.events("marketplace_cancelled"), "the marketplace knows already")

    def test_an_order_cancelled_before_it_came_here_is_no_error(self):
        cancel = self.hub_env["sale.order"].hub_cancel_marketplace_order
        self.assertEqual(cancel("rozetka", "1"), {"order": None, "state": None})

    def test_a_cancellation_after_shipping_is_a_matter_for_a_person(self):
        _reply, order = self.bought()
        order.picking_ids.move_ids.quantity = 1
        with self.nova_poshta(WAYBILL):
            order.picking_ids.button_validate()
        answer = self.hub_env["sale.order"].hub_cancel_marketplace_order("rozetka", "812345678")
        self.assertEqual(answer, {"order": order.name, "state": "sale"})
        self.assertEqual(len(order.activity_ids), 1)

    def test_a_cancellation_in_the_shop_is_told_to_the_marketplace(self):
        _reply, order = self.bought()
        with self.assertRaisesRegex(UserError, "it asks why"):
            order._action_cancel()
        self.assertEqual(order.state, "sale")
        order.marketplace_cancel_reason = "no_stock"
        order._action_cancel()
        self.assertEqual(self.events("marketplace_cancelled").payload["reason"], "no_stock")
