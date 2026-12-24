"""A shop with two products, a carrier, an operator and a chat."""


from odoo.tests import new_test_user

from odoo.addons.commerce_hub_link.tests.common import HubCase
from odoo.addons.delivery_novaposhta.tests.common import NovaPoshtaCase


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
