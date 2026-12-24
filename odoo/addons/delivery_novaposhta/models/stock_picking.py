import secrets

from odoo import fields, models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    novaposhta_ref = fields.Char(string="Waybill ID", readonly=True, copy=False)
    # After a restore from a backup Odoo gives the same numbers to other deliveries.
    novaposhta_token = fields.Char(string="Mark on the waybill", readonly=True, copy=False, default=lambda self: secrets.token_hex(4))
    novaposhta_state = fields.Selection(
        [
            ("created", "Waybill created"),
            ("in_transit", "On the way"),
            ("arrived", "At the branch"),
            ("received", "Received"),
            ("refused", "Refused or not collected"),
            ("cancelled", "Waybill deleted"),
        ],
        string="Parcel", readonly=True, copy=False, tracking=True, index="btree_not_null",
    )
    novaposhta_status = fields.Char(string="In Nova Poshta's words", readonly=True, copy=False)

    def _novaposhta_mark(self):
        """What the waybill of this delivery and of no other one carries."""
        return f"{self.name} {self.novaposhta_token}"

    def _novaposhta_value(self):
        """What the goods in this parcel cost in the order, in hryvnias. An order may leave in several."""
        value = 0
        for move in self.move_ids.filtered(lambda move: move.state != "cancel" and move.sale_line_id.product_uom_qty):
            line = move.sale_line_id
            pieces = move.uom_id._compute_quantity(move.quantity, line.product_uom_id)
            value += line.price_total * pieces / line.product_uom_qty
        return value

    def _novaposhta_to_collect(self, payer):
        """What the customer pays at the branch for this parcel.

        The first parcel of an order brings what is no goods as well, such as a service. The price of
        the delivery is left out when the customer pays it to Nova Poshta.
        """
        order = self.sale_id
        if (order.picking_ids - self).filtered("novaposhta_ref"):
            return self._novaposhta_value()
        others = (order.order_line - order._novaposhta_goods_lines()).filtered(lambda line: not (line.is_delivery and payer == "Recipient"))
        return self._novaposhta_value() + sum(others.mapped("price_total"))
