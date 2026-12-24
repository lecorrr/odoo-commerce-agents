"""Products and stock from 1C.

1C owns the code, the price and the stock. Odoo owns the texts that customers read, so a name is taken
from 1C only when the product is new: «Намет KRAY-2 зел. (уц.)» is not what the site should say.
"""

from odoo import SUPERUSER_ID, api, fields, models
from odoo.tools import float_is_zero


class ProductProduct(models.Model):
    _inherit = "product.product"

    onec_ref = fields.Char(string="ID in 1C", copy=False, groups="stock.group_stock_user")
    # The last word of 1C. When it says the same again, what people did in Odoo since then stays.
    onec_deleted = fields.Boolean(string="Deleted in 1C", copy=False, groups="stock.group_stock_user")

    _onec_ref_unique = models.UniqueIndex("(onec_ref)", "This ID of 1C already belongs to another product.")

    @api.model
    def _onec_apply_product(self, row):
        """Returns what happened, and the problem if there is one."""
        ref, sku, is_deleted = row.text("ref", 80), row.text("sku", 64, required=False), bool(row.data.get("deleted"))
        product = self.with_context(active_test=False).search([("onec_ref", "=", ref)])
        if not sku:
            return None, self.env._("%s has no code (Артикул) in 1C.", row.text("name"))
        namesake = self.with_context(active_test=False).search([("default_code", "=", sku)], limit=1)
        if not product:
            if namesake.onec_ref:
                return None, self.env._("The code %s belongs to two products in 1C.", sku)
            # The shop had this product before the exchange was set up: they meet by the code, once.
            product = namesake
        told = {"onec_ref": ref, "default_code": sku, "onec_deleted": is_deleted}
        if not product:
            self.create({**self._onec_new_values(row), **told, "active": not is_deleted})
            return "created", None
        if namesake and namesake != product:
            return None, self.env._("The code %s belongs to two products in 1C.", sku)
        changes = {name: value for name, value in told.items() if product[name] != value}
        if "onec_deleted" in changes:
            changes["active"] = not is_deleted
        product.write(changes)
        return ("changed" if changes else "same"), None

    @api.model
    def _onec_new_values(self, row):
        values = {
            "name": row.text("name", cut=True),
            "description_sale": row.text("description", 4000, required=False, cut=True) or False,
            "type": "consu",
            "is_storable": True,
            # Sold only after a person has written its texts and added photos.
            "sale_ok": False,
        }
        if category := row.text("category", 120, required=False, cut=True):
            categories = self.env["product.category"]
            values["categ_id"] = (categories.search([("name", "=", category)], limit=1) or categories.create({"name": category})).id
        return values

    @api.model
    def _onec_apply_offer(self, row):
        product = self.with_context(active_test=False).search([("onec_ref", "=", row.text("ref", 80))])
        if not product:
            return None, self.env._("There is no product with the ID %s.", row.text("ref", 80))
        price, quantity = row.number("price", 0, 10_000_000, required=False), row.number("quantity", -1_000_000, 10_000_000, required=False)
        changed = False
        if price and product.currency_id.compare_amounts(price, product.lst_price):
            product.lst_price = price
            changed = True
        if quantity is not None and product._onec_set_stock(quantity):
            changed = True
        return ("changed" if changed else "same"), None

    def _onec_set_stock(self, quantity):
        """Make the stock what follows from the number of 1C.

        1C sends what is free to sell: without the goods of the orders it has taken. Odoo counts what
        lies on the shelf, and that differs in both directions. The goods of an order that 1C has taken
        and nobody has shipped still lie here. The goods of an order that has left and that 1C has not
        heard of do not, and without this they would come back to the shelf and be sold again.
        """
        self.ensure_one()
        location = self.env["stock.warehouse"].search([("company_id", "=", self.env.company.id)], limit=1).lot_stock_id
        on_the_shelf = self._onec_sold([("state", "not in", ("done", "cancel")), ("sale_line_id.order_id.onec_sent_at", "!=", False)])
        gone = self._onec_sold([("state", "=", "done"), ("sale_line_id.order_id.onec_sent_at", "=", False)])
        # Counting stock is a mode that Odoo allows by the groups of the user, and sudo() does not change
        # the user. In the name of the hub's account the count would silently add a second quantity.
        quants = self.env["stock.quant"].with_user(SUPERUSER_ID).with_context(inventory_mode=True)
        there = quants.search([("product_id", "=", self.id), ("location_id", "child_of", location.id)])
        difference = max(quantity + on_the_shelf - gone, 0) - sum(there.mapped("quantity"))
        if float_is_zero(difference, precision_digits=3):
            return False
        # What is more goes to the main place of the warehouse. What is less leaves it first, and then
        # the shelves.
        main = there.filtered(lambda quant: quant.location_id == location)
        if difference > 0 and not main:
            main = quants.create({"product_id": self.id, "location_id": location.id, "inventory_quantity": difference})
            main.action_apply_inventory()
            return True
        for quant in main + (there - main):
            counted = max(quant.quantity + difference, 0)
            difference += quant.quantity - counted
            quant.inventory_quantity = counted
            quant.action_apply_inventory()
            if float_is_zero(difference, precision_digits=3):
                break
        return True

    def _onec_sold(self, which):
        """Pieces of this product in the deliveries of orders."""
        moves = self.env["stock.move"].search(
            [("product_id", "=", self.id), ("sale_line_id", "!=", False), ("location_dest_id.usage", "=", "customer"), *which]
        )
        return sum(move.uom_id._compute_quantity(move.quantity if move.state == "done" else move.product_uom_qty, self.uom_id) for move in moves)
