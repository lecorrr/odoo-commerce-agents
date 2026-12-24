from odoo import api, fields, models

from odoo.addons.commerce_hub_link.access import Payload, hub_method


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # Empty means that 1C has not confirmed this order yet, or that it changed since.
    onec_sent_at = fields.Datetime(string="Taken by 1C", readonly=True, copy=False, index=True)
    # 1C was given the order as it is now. Between this and its «success» somebody may change it.
    onec_given = fields.Boolean(string="Given to 1C", readonly=True, copy=False)
    onec_known = fields.Boolean(string="1C has seen it", readonly=True, copy=False)

    def write(self, vals):
        if vals.keys() & {"partner_id", "client_order_ref"} or vals.get("state") in ("sale", "cancel"):
            vals = {**vals, "onec_sent_at": False, "onec_given": False}
        return super().write(vals)

    def _onec_changed(self):
        """What 1C has is out of date, so the order goes there again."""
        self.filtered(lambda order: order.onec_sent_at or order.onec_given).write({"onec_sent_at": False, "onec_given": False})

    @api.model
    @hub_method
    def hub_onec_orders(self, limit=200):
        """Orders that 1C has not taken yet, oldest first. A draft is not an order."""
        size = int(Payload(self.env, {"limit": limit}).number("limit", 1, 500))
        orders = self.search(
            [("onec_sent_at", "=", False), "|", ("state", "=", "sale"), "&", ("state", "=", "cancel"), ("onec_known", "=", True)],
            order="id", limit=size,
        )
        orders.onec_given = True
        return [order._onec_document() for order in orders]

    def _onec_document(self):
        self.ensure_one()
        placed = fields.Datetime.context_timestamp(self.with_context(tz="Europe/Kyiv"), self.date_order)
        return {
            "id": self.id,
            "number": self.name,
            "date": placed.strftime("%Y-%m-%d"),
            "time": placed.strftime("%H:%M:%S"),
            "currency": self.currency_id.name,
            "total": f"{self.amount_total:.2f}",
            "cancelled": self.state == "cancel",
            "customer": {"id": self.partner_id.id, "name": self.partner_id.name, "phone": self.partner_id.phone_sanitized or ""},
            "comment": self.client_order_ref or "",
            "lines": [
                {
                    "ref": line.product_id.onec_ref or "",
                    "sku": line.product_id.default_code or "",
                    "name": line.product_id.name,
                    "quantity": line.product_uom_qty,
                    "price": f"{line.price_unit:.2f}",
                    "total": f"{line.price_total:.2f}",
                }
                for line in self.order_line
                if line.product_id
            ],
        }

    @api.model
    @hub_method
    def hub_onec_orders_taken(self, session, order_ids):
        """1C has confirmed that it stored these orders as it got them. Those changed since go again."""
        payload = Payload(self.env, {"session": session, "orders": [{"id": number} for number in order_ids]}, "taken")
        taken = [int(row.number("id", 1, 2**31 - 1)) for row in payload.items("orders", 500, required=False)]
        orders = self.browse(taken).exists()
        orders.onec_known = True
        unchanged = orders.filtered(lambda order: order.onec_given and not order.onec_sent_at)
        unchanged.onec_sent_at = fields.Datetime.now()
        self.env["onec.import"]._log("orders", payload.text("session", 64), len(taken), changed=len(unchanged))
        return len(unchanged)


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.order_id._onec_changed()
        return lines

    def write(self, vals):
        if vals.keys() & {"product_id", "product_uom_qty", "price_unit", "discount", "tax_ids"}:
            self.order_id._onec_changed()
        return super().write(vals)

    def unlink(self):
        self.order_id._onec_changed()
        return super().unlink()
