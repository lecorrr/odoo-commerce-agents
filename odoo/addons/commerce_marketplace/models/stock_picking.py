from odoo import models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def send_to_shipper(self):
        """Once the parcel has a waybill, the marketplace gets its number."""
        result = super().send_to_shipper()
        if self.carrier_tracking_ref:
            self.sale_id._tell_marketplace("marketplace_shipped", tracking=self.carrier_tracking_ref)
        return result
