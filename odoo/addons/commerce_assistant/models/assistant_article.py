from odoo import api, fields, models

from odoo.addons.commerce_hub_link.access import hub_method

TOPICS = [
    ("delivery", "Delivery"),
    ("payment", "Payment"),
    ("returns", "Returns and exchange"),
    ("warranty", "Warranty"),
    ("choosing", "How to choose"),
    ("care", "Care"),
    ("shop", "About the shop"),
]


class AssistantArticle(models.Model):
    _name = "assistant.article"
    _description = "Article the assistant answers from"
    _inherit = ["mail.thread"]
    _order = "topic, name"

    name = fields.Char(string="Title", required=True, tracking=True)
    topic = fields.Selection(TOPICS, required=True, tracking=True)
    body = fields.Text(string="Text", required=True, help="Headings begin with ##. The assistant quotes one section at a time.")
    # Nobody may delete an article: the hub hears of an archived one and forgets it, and would go on
    # answering from one that has vanished.
    active = fields.Boolean(default=True, tracking=True)

    _name_unique = models.UniqueIndex("(name) WHERE active", "There is already an article with this title.")

    @api.model
    @hub_method
    def hub_articles(self, changed_since=None):
        """Articles changed since a moment, archived ones too, so that the hub can forget them."""
        domain = [("write_date", ">=", changed_since)] if changed_since else []
        now = fields.Datetime.to_string(fields.Datetime.now())
        rows = [
            {"id": a.id, "title": a.name, "topic": a.topic, "text": a.body, "active": a.active}
            for a in self.with_context(active_test=False).search(domain, order="id")
        ]
        return {"rows": rows, "as_of": now}
