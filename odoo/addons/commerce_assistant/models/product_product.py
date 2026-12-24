from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from odoo.addons.commerce_hub_link.access import Payload, automation_method, hub_method

IN_THE_SHOP = [("sale_ok", "=", True), ("type", "=", "consu"), ("default_code", "!=", False)]


class ProductProduct(models.Model):
    _inherit = "product.product"

    @api.model
    def _assistant_by_sku(self, sku):
        product = self.search([*IN_THE_SHOP, ("default_code", "=", sku)], limit=1)
        if not product:
            raise ValidationError(self.env._("There is no product with the code %s.", sku))
        return product

    @api.model
    @hub_method
    def hub_catalogue(self, changed_since=None, after_id=0, limit=200):
        """Texts of the catalogue for the search index, page by page. No prices or stock: those age.

        A product that left the shop is listed as inactive, so that the hub can forget it.
        """
        paging = Payload(self.env, {"after_id": after_id, "limit": limit}, "catalogue")
        size = int(paging.number("limit", 1, 500))
        domain = Domain("default_code", "!=", False) & Domain("id", ">", int(paging.number("after_id", 0, 2**31 - 1)))
        if changed_since:
            domain &= Domain("write_date", ">=", changed_since) | Domain("product_tmpl_id.write_date", ">=", changed_since)
        now = fields.Datetime.to_string(fields.Datetime.now())
        products = self.with_context(active_test=False).search(domain, order="id", limit=size)
        return {
            "rows": [product._assistant_card() for product in products],
            "next_id": products[-1].id if len(products) == size else None,
            "as_of": now,
        }

    def _assistant_card(self):
        self.ensure_one()
        specifications = {
            line.attribute_id.name: ", ".join(line.value_ids.mapped("name"))
            for line in self.product_tmpl_id.attribute_line_ids
            if line.attribute_id not in self.product_template_attribute_value_ids.attribute_id
        }
        chosen = {value.attribute_id.name: value.name for value in self.product_template_attribute_value_ids}
        return {
            "sku": self.default_code,
            "group": self.product_tmpl_id.id,
            "name": self.name,
            "category": self.categ_id.name,
            "description": self.description_sale or "",
            "attributes": {**specifications, **chosen},
            "active": bool(self.active and self.filtered_domain(IN_THE_SHOP)),
        }

    @api.model
    @hub_method
    def hub_offers(self, skus):
        """Price and stock as they are this second. What has no price yet is not offered for nothing."""
        wanted = [p.text("sku", 64) for p in Payload(self.env, {"skus": [{"sku": s} for s in skus]}).items("skus", 100)]
        return [
            {
                "sku": product.default_code,
                "name": product.with_context(display_default_code=False).display_name,
                "price": f"{product.lst_price:.2f}",
                "currency": product.currency_id.name,
                "available": max(int(product.free_qty), 0) if product.is_storable else None,
            }
            for product in self.search([*IN_THE_SHOP, ("default_code", "in", wanted)])
            if product.lst_price > 0
        ]

    @api.model
    @automation_method
    def automation_low_stock(self, days=7):
        """Products that will run out within so many days at the pace of the last thirty."""
        horizon = Payload(self.env, {"days": days}).number("days", 1, 90)
        month_ago = fields.Datetime.now() - timedelta(days=30)
        sold = self.env["sale.order.line"]._read_group(
            [("order_id.state", "=", "sale"), ("order_id.date_order", ">=", month_ago), ("product_id.is_storable", "=", True)],
            ["product_id"], ["product_uom_qty:sum"],
        )
        running_out = []
        for product, quantity in sold:
            left = max(product.free_qty, 0)
            if quantity > 0 and (days_left := left / (quantity / 30)) < horizon:
                running_out.append(
                    {"sku": product.default_code, "name": product.display_name, "left": left, "sold_in_30_days": quantity,
                     "days_left": round(days_left, 1)}
                )
        return sorted(running_out, key=lambda row: row["days_left"])
