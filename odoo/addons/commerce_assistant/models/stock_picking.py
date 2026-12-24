from datetime import timedelta

from odoo import api, fields, models

from odoo.addons.commerce_hub_link.access import Payload, automation_method

# The customer hears about these and about a new waybill. That the parcel moves is noise.
WORTH_TELLING = ("arrived", "received", "refused")


class StockPicking(models.Model):
    _inherit = "stock.picking"

    assistant_reminded_at = fields.Datetime(string="Reminded to collect", readonly=True, copy=False)

    def send_to_shipper(self):
        result = super().send_to_shipper()
        # Not in the carrier's own method: Odoo keeps the number after that has ended.
        if self.novaposhta_state == "created":
            self._assistant_tell_customer()
        return result

    def _novaposhta_state_changed(self, before):
        super()._novaposhta_state_changed(before)
        if self.novaposhta_state in WORTH_TELLING:
            self._assistant_tell_customer()

    def _assistant_tell_customer(self):
        if self.sale_id:
            self.sale_id._tell_hub("parcel", **self._assistant_parcel())

    def _assistant_parcel(self):
        self.ensure_one()
        branch = self.sale_id.novaposhta_branch_id
        return {
            "number": self.carrier_tracking_ref or "",
            "state": self.novaposhta_state or "created",
            "status": self.novaposhta_status or "",
            "city": branch.city_id.name or "",
            "branch": branch.name or "",
            "free_until": fields.Date.to_string(self.novaposhta_free_until) or None,
        }

    @api.model
    @automation_method
    def automation_uncollected(self, days=3):
        """Parcels that have waited at the branch for so many days and got no reminder yet."""
        before = fields.Datetime.now() - timedelta(days=int(Payload(self.env, {"days": days}).number("days", 1, 30)))
        waiting = self.search(
            [("novaposhta_state", "=", "arrived"), ("novaposhta_arrived_at", "<", before), ("assistant_reminded_at", "=", False)],
            order="novaposhta_arrived_at", limit=100,
        )
        return [
            {"id": p.id, "order": p.sale_id.name, "conversation": p.sale_id.assistant_conversation_ref or None,
             **p._assistant_parcel()}
            for p in waiting
        ]

    @api.model
    @automation_method
    def automation_reminded(self, picking_id, reached):
        """Record the reminder. When no message could be sent, a person gets the task to call."""
        payload = Payload(self.env, {"picking_id": picking_id})
        picking = self.browse(int(payload.number("picking_id", 1, 2**31 - 1))).exists()
        if not picking or picking.assistant_reminded_at:
            return False
        picking.assistant_reminded_at = fields.Datetime.now()
        if not reached:
            picking.activity_schedule(
                "mail.mail_activity_data_call",
                summary=self.env._("The parcel is not collected, call the customer"),
                user_id=(picking.sale_id.user_id or picking.user_id or self.env.ref("base.user_admin")).id,
            )
        return True
