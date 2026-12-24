from odoo import fields, models
from odoo.exceptions import UserError


from ..client import NovaPoshtaClient, NovaPoshtaError


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    delivery_type = fields.Selection(
        selection_add=[("novaposhta", "Nova Poshta")], ondelete={"novaposhta": "set default"}
    )
    novaposhta_api_key = fields.Char(string="API key", groups="base.group_system", copy=False)
    novaposhta_sender_ref = fields.Char(string="Sender", copy=False)
    novaposhta_sender_contact_ref = fields.Char(string="Sender's contact person", copy=False)
    novaposhta_sender_phone = fields.Char(string="Sender's phone")
    novaposhta_sender_city_id = fields.Many2one("novaposhta.city", string="Sent from")
    novaposhta_sender_branch_id = fields.Many2one(
        "novaposhta.branch", string="Sent from branch", domain="[('city_id', '=', novaposhta_sender_city_id)]"
    )
    novaposhta_payer = fields.Selection(
        [("Recipient", "Recipient"), ("Sender", "Sender")], string="Delivery is paid by", default="Recipient"
    )
    novaposhta_description = fields.Char(string="Contents of parcels", default="Товари")

    def _novaposhta_client(self):
        self.ensure_one()
        key = self.sudo().novaposhta_api_key
        if not key:
            raise NovaPoshtaError(self.env._("Enter the API key of Nova Poshta in the delivery method «%s».", self.name))
        return NovaPoshtaClient(self.env, self.env["ir.config_parameter"].sudo().get_str("delivery_novaposhta.url"), key)

    def action_novaposhta_load_sender(self):
        """Take the sender and its contact person from the account that the key belongs to."""
        self.ensure_one()
        self.check_access("write")
        client = self._novaposhta_client()
        senders = client.call("Counterparty", "getCounterparties", CounterpartyProperty="Sender", Page="1")
        if not senders:
            raise UserError(self.env._("The account of this key has no sender."))
        people = client.call("Counterparty", "getCounterpartyContactPersons", Ref=senders[0]["Ref"], Page="1")
        if not people:
            raise UserError(self.env._("The sender %s has no contact person.", senders[0]["Description"]))
        self.write(
            {
                "novaposhta_sender_ref": senders[0]["Ref"],
                "novaposhta_sender_contact_ref": people[0]["Ref"],
                "novaposhta_sender_phone": people[0]["Phones"],
            }
        )
