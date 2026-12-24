import logging
import secrets

from odoo import api, fields, models
from odoo.tools import split_every

from ..client import NovaPoshtaError

_logger = logging.getLogger(__name__)

BATCH = 100  # the most documents that one request may ask about

# Nova Poshta's codes, https://developers.novaposhta.ua, TrackingDocument.getStatusDocuments
STATE_OF_CODE = {
    "1": "created",
    "2": "cancelled",
    "4": "in_transit",
    "41": "in_transit",
    "5": "in_transit",
    "6": "in_transit",
    "12": "in_transit",
    "101": "in_transit",
    "104": "in_transit",
    "111": "in_transit",
    "112": "in_transit",
    "7": "arrived",
    "8": "arrived",
    "14": "arrived",
    "9": "received",
    "10": "received",
    "11": "received",
    "106": "received",
    "102": "refused",
    "103": "refused",
    "105": "refused",
}
FINAL = ("received", "refused", "cancelled")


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
    novaposhta_arrived_at = fields.Datetime(string="Arrived at the branch", readonly=True, copy=False)
    novaposhta_free_until = fields.Date(string="Free storage until", readonly=True, copy=False)
    novaposhta_checked_at = fields.Datetime(string="Last checked", readonly=True, copy=False)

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

    def action_novaposhta_track(self):
        for carrier, pickings in self.filtered("novaposhta_ref").grouped("carrier_id").items():
            pickings._novaposhta_track(carrier._novaposhta_client())

    @api.model
    def _cron_novaposhta_track(self):
        waiting = self.search([("novaposhta_ref", "!=", False), ("novaposhta_state", "not in", FINAL)])
        for carrier, pickings in waiting.grouped("carrier_id").items():
            try:
                client = carrier._novaposhta_client()
                for ids in split_every(BATCH, pickings.ids):
                    self.browse(ids)._novaposhta_track(client)
                    self.env["ir.cron"]._commit_progress(len(ids))
            except NovaPoshtaError as error:
                # The next method of delivery has its own key, and its parcels do not have to wait.
                _logger.warning("Parcels of «%s» were not checked, the next run will: %s", carrier.name, error)

    def _novaposhta_track(self, client):
        documents = [
            {"DocumentNumber": picking.carrier_tracking_ref, "Phone": picking.carrier_id.novaposhta_sender_phone or ""}
            for picking in self
        ]
        replies = {row["Number"]: row for row in client.call("TrackingDocument", "getStatusDocuments", Documents=documents)}
        for picking in self:
            if reply := replies.get(picking.carrier_tracking_ref):
                picking._novaposhta_apply(reply)

    def _novaposhta_apply(self, reply):
        self.ensure_one()
        before = self.novaposhta_state
        # An unknown code changes the text only: a person reads it, and no notice goes out by mistake.
        state = STATE_OF_CODE.get(str(reply.get("StatusCode")), before)
        values = {
            "novaposhta_state": state,
            "novaposhta_status": reply.get("Status"),
            "novaposhta_checked_at": fields.Datetime.now(),
        }
        if state == "arrived":
            values["novaposhta_arrived_at"] = self.novaposhta_arrived_at or fields.Datetime.now()
            values["novaposhta_free_until"] = (reply.get("DatePayedKeeping") or "")[:10] or False
        self.write(values)
        if state != before:
            self._novaposhta_state_changed(before)

    def _novaposhta_state_changed(self, before):
        """For other modules to extend. Called once per change, inside its transaction."""
