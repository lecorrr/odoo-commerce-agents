"""Orders drafted by the assistant.

The customer has confirmed the order with a button, and a person at the shop still checks it. Until
they approve, Odoo refuses to confirm it, whoever tries and from whatever screen.
"""

from collections import Counter
from datetime import timedelta
from functools import partial

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_amount

from odoo.addons.commerce_hub_link.access import Payload, automation_method, hub_method

LINES_LIMIT = 50


class SaleOrder(models.Model):
    _inherit = "sale.order"

    assistant_conversation_id = fields.Many2one(
        "assistant.conversation", string="Conversation", readonly=True, copy=False, index="btree_not_null"
    )
    # What the hub calls the chat. An order can get here before the chat does, and still the customer
    # has to hear about it.
    assistant_conversation_ref = fields.Char(string="Conversation in the hub", readonly=True, copy=False, index="btree_not_null")
    assistant_proposal_ref = fields.Char(string="Proposal in the hub", readonly=True, copy=False)
    assistant_review = fields.Selection(
        [("to_review", "To be checked"), ("approved", "Approved"), ("declined", "Declined")],
        string="Drafted by the assistant", readonly=True, copy=False, tracking=True, index="btree_not_null",
    )
    # Counted whenever the order is opened: the last tent may have been sold since it was drafted.
    assistant_note = fields.Text(string="Pay attention to", compute="_compute_assistant_note")
    assistant_review_asked_at = fields.Datetime(string="Asked for a review", readonly=True, copy=False)

    _assistant_proposal_unique = models.UniqueIndex("(assistant_proposal_ref)", "This proposal already has an order.")

    @api.depends("assistant_review", "amount_total", "order_line.product_id", "order_line.product_uom_qty", "order_line.price_unit")
    def _compute_assistant_note(self):
        for order in self:
            order.assistant_note = order.assistant_review == "to_review" and order._assistant_remarks()

    def _confirmation_error_message(self):
        if self.assistant_review == "to_review":
            return self.env._("%s was drafted by the assistant. Check it and press «Approve».", self.name)
        return super()._confirmation_error_message()

    def action_assistant_approve(self):
        self.ensure_one()
        if self.assistant_review != "to_review":
            raise UserError(self.env._("%s does not wait for a check.", self.name))
        # The button sends what stood in the open order. A minute ago somebody may have approved
        # another order for the same last tent, and this person has not seen that yet.
        remarks = self._assistant_remarks()
        if remarks and remarks != self.env.context.get("assistant_note_seen"):
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "type": "warning",
                    "title": self.env._("Not approved yet"),
                    "message": self.env._("Something has changed since you opened this order. Read the note above it, and approve it again if all is well."),
                    "next": {"type": "ir.actions.act_window_close"},  # the form is read again
                },
            }
        self.write({"assistant_review": "approved", "user_id": self.env.user.id})
        return self.action_confirm()

    def _action_confirm(self):
        result = super()._action_confirm()
        for order in self.filtered("assistant_proposal_ref"):
            order._tell_hub("order_approved", total=f"{order.amount_total:.2f}")
        return result

    def _action_cancel(self):
        result = super()._action_cancel()
        for order in self.filtered("assistant_proposal_ref"):
            order.assistant_review = "declined"
            order._tell_hub("order_declined")
        return result

    def _tell_hub(self, kind, **payload):
        """What the customer should hear in their chat. Without a chat there is nobody to tell."""
        self.ensure_one()
        if conversation := self.assistant_conversation_ref:
            self.env["commerce.outbox"].emit(
                f"conversation:{conversation}",
                kind,
                {"conversation": conversation, "proposal": self.assistant_proposal_ref or None, "order": self.name, **payload},
            )

    # What the hub calls

    @api.model
    @hub_method
    def hub_create_quotation(self, proposal):
        """A quotation from what the customer confirmed. Asking twice returns the same one."""
        payload = Payload(self.env, proposal, "proposal")
        ref = payload.uuid("id")
        order = self.search([("assistant_proposal_ref", "=", ref)]) or self.create(self._assistant_values(ref, payload))
        return {"order": order.name, "total": f"{order.amount_total:.2f}", "currency": order.currency_id.name}

    @api.model
    def _assistant_values(self, ref, payload):
        customer, delivery = payload.nested("customer"), payload.nested("delivery")
        first_name, last_name = customer.text("first_name", 60), customer.text("last_name", 60)
        branch = self.env["novaposhta.branch"].search([("ref", "=", delivery.text("branch_ref", 64))])
        if not branch:
            raise ValidationError(self.env._("This branch of Nova Poshta is closed or unknown."))
        phone = self.env["res.partner"]._phone_format(number=customer.text("phone", 20), country=self.env.ref("base.ua"))
        if not phone:
            raise ValidationError(self.env._("%s is not a phone number.", customer.text("phone", 20)))
        conversation = payload.uuid("conversation", required=False)
        return {
            "partner_id": self._assistant_partner(f"{first_name} {last_name}", phone).id,
            "assistant_proposal_ref": ref,
            "assistant_review": "to_review",
            "assistant_conversation_ref": conversation,
            "assistant_conversation_id": self.env["assistant.conversation"].search([("hub_ref", "=", conversation)]).id
            if conversation
            else False,
            "user_id": False,
            "carrier_id": self._assistant_carrier().id,
            "novaposhta_city_id": branch.city_id.id,
            "novaposhta_branch_id": branch.id,
            "novaposhta_first_name": first_name,
            "novaposhta_last_name": last_name,
            "novaposhta_phone": phone,
            "novaposhta_cash_on_delivery": payload.choice("payment", {"cash_on_delivery", "prepaid"}) == "cash_on_delivery",
            "order_line": [
                Command.create(
                    {
                        "product_id": self.env["product.product"]._assistant_by_sku(line.text("sku", 64)).id,
                        "product_uom_qty": int(line.number("quantity", 1, 999)),
                        "price_unit": line.number("price", 0, 10_000_000),
                    }
                )
                for line in payload.items("lines", LINES_LIMIT)
            ],
        }

    @api.model
    def _assistant_partner(self, name, phone):
        """The customer with this number, or a new one. An existing card is not renamed."""
        partners = self.env["res.partner"]
        return partners.search([("phone_sanitized", "=", phone)], order="id", limit=1) or partners.create(
            {"name": name, "phone": phone, "country_id": self.env.ref("base.ua").id, "lang": "uk_UA"}
        )

    @api.model
    def _assistant_carrier(self):
        return self.env["delivery.carrier"].search([("delivery_type", "=", "novaposhta")], limit=1)

    def _assistant_remarks(self):
        """What a person should look at before approving."""
        self.ensure_one()
        remarks = []
        money = partial(format_amount, self.env, currency=self.currency_id)
        for product, lines in self.order_line.filtered("product_id").grouped("product_id").items():
            ordered = sum(lines.mapped("product_uom_qty"))
            if product.is_storable and product.free_qty < ordered:
                remarks.append(
                    self.env._("%(product)s: %(free)g in stock, %(ordered)g ordered", product=product.display_name,
                               free=product.free_qty, ordered=ordered)
                )
            for told in sorted({line.price_unit for line in lines if not line.is_delivery}):
                if self.currency_id.compare_amounts(product.lst_price, told):
                    remarks.append(
                        self.env._("%(product)s: the customer was told %(told)s, the price is now %(now)s",
                                   product=product.display_name, told=money(told), now=money(product.lst_price))
                    )
        confirmed = sum(line.price_unit * line.product_uom_qty for line in self.order_line)
        if self.currency_id.compare_amounts(self.amount_total, confirmed) > 0:  # taxes on top of the prices
            remarks.append(
                self.env._("The customer confirmed %(told)s, and with taxes it is %(now)s", told=money(confirmed), now=money(self.amount_total))
            )
        return "\n".join(remarks)

    @api.model
    @hub_method
    def hub_order_status(self, number, phone):
        """Where an order is, for somebody who knows both its number and its phone. Otherwise null.

        The answer does not say which of the two was wrong, and holds no name, address or goods.
        """
        payload = Payload(self.env, {"number": number, "phone": phone}, "order")
        wanted = payload.text("number", 32).upper()
        sanitized = self.env["res.partner"]._phone_format(number=payload.text("phone", 20), country=self.env.ref("base.ua"))
        order = self.search(["|", ("name", "=", wanted), ("client_order_ref", "=", wanted)], limit=1)
        if not order or not sanitized or sanitized not in (order.partner_id | order.partner_shipping_id).mapped("phone_sanitized"):
            return None
        parcel = order.picking_ids.filtered("novaposhta_ref").sorted("id")[-1:]
        return {
            "number": order.name,
            "state": order._assistant_state(parcel),
            "total": f"{order.amount_total:.2f}",
            "currency": order.currency_id.name,
            "parcel": parcel._assistant_parcel() if parcel else None,
        }

    def _assistant_state(self, parcel):
        if self.state == "cancel":
            return "cancelled"
        if self.state in ("draft", "sent"):
            return "checking"
        if parcel:
            return parcel.novaposhta_state
        # Given to the customer in the shop, or to another carrier.
        return "handed_over" if self.delivery_status == "full" else "packing"

    # What n8n calls

    @api.model
    @automation_method
    def automation_digest(self, since, until):
        """A day in numbers, for the message that n8n sends to the owner in the morning.

        n8n says when that day began and ended, because in UTC a day of the shop starts the evening before.
        """
        payload = Payload(self.env, {"since": since, "until": until}, "digest")
        start, end = payload.moment("since"), payload.moment("until")

        def during(field):
            return [(field, ">=", start), (field, "<", end)]

        orders = self.search([("state", "=", "sale"), *during("date_order")])
        conversations = self.env["assistant.conversation"].search(during("create_date"))
        # A refused parcel is not asked about again, so the last question is when it was refused.
        refused = [("novaposhta_state", "=", "refused"), *during("novaposhta_checked_at")]
        return {
            "orders": len(orders),
            "revenue": f"{sum(orders.mapped('amount_total')):.2f}",
            "orders_from_assistant": len(orders.filtered("assistant_proposal_ref")),
            "conversations": len(conversations),
            "by_channel": dict(Counter(conversations.mapped("channel"))),
            "handed_over": len(conversations.filtered("waiting_since")),
            "answered_late": len(conversations.filtered("is_late")),
            "drafts_to_check": self.search_count([("assistant_review", "=", "to_review")]),
            "marketplace_drafts": self._marketplace_drafts(),
            "parcels_refused": self.env["stock.picking"].search_count(refused),
            "undelivered_events": self.env["commerce.outbox"].search_count([("state", "=", "failed")]),
            "keys_end_in_days": self._keys_end_in_days(),
        }

    def _marketplace_drafts(self):
        if "marketplace" not in self._fields:  # its module is not installed
            return 0
        return self.search_count([("marketplace", "!=", False), ("state", "in", ("draft", "sent"))])

    def _keys_end_in_days(self):
        """When the first key of the hub or of n8n ends. On that day one of them goes blind."""
        accounts = (
            self.env.ref("commerce_hub_link.group_hub_account").user_ids
            | self.env.ref("commerce_hub_link.group_automation_account").user_ids
        )
        first = self.env["res.users.apikeys"].search(
            [("user_id", "in", accounts.ids), ("expiration_date", "!=", False)], order="expiration_date", limit=1
        )
        return (first.expiration_date - fields.Datetime.now()).days if first else None

    @api.model
    @automation_method
    def automation_reviews_due(self, days=7):
        """Orders received a while ago whose customer has a chat and was not asked for a review yet."""
        before = fields.Datetime.now() - timedelta(days=int(Payload(self.env, {"days": days}).number("days", 1, 60)))
        pickings = self.env["stock.picking"].search(
            [("novaposhta_state", "=", "received"), ("novaposhta_checked_at", "<", before),
             ("sale_id.assistant_conversation_ref", "!=", False), ("sale_id.assistant_review_asked_at", "=", False)],
            limit=100,
        )
        return [{"id": o.id, "order": o.name, "conversation": o.assistant_conversation_ref} for o in pickings.sale_id]

    @api.model
    @automation_method
    def automation_review_asked(self, order_id):
        order = self.browse(int(Payload(self.env, {"order_id": order_id}).number("order_id", 1, 2**31 - 1))).exists()
        if order and not order.assistant_review_asked_at:
            order.assistant_review_asked_at = fields.Datetime.now()
        return bool(order)
