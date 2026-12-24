from odoo import api, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    @api.model
    def _assistant_carrier(self):
        return self.env["delivery.carrier"].search([("delivery_type", "=", "novaposhta")], limit=1)
