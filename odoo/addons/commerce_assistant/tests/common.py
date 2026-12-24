"""A shop with two products, a carrier, an operator and a chat."""

import uuid

from odoo import fields
from odoo.tests import new_test_user

from odoo.addons.commerce_hub_link.tests.common import HubCase
from odoo.addons.delivery_novaposhta.tests.common import WAYBILL, NovaPoshtaCase


class AssistantCase(HubCase, NovaPoshtaCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operator = new_test_user(cls.env, "operator", name="Ірина", groups="commerce_assistant.group_operator")
        cls.seller = new_test_user(cls.env, "seller", groups="sales_team.group_sale_salesman_all_leads")
        cls.tent.write({"is_storable": True, "description_sale": "Двомісний, 2,4 кг"})
        cls.stove = cls.env["product.product"].create(
            {"name": "Пальник", "default_code": "STOVE-1", "type": "consu", "is_storable": True, "weight": 0.3,
             "list_price": 850, "taxes_id": False}
        )
        cls.stock(cls.tent, 5)
        cls.stock(cls.stove, 2)
        # One delivery method, as in the shop, whatever the database had before.
        cls.env["delivery.carrier"].search([("delivery_type", "=", "novaposhta"), ("id", "!=", cls.carrier.id)]).active = False

    @classmethod
    def stock(cls, product, quantity):
        warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.env["stock.quant"]._update_available_quantity(product, warehouse.lot_stock_id, quantity)
        product.invalidate_recordset()

    # What the hub sends

    @classmethod
    def message(cls, author="customer", text="Добрий день", delivery=None, **more):
        delivery = delivery or ("received" if author == "customer" else "sent")
        return {"id": str(uuid.uuid4()), "author": author, "text": text, "at": cls.utc(), "delivery": delivery, **more}

    def sync(self, conversation=None, messages=(), **about):
        """Report a conversation the way the hub does, and return its record."""
        ref = conversation.hub_ref if conversation else str(uuid.uuid4())
        revision = conversation.revision + 1 if conversation else 1
        payload = {
            "conversation": {
                "id": ref, "channel": "telegram", "customer_name": "Олена", "state": "assistant", "revision": revision, **about,
            },
            "messages": list(messages),
        }
        result = self.env(user=self.hub_user)["assistant.conversation"].hub_sync(payload)
        return self.env["assistant.conversation"].browse(result["id"])

    def waiting(self, conversation=None, reason="complaint", at=None, **about):
        handoff = {"reason": reason, "summary": "Намет прийшов з діркою", "at": at or self.utc()}
        return self.sync(conversation, state="waiting", handoff=handoff, **about)

    def proposal(self, conversation=None, **changes):
        return {
            "id": str(uuid.uuid4()),
            "conversation": conversation.hub_ref if conversation else None,
            "customer": {"first_name": "Олена", "last_name": "Коваленко", "phone": "+380670000001"},
            "delivery": {"branch_ref": "lviv-5"},
            "payment": "cash_on_delivery",
            "lines": [{"sku": "TENT-2", "quantity": 1, "price": "4200.00"}, {"sku": "STOVE-1", "quantity": 2, "price": "850.00"}],
            **changes,
        }

    def quotation(self, conversation=None, **changes):
        reply = self.hub_env["sale.order"].hub_create_quotation(self.proposal(conversation, **changes))
        return self.env["sale.order"].search([("name", "=", reply["order"])])

    def approve(self, order):
        """Press the button as the open form does: it sends the note that the person has read."""
        order = order.with_user(self.operator)
        order.with_context(assistant_note_seen=order.assistant_note).action_assistant_approve()

    def ship(self, order):
        """Approve an order and hand the parcel over, with a waybill from the scripted Nova Poshta."""
        self.approve(order)
        picking = order.picking_ids
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
        with self.nova_poshta(WAYBILL):
            picking.button_validate()
        return picking

    def days_ago(self, days):
        return fields.Datetime.subtract(fields.Datetime.now(), days=days)
