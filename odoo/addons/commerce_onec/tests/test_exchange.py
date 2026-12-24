from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.commerce_hub_link.tests.common import HubCase


@tagged("post_install", "-at_install")
class TestExchange(HubCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tent = cls.env["product.product"].create(
            {"name": "Намет «Край»", "default_code": "TENT-2", "type": "consu", "is_storable": True, "list_price": 4200, "taxes_id": False}
        )
        cls.customer = cls.env["res.partner"].create({"name": "Олена Коваленко", "phone": "+380670000001"})

    def products(self, *rows):
        return self.hub_env["onec.import"].hub_import_products("session-1", list(rows))

    def offers(self, *rows):
        result = self.hub_env["onec.import"].hub_import_offers("session-1", list(rows))
        self.env.invalidate_all()
        return result

    def link(self):
        self.products({"ref": "1c-tent", "sku": "TENT-2", "name": "Намет KRAY-2 зел."})

    def sell(self, quantity=1, ship=False):
        order = self.env["sale.order"].create(
            {"partner_id": self.customer.id, "order_line": [(0, 0, {"product_id": self.tent.id, "product_uom_qty": quantity})]}
        )
        order.action_confirm()
        if ship:
            order.picking_ids.move_ids.quantity = quantity
            order.picking_ids.button_validate()
        return order

    def waiting(self):
        """Orders of this test that 1C gets now."""
        documents = self.hub_env["sale.order"].hub_onec_orders(limit=500)
        return [d for d in documents if d["customer"]["id"] == self.customer.id]

    def taken(self, *orders):
        return self.hub_env["sale.order"].hub_onec_orders_taken("session-1", [order.id for order in orders])

    def exchange_orders(self, *orders):
        self.waiting()
        return self.taken(*orders)

    def test_a_product_of_the_shop_meets_its_twin_in_1c_and_keeps_its_name(self):
        result = self.products({"ref": "1c-tent", "sku": "TENT-2", "name": "Намет KRAY-2 зел."})
        self.assertEqual((result["created"], result["changed"], result["problems"]), (0, 1, []))
        self.assertEqual((self.tent.onec_ref, self.tent.name), ("1c-tent", "Намет «Край»"))
        self.assertEqual(self.products({"ref": "1c-tent", "sku": "TENT-2", "name": "Інше"})["changed"], 0)

    def test_a_new_product_waits_for_its_texts_before_it_is_sold(self):
        result = self.products({"ref": "1c-lamp", "sku": "LAMP-1", "name": "Ліхтар", "category": "Світло"})
        lamp = self.env["product.product"].search([("onec_ref", "=", "1c-lamp")])
        self.assertEqual((result["created"], lamp.name, lamp.categ_id.name, lamp.sale_ok), (1, "Ліхтар", "Світло", False))

    def test_a_code_changed_in_1c_follows_the_product(self):
        self.link()
        self.products({"ref": "1c-tent", "sku": "TENT-2-NEW", "name": "Намет"})
        self.assertEqual(self.tent.default_code, "TENT-2-NEW")

    def test_a_product_deleted_in_1c_leaves_the_shop_and_may_come_back(self):
        self.link()
        for deleted in (True, False):
            self.products({"ref": "1c-tent", "sku": "TENT-2", "name": "Намет", "deleted": deleted})
            self.assertEqual(self.tent.active, not deleted)

    def test_what_people_archive_or_bring_back_stays_until_1c_changes_its_mind(self):
        self.link()
        row = {"ref": "1c-tent", "sku": "TENT-2", "name": "Намет"}
        self.tent.active = False
        self.assertEqual((self.products(row)["changed"], self.tent.active), (0, False))
        self.products({**row, "deleted": True})
        self.tent.active = True
        self.assertEqual((self.products({**row, "deleted": True})["changed"], self.tent.active), (0, True))

    def test_bad_rows_are_named_and_the_others_go_through(self):
        self.link()
        result = self.products(
            {"ref": "1c-a", "sku": "", "name": "Без артикула"},
            {"ref": "1c-b", "sku": "TENT-2", "name": "Двійник"},
            {"ref": "1c-c", "sku": "ROPE-1", "name": "Мотузка"},
        )
        self.assertEqual((result["received"], result["created"], len(result["problems"])), (3, 1, 2))
        self.assertIn("Без артикула", result["problems"][0])
        log = self.env["onec.import"].search([], limit=1)
        self.assertIn("belongs to two products", log.problems)

    def test_a_row_that_cannot_be_read_or_stored_does_not_stop_the_others(self):
        self.link()
        rope = {"ref": "1c-rope", "sku": "ROPE-1", "name": "Мотузка", "description": "довга " * 2000}
        with mute_logger("odoo.sql_db"):
            result = self.products({"ref": "x" * 81, "sku": "A", "name": "Довгий код"}, {"ref": "1c-new", "sku": "NEW-1"}, rope)
        self.assertEqual((result["created"], len(result["problems"])), (1, 2))
        self.assertRegex(result["problems"][0], "Довгий код: .*ref must be a text of 1 to 80 characters")
        self.assertRegex(result["problems"][1], "NEW-1: .*name must be a text")
        result = self.offers({"ref": "1c-tent", "price": "багато"}, {"ref": "1c-rope", "price": "120", "quantity": 4})
        self.assertEqual((result["changed"], len(result["problems"])), (1, 1))
        self.assertRegex(result["problems"][0], "1c-tent: .*price must be a number")

    def test_price_and_stock(self):
        self.link()
        result = self.offers({"ref": "1c-tent", "price": "4350.00", "quantity": 7}, {"ref": "1c-none", "price": "1", "quantity": 1})
        self.assertEqual((self.tent.lst_price, self.tent.qty_available), (4350, 7))
        self.assertEqual((result["changed"], len(result["problems"])), (1, 1))
        self.assertEqual(self.offers({"ref": "1c-tent", "price": "4350.00", "quantity": 7})["changed"], 0)

    def test_the_stock_becomes_what_1c_says_up_down_and_zero(self):
        self.link()
        for told, expected in ((7, 7), (5, 5), (6, 6), (0, 0), (3, 3), (-2, 0)):
            with self.subTest(told=told):
                self.offers({"ref": "1c-tent", "quantity": told})
                self.assertEqual(self.tent.qty_available, expected)
        self.assertEqual(len(self.env["stock.quant"].search([("product_id", "=", self.tent.id), ("location_id.usage", "=", "internal")])), 1)

    def test_goods_on_the_shelves_of_the_warehouse_count_too(self):
        self.link()
        stock = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1).lot_stock_id
        shelves = self.env["stock.location"].create([{"name": name, "location_id": stock.id} for name in ("A", "B")])
        for shelf in shelves:
            self.env["stock.quant"]._update_available_quantity(self.tent, shelf, 3)
        for told in (6, 9, 7, 4, 0, 5):
            with self.subTest(told=told):
                self.offers({"ref": "1c-tent", "quantity": told})
                self.assertEqual(self.tent.qty_available, told)
                quants = self.env["stock.quant"].search([("product_id", "=", self.tent.id), ("location_id", "child_of", stock.id)])
                self.assertGreaterEqual(min(quants.mapped("quantity")), 0)

    def test_what_is_free_to_sell_is_the_same_here_and_in_1c_at_every_step_of_an_order(self):
        """1C sends what is free. It takes the order when it hears of it, and not when it is shipped."""
        self.link()
        steps = [("before the order", 5, 5), ("sold, 1C has not heard", 5, 4), ("1C has taken it", 4, 4), ("shipped", 4, 4)]
        order = self.env["sale.order"]
        for step, told, free in steps:
            if step.startswith("sold"):
                order = self.sell()
            elif step.startswith("1C"):
                self.exchange_orders(order)
            elif step == "shipped":
                order.picking_ids.move_ids.quantity = 1
                order.picking_ids.button_validate()
            for _ in range(2):
                self.offers({"ref": "1c-tent", "quantity": told})
            with self.subTest(step=step):
                self.assertEqual(self.tent.free_qty, free)

    def test_a_shipped_order_does_not_come_back_to_the_shelf(self):
        self.link()
        self.offers({"ref": "1c-tent", "quantity": 5})
        order = self.sell(ship=True)
        self.assertEqual(self.tent.qty_available, 4)
        self.offers({"ref": "1c-tent", "quantity": 5})
        self.assertEqual(self.tent.qty_available, 4, "1C has not heard of the order, so its 5 is really 4")
        self.exchange_orders(order)
        self.offers({"ref": "1c-tent", "quantity": 4})
        self.assertEqual(self.tent.qty_available, 4)

    def test_orders_go_to_1c_until_it_confirms_them(self):
        self.link()
        self.offers({"ref": "1c-tent", "quantity": 5})
        order = self.sell(quantity=2)
        order.date_order = "2026-12-23 22:30:00"
        document = self.waiting()[0]
        self.assertEqual((document["number"], document["total"], document["cancelled"]), (order.name, "8400.00", False))
        self.assertEqual((document["date"], document["time"]), ("2026-12-24", "00:30:00"))
        self.assertEqual(
            document["lines"], [{"ref": "1c-tent", "sku": "TENT-2", "name": "Намет «Край»", "quantity": 2.0, "price": "4200.00", "total": "8400.00"}]
        )
        self.assertEqual(len(self.waiting()), 1, "asking is not confirming")
        self.assertEqual(self.taken(order), 1)
        self.assertEqual(self.waiting(), [])

    def test_an_order_that_people_change_goes_to_1c_again(self):
        self.link()
        order = self.sell()
        line = order.order_line
        for change in (
            lambda: line.write({"product_uom_qty": 3}),
            lambda: line.write({"price_unit": 4000}),
            lambda: order.write({"order_line": [(0, 0, {"product_id": self.tent.id, "product_uom_qty": 1})]}),
            lambda: order.write({"partner_id": self.customer.create({"name": "Петро"}).id}),
        ):
            self.hub_env["sale.order"].hub_onec_orders(limit=500)
            change()
            self.assertEqual(self.taken(order), 0, "it changed after 1C had read it")
            self.hub_env["sale.order"].hub_onec_orders(limit=500)
            self.assertEqual(self.taken(order), 1)
            self.assertTrue(order.onec_sent_at)
            change()
            self.assertFalse(order.onec_sent_at, "it changed after 1C had taken it")

    def test_1c_hears_of_a_cancellation_only_if_it_knew_the_order(self):
        known, unknown = self.sell(), self.sell()
        self.exchange_orders(known)
        (known | unknown)._action_cancel()
        self.assertEqual([(d["id"], d["cancelled"]) for d in self.waiting()], [(known.id, True)])
