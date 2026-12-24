import uuid
from unittest.mock import patch

from lxml import etree

from odoo.exceptions import ConcurrencyError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import AssistantCase


@tagged("post_install", "-at_install")
class TestOrder(AssistantCase):
    LAST_TENTS = {"sku": "TENT-2", "quantity": 5, "price": "4200"}

    def test_a_confirmed_proposal_becomes_one_draft(self):
        conversation = self.sync()
        proposal = self.proposal(conversation)
        first = self.hub_env["sale.order"].hub_create_quotation(proposal)
        self.assertEqual(self.hub_env["sale.order"].hub_create_quotation(proposal), first)
        order = self.env["sale.order"].search([("assistant_proposal_ref", "=", proposal["id"])])
        self.assertEqual((first["order"], first["total"], order.state), (order.name, "5900.00", "draft"))
        self.assertEqual((order.assistant_review, order.assistant_conversation_id), ("to_review", conversation))
        self.assertEqual((order.partner_id.name, order.partner_id.phone_sanitized), ("Олена Коваленко", "+380670000001"))
        self.assertEqual((order.novaposhta_branch_id, order.novaposhta_city_id), (self.branch, self.lviv))
        self.assertEqual((order.novaposhta_last_name, order.novaposhta_cash_on_delivery), ("Коваленко", True))
        self.assertEqual(order.novaposhta_phone, "+380670000001")
        self.assertEqual(order.order_line.mapped("product_uom_qty"), [1.0, 2.0])
        self.assertFalse(order.assistant_note)

    def test_an_attempt_that_could_not_see_the_first_one_is_begun_again_and_not_refused(self):
        proposal = self.proposal()
        self.hub_env["sale.order"].hub_create_quotation(proposal)
        sees_nothing = patch.object(self.registry["sale.order"], "search", lambda orders, *args, **more: orders.browse())
        with sees_nothing, mute_logger("odoo.sql_db"), self.assertRaises(ConcurrencyError), self.env.cr.savepoint():
            self.hub_env["sale.order"].hub_create_quotation(proposal)

    def test_the_caller_cannot_slip_values_into_an_order_through_the_context(self):
        orders = self.hub_env["sale.order"].with_context(default_state="sale", default_note="x")
        order = self.env["sale.order"].search([("name", "=", orders.hub_create_quotation(self.proposal())["order"])])
        self.assertEqual((order.state, order.note), ("draft", self.env["sale.order"].new({"company_id": order.company_id.id}).note))

    def test_an_order_that_got_here_before_its_chat_still_belongs_to_it(self):
        ref = str(uuid.uuid4())
        reply = self.hub_env["sale.order"].hub_create_quotation({**self.proposal(), "conversation": ref})
        order = self.env["sale.order"].search([("name", "=", reply["order"])])
        self.assertFalse(order.assistant_conversation_id)
        order.with_user(self.operator).action_assistant_approve()
        self.assertEqual(self.events("order_approved").payload["conversation"], ref)
        self.assertEqual(self.sync(id=ref).order_ids, order)

    def test_nobody_confirms_a_draft_of_the_assistant_past_the_check(self):
        order = self.quotation(self.sync())
        with self.assertRaisesRegex(UserError, "drafted by the assistant"):
            order.action_confirm()
        order.with_user(self.operator).action_assistant_approve()
        self.assertEqual((order.state, order.assistant_review, order.user_id), ("sale", "approved", self.operator))
        self.assertEqual(self.events("order_approved").payload["order"], order.name)
        with self.assertRaisesRegex(UserError, "does not wait for a check"):
            order.with_user(self.operator).action_assistant_approve()

    def test_the_button_that_would_only_refuse_is_hidden(self):
        form = etree.fromstring(self.env["sale.order"].with_user(self.operator).get_view(view_type="form")["arch"])
        hidden_when = [button.get("invisible") for button in form.iterfind(".//button[@name='action_confirm']")]
        self.assertEqual(len(hidden_when), 2)
        for condition in hidden_when:
            self.assertTrue(condition.endswith(" or (assistant_review == 'to_review')"), condition)

    def test_a_cancelled_draft_is_reported(self):
        order = self.quotation(self.sync())
        order._action_cancel()
        self.assertEqual((order.assistant_review, self.events("order_declined").payload["proposal"]), ("declined", order.assistant_proposal_ref))

    def test_an_order_of_a_person_is_left_alone(self):
        order = self.order()
        order.action_confirm()
        self.assertEqual(order.state, "sale")
        self.assertFalse(self.events())

    def test_a_known_customer_keeps_the_name_on_the_card(self):
        known = self.env["res.partner"].create({"name": "Коваленко О. П.", "phone": "(067) 000-00-01", "country_id": self.env.ref("base.ua").id})
        order = self.quotation()
        self.assertEqual((order.partner_id, known.name), (known, "Коваленко О. П."))

    def test_the_person_who_checks_sees_what_changed_since(self):
        line = {"sku": "TENT-2", "quantity": 1, "price": "4200"}
        order = self.quotation(lines=[line, {"sku": "STOVE-1", "quantity": 1, "price": "850"}, {"sku": "STOVE-1", "quantity": 2, "price": "850"}])
        self.assertEqual(order.assistant_note, "Пальник: 2 in stock, 3 ordered".replace("Пальник", self.stove.display_name))
        self.tent.list_price = 4500
        order.invalidate_recordset()
        self.assertEqual(order.order_line[0].price_unit, 4200)
        self.assertRegex(order.assistant_note, r"was told \D*4\D?200.*the price is now \D*4\D?500")

    def test_the_last_tent_is_not_approved_twice_without_a_word(self):
        first, second = self.quotation(lines=[self.LAST_TENTS]), self.quotation(lines=[self.LAST_TENTS])
        self.assertFalse(first.assistant_note or second.assistant_note)
        first.with_user(self.operator).action_assistant_approve()
        order = second.with_user(self.operator)
        self.assertEqual(order.action_assistant_approve()["tag"], "display_notification")
        self.assertEqual((order.state, order.assistant_review), ("draft", "to_review"))
        order.invalidate_recordset()
        self.assertIn("0 in stock, 5 ordered", order.assistant_note)
        self.approve(second)  # the person has read it and wants it all the same
        self.assertEqual((order.state, order.assistant_note), ("sale", False))

    def test_a_tax_on_top_of_the_price_does_not_go_unnoticed(self):
        self.env.company.account_price_include = "tax_excluded"
        self.tent.taxes_id = self.env["account.tax"].create({"name": "ПДВ 20%", "amount": 20, "type_tax_use": "sale"})
        order = self.quotation(lines=[{"sku": "TENT-2", "quantity": 1, "price": "4200"}])
        self.assertRegex(order.assistant_note, r"confirmed \D*4\D?200.*with taxes it is \D*5\D?040")
        self.env.company.account_price_include = "tax_included"
        self.assertFalse(self.quotation(lines=[{"sku": "TENT-2", "quantity": 1, "price": "4200"}]).assistant_note)

    def test_what_cannot_be_ordered_is_refused_and_leaves_nothing_behind(self):
        before = self.env["sale.order"].search_count([])
        customer = self.proposal()["customer"]
        for changes, message in (
            ({"lines": [{"sku": "NO-SUCH", "quantity": 1, "price": "1"}]}, "no product with the code NO-SUCH"),
            ({"lines": [{"sku": "TENT-2", "quantity": 0, "price": "4200"}]}, r"lines\[0\].quantity"),
            ({"lines": []}, "lines"),
            ({"delivery": {"branch_ref": "closed"}}, "closed or unknown"),
            ({"customer": {**customer, "phone": "123"}}, "is not a phone number"),
            ({"payment": "crypto"}, "payment"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValidationError, message), self.env.cr.savepoint():
                self.quotation(**changes)
        self.assertEqual(self.env["sale.order"].search_count([]), before)

    def test_the_state_of_an_order_needs_its_number_and_its_phone(self):
        order = self.quotation(self.sync())
        ask = self.hub_env["sale.order"].hub_order_status
        self.assertEqual(ask(order.name.lower(), "067 000 00 01")["state"], "checking")
        for number, phone in ((order.name, "0670000002"), ("S99999", "0670000001"), (order.name, "abc")):
            with self.subTest(number=number, phone=phone):
                self.assertIsNone(ask(number, phone))
        order.with_user(self.operator).action_assistant_approve()
        answer = ask(order.name, "0670000001")
        self.assertEqual(answer, {"number": order.name, "state": "packing", "total": "5900.00", "currency": order.currency_id.name, "parcel": None})

    def test_an_order_that_was_collected_in_the_shop_is_not_being_packed(self):
        order = self.quotation()
        order.carrier_id = False
        order.with_user(self.operator).action_assistant_approve()
        for move in order.picking_ids.move_ids:
            move.quantity = move.product_uom_qty
        order.picking_ids.button_validate()
        self.assertEqual(self.hub_env["sale.order"].hub_order_status(order.name, "0670000001")["state"], "handed_over")
