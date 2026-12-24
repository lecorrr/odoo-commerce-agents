from odoo.addons.commerce_hub_link.tests.common import HubCase
from odoo.addons.delivery_novaposhta.tests.common import NovaPoshtaCase


class MarketplaceCase(HubCase, NovaPoshtaCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tent.is_storable = True
        cls.stock(5)
        cls.listing = cls.env["marketplace.listing"].create(
            {"marketplace": "rozetka", "product_id": cls.tent.id, "external_id": "9001", "markup": 12, "reserve": 1}
        )

    @classmethod
    def stock(cls, quantity):
        warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.env["stock.quant"]._update_available_quantity(cls.tent, warehouse.lot_stock_id, quantity)
        cls.tent.invalidate_recordset()
