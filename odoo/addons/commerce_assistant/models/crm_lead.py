from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ConcurrencyError, ValidationError

from odoo.addons.commerce_hub_link.access import Payload, automation_method


class CrmLead(models.Model):
    _inherit = "crm.lead"

    @api.model
    @automation_method
    def automation_create_lead(self, form):
        """A request from the form on the site. A second one within a week joins the first."""
        payload = Payload(self.env, form, "form")
        ukraine = self.env.ref("base.ua")
        phone = self.env["res.partner"]._phone_format(number=payload.text("phone", 20), country=ukraine)
        if not phone:
            raise ValidationError(self.env._("%s is not a phone number.", form["phone"]))
        name = payload.text("name", 80)
        text = payload.text("message", 2000, required=False)
        page = payload.text("page", 300, required=False)
        # Somebody pressed the button twice. The second request is begun again by Odoo and then finds
        # the first lead. If it waited here, it would go on with the picture from before.
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))", [phone])
        if not self.env.cr.fetchone()[0]:
            raise ConcurrencyError("another request with this phone is being stored")
        lead = self.search(
            [("phone_sanitized", "=", phone), ("won_status", "=", "pending"),
             ("create_date", ">=", fields.Datetime.now() - timedelta(days=7))],
            order="id desc", limit=1,
        )
        if lead:
            lead.message_post(body=self.env._("The customer wrote again from the site: %s", text or "-"))
            return {"id": lead.id, "created": False}
        lead = self.create(
            {
                "name": self.env._("Request from the site: %s", name),
                "contact_name": name,
                "phone": phone,
                "country_id": ukraine.id,
                "description": "\n".join(filter(None, [text, page])),
            }
        )
        return {"id": lead.id, "created": True}
