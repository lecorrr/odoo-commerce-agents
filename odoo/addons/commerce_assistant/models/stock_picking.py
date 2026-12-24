from odoo import fields, models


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
