"""What a product looks like on a marketplace: its price with a markup, its stock less a reserve.

The hub asks for the difference between this and what it sent last, so a quiet hour costs no
requests, and a product that sold out on the site goes out of stock on the marketplaces at once.

A marketplace goes on selling what it was told last. So a product or a listing that is withdrawn here
is sent once more, with no pieces left, and for the same reason a listing is archived and not deleted.
"""

import math

from odoo import api, fields, models

from odoo.addons.commerce_hub_link.access import Payload, hub_method

MARKETPLACES = [("rozetka", "Rozetka"), ("prom", "Prom")]


class MarketplaceListing(models.Model):
    _name = "marketplace.listing"
    _description = "Product on a marketplace"
    _order = "marketplace, product_id"
    _rec_name = "product_id"

    marketplace = fields.Selection(MARKETPLACES, required=True)
    product_id = fields.Many2one("product.product", required=True, index=True, ondelete="restrict", domain="[('type', '=', 'consu')]")
    external_id = fields.Char(string="ID on the marketplace", required=True)
    markup = fields.Float(string="Markup, %", help="Covers the commission of the marketplace.")
    reserve = fields.Integer(string="Keep back", help="So many pieces are not offered here, for the case that two people buy the last one at the same moment.")
    active = fields.Boolean(default=True)
    price = fields.Float(compute="_compute_offer", digits="Product Price")
    quantity = fields.Integer(compute="_compute_offer")
    sent_price = fields.Float(readonly=True, copy=False, digits="Product Price")
    sent_quantity = fields.Integer(readonly=True, copy=False)
    sent_at = fields.Datetime(readonly=True, copy=False)
    problem = fields.Char(readonly=True, copy=False)

    _external_unique = models.UniqueIndex("(marketplace, external_id)", "This item of the marketplace is already linked.")
    _product_unique = models.UniqueIndex("(marketplace, product_id)", "This product is already on this marketplace.")
    _reserve_check = models.Constraint("CHECK (reserve >= 0)", "The reserve cannot be negative.")
    _markup_check = models.Constraint("CHECK (markup > -100)", "The markup would make the price negative.")

    @api.depends("active", "markup", "reserve", "product_id.active", "product_id.sale_ok", "product_id.lst_price")
    def _compute_offer(self):
        for listing in self:
            product = listing.product_id
            is_sold = listing.active and product.active and product.sale_ok and product.lst_price > 0
            if not is_sold:
                listing.price, listing.quantity = listing.sent_price, 0
                continue
            # Whole hryvnias, rounded up: prices with kopecks look odd on a marketplace.
            listing.price = math.ceil(round(product.lst_price * (1 + listing.markup / 100), 2))
            listing.quantity = max(int(product.free_qty) - listing.reserve, 0) if product.is_storable else 999

    @api.model
    @hub_method
    def hub_listings_changed(self, marketplace, limit=500):
        payload = Payload(self.env, {"marketplace": marketplace, "limit": limit}, "listings")
        listings = self.with_context(active_test=False).search(
            [("marketplace", "=", payload.choice("marketplace", dict(MARKETPLACES)))]
        )
        # Without a price there was nothing to sell yet, and nothing to take back.
        changed = listings.filtered(
            lambda item: item.price > 0
            and (not item.sent_at or item.price != item.sent_price or item.quantity != item.sent_quantity)
        )
        # Those that the marketplace refused come last, or they would keep the others out for ever.
        changed = changed.sorted(lambda item: bool(item.problem))
        return [
            {"id": item.id, "external_id": item.external_id, "price": f"{item.price:.2f}", "quantity": item.quantity}
            for item in changed[: int(payload.number("limit", 1, 1000))]
        ]

    @api.model
    @hub_method
    def hub_listings_sent(self, rows):
        """Record what the marketplace accepted, exactly as it was sent, or why it refused."""
        for row in Payload(self.env, {"rows": rows}, "sent").items("rows", 1000):
            listing = self.browse(int(row.number("id", 1, 2**31 - 1))).exists()
            if problem := row.text("problem", 300, required=False):
                listing.problem = problem
            else:
                listing.write(
                    {
                        "sent_price": row.number("price", 0, 10_000_000),
                        "sent_quantity": int(row.number("quantity", 0, 10_000_000)),
                        "sent_at": fields.Datetime.now(),
                        "problem": False,
                    }
                )
        return True
