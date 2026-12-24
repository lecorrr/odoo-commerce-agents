"""Orders bought on a marketplace.

A clean order is confirmed at once, because only a confirmed order reserves the goods, and until then
the same tent can be sold again on the site. An order with anything odd in it stays a draft: the hub
tells the people of the shop, and they find it in a list of its own. It is never dropped, because the
marketplace fines a shop for orders it did not answer.
"""

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import plaintext2html

from odoo.addons.commerce_hub_link.access import Payload, hub_method

from .marketplace_listing import MARKETPLACES

CANCEL_REASONS = [
    ("no_stock", "Out of stock"),
    ("customer", "The customer changed their mind"),
    ("unreachable", "The customer cannot be reached"),
]


class SaleOrder(models.Model):
    _inherit = "sale.order"

    marketplace = fields.Selection(MARKETPLACES, readonly=True, copy=False)
    marketplace_order_ref = fields.Char(string="Order on the marketplace", readonly=True, copy=False)
    marketplace_note = fields.Text(string="Check before confirming", readonly=True, copy=False)
    marketplace_cancel_reason = fields.Selection(CANCEL_REASONS, string="Cancelled because", copy=False)

    _marketplace_order_unique = models.UniqueIndex(
        "(marketplace, marketplace_order_ref) WHERE marketplace IS NOT NULL", "This order of the marketplace is already in Odoo."
    )

    @api.model
    @hub_method
    def hub_import_marketplace_order(self, order):
        payload = Payload(self.env, order, "order")
        marketplace = payload.choice("marketplace", dict(MARKETPLACES))
        ref = payload.text("id", 64)
        known = self.search([("marketplace", "=", marketplace), ("marketplace_order_ref", "=", ref)])
        if known:
            return {"order": known.name, "state": known.state, "created": False}
        comment = payload.text("comment", 1000, required=False, cut=True)
        lines, problems = self._marketplace_lines(marketplace, payload.items("lines", 100))
        values, address_problems = self._marketplace_address(payload.nested("customer"), payload.nested("delivery"))
        created = self.create(
            {
                **values,
                "marketplace": marketplace,
                "marketplace_order_ref": ref,
                "client_order_ref": ref,
                "user_id": False,
                "order_line": lines,
                "note": comment and plaintext2html(comment),
            }
        )
        created._marketplace_settle([*problems, *address_problems], payload.number("total", 0, 100_000_000))
        return {"order": created.name, "state": created.state, "created": True}

    @api.model
    def _marketplace_lines(self, marketplace, items):
        lines, problems = [], []
        for item in items:
            product = self._marketplace_product(marketplace, item)
            quantity, price = item.number("quantity", 0.001, 100_000), item.number("price", 0, 10_000_000)
            if product:
                lines.append(Command.create({"product_id": product.id, "product_uom_qty": quantity, "price_unit": price}))
            else:
                name = item.text("name", 300, required=False, cut=True) or item.text("external_id", 64)
                text = self.env._("%(name)s, %(quantity)g pcs, %(price).2f each", name=name, quantity=quantity, price=price)
                lines.append(Command.create({"display_type": "line_note", "name": text}))
                problems.append(self.env._("Unknown product: %s", text))
        return lines, problems

    @api.model
    def _marketplace_product(self, marketplace, item):
        listing = self.env["marketplace.listing"].with_context(active_test=False).search(
            [("marketplace", "=", marketplace), ("external_id", "=", item.text("external_id", 64))]
        )
        sku = item.text("sku", 64, required=False, cut=True)
        return listing.product_id or (sku and self.env["product.product"].search([("default_code", "=", sku)], limit=1))

    @api.model
    def _marketplace_address(self, customer, delivery):
        problems = []
        first_name = customer.text("first_name", 60, required=False, cut=True)
        last_name = customer.text("last_name", 60, required=False, cut=True)
        name = " ".join(filter(None, [first_name, last_name])) or self.env._("Customer of a marketplace")
        written = customer.text("phone", 30, required=False, cut=True)
        phone = written and self.env["res.partner"]._phone_format(number=written, country=self.env.ref("base.ua"))
        if not phone:
            problems.append(self.env._("The phone number is missing or wrong"))
        ref = delivery.text("branch_ref", 64, required=False, cut=True)
        branch = self.env["novaposhta.branch"].search([("ref", "=", ref)]) if ref else self.env["novaposhta.branch"]
        if not branch:
            address = delivery.text("text", 300, required=False, cut=True)
            problems.append(self.env._("Delivery to be entered by hand: %s", address or "?"))
        cash = delivery.data.get("cash_on_delivery")
        if cash is None:  # a guess here means goods given away, or a customer who is asked to pay twice
            payment = delivery.text("payment", 100, required=False, cut=True)
            problems.append(self.env._("Find out how the customer pays: %s", payment or "?"))
        return {
            "partner_id": self._marketplace_partner(name, phone, written).id,
            "carrier_id": self.env["delivery.carrier"].search([("delivery_type", "=", "novaposhta")], limit=1).id if branch else False,
            "novaposhta_city_id": branch.city_id.id,
            "novaposhta_branch_id": branch.id,
            "novaposhta_first_name": first_name,
            "novaposhta_last_name": last_name,
            "novaposhta_phone": phone,
            "novaposhta_cash_on_delivery": bool(cash),
        }, problems

    @api.model
    def _marketplace_partner(self, name, phone, written):
        """The customer with this number, or a new one with the number as it was written."""
        partners = self.env["res.partner"]
        known = phone and partners.search([("phone_sanitized", "=", phone)], order="id", limit=1)
        return known or partners.create({"name": name, "phone": phone or written, "country_id": self.env.ref("base.ua").id})

    def _marketplace_settle(self, problems, total):
        """Confirm, or leave the draft to a person with the list of what is wrong."""
        for product, lines in self.order_line.filtered("product_id").grouped("product_id").items():
            ordered = sum(lines.mapped("product_uom_qty"))
            if product.is_storable and product.free_qty < ordered:
                problems.append(self.env._("%(product)s: %(free)g in stock, %(ordered)g ordered",
                                           product=product.display_name, free=product.free_qty, ordered=ordered))
        if self.currency_id.compare_amounts(self.amount_total, total):
            problems.append(self.env._("The marketplace says the total is %(theirs).2f, here it is %(ours).2f",
                                       theirs=total, ours=self.amount_total))
        if problems:
            self.marketplace_note = "\n".join(problems)
        else:
            self.action_confirm()

    @api.model
    @hub_method
    def hub_cancel_marketplace_order(self, marketplace, ref):
        """The customer cancelled on the marketplace. What has left the shop is a matter for a person.

        An order that is not here was cancelled before it came, and there is nothing to do.
        """
        payload = Payload(self.env, {"marketplace": marketplace, "ref": ref}, "order")
        order = self.search([("marketplace", "=", payload.choice("marketplace", dict(MARKETPLACES))),
                             ("marketplace_order_ref", "=", payload.text("ref", 64))])
        if not order:
            return {"order": None, "state": None}
        if any(picking.state == "done" for picking in order.picking_ids):
            order.activity_schedule(
                "mail.mail_activity_data_todo",
                summary=self.env._("Cancelled on the marketplace after it was shipped"),
                user_id=(order.user_id or order.team_id.user_id or self.env.ref("base.user_admin")).id,
            )
        elif order.state != "cancel":
            order.with_context(marketplace_told=True)._action_cancel()
        return {"order": order.name, "state": order.state}

    def _action_confirm(self):
        result = super()._action_confirm()
        self._tell_marketplace("marketplace_accepted")
        return result

    def _action_cancel(self):
        if self.env.context.get("marketplace_told"):
            return super()._action_cancel()
        for order in self.filtered(lambda order: order.marketplace and not order.marketplace_cancel_reason):
            raise UserError(self.env._("%s came from a marketplace, and it asks why. Fill in «Cancelled because» first.", order.name))
        result = super()._action_cancel()
        for order in self:
            order._tell_marketplace("marketplace_cancelled", reason=order.marketplace_cancel_reason)
        return result

    def _tell_marketplace(self, kind, **payload):
        for order in self.filtered("marketplace"):
            self.env["commerce.outbox"].emit(
                f"{order.marketplace}:{order.marketplace_order_ref}",
                kind,
                {"marketplace": order.marketplace, "id": order.marketplace_order_ref, "order": order.name, **payload},
            )
