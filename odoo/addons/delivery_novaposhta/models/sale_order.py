from odoo import api, fields, models
from odoo.exceptions import ValidationError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    novaposhta_city_id = fields.Many2one("novaposhta.city", string="Nova Poshta city", tracking=True)
    novaposhta_branch_id = fields.Many2one(
        "novaposhta.branch", string="Branch", tracking=True, domain="[('city_id', '=', novaposhta_city_id)]"
    )
    # The branch gives a parcel out by an identity document, so the names are kept apart.
    novaposhta_first_name = fields.Char(string="Recipient's first name")
    novaposhta_last_name = fields.Char(string="Recipient's last name")
    novaposhta_phone = fields.Char(string="Recipient's phone", help="Without it the parcel goes to the phone on the customer's card.")
    novaposhta_cash_on_delivery = fields.Boolean(string="Cash on delivery", tracking=True)

    @api.constrains("novaposhta_city_id", "novaposhta_branch_id")
    def _check_novaposhta_branch(self):
        for order in self:
            branch = order.novaposhta_branch_id
            if branch and branch.city_id != order.novaposhta_city_id:
                raise ValidationError(self.env._("The branch %s is in another city.", branch.name))

    @api.onchange("novaposhta_city_id")
    def _onchange_novaposhta_city(self):
        if self.novaposhta_branch_id.city_id != self.novaposhta_city_id:
            self.novaposhta_branch_id = False

    def _novaposhta_goods_lines(self):
        return self.order_line.filtered(
            lambda line: not line.is_delivery and not line.display_type and line.product_id.type == "consu"
        )

    def _novaposhta_goods(self):
        """Weight in kg and value in hryvnias of what is delivered."""
        self.ensure_one()
        lines = self._novaposhta_goods_lines()
        weight = sum(line.product_uom_qty * line.product_id.weight for line in lines)
        return weight, sum(lines.mapped("price_total"))
