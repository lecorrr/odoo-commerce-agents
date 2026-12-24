from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    commerce_hub_url = fields.Char(string="Hub address", config_parameter="commerce_hub.url")
    commerce_hub_secret = fields.Char(string="Shared secret", config_parameter="commerce_hub.secret")
