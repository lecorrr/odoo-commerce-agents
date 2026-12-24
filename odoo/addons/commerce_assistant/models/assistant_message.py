from odoo import api, fields, models

from .assistant_conversation import MESSAGE_LIMIT

AUTHORS = [("customer", "Customer"), ("assistant", "Assistant"), ("operator", "Operator")]
DELIVERY = [("received", "Received"), ("queued", "On its way"), ("sent", "Sent"), ("failed", "Not delivered")]


class AssistantMessage(models.Model):
    _name = "assistant.message"
    _description = "Message of a conversation"
    _order = "sent_at, id"
    _rec_name = "text"

    hub_ref = fields.Char(string="ID in the hub", required=True, readonly=True)
    conversation_id = fields.Many2one("assistant.conversation", required=True, readonly=True, index=True, ondelete="cascade")
    author = fields.Selection(AUTHORS, required=True, readonly=True)
    user_id = fields.Many2one("res.users", string="Operator", readonly=True)
    text = fields.Text(required=True, readonly=True)
    sent_at = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    delivery = fields.Selection(DELIVERY, required=True, readonly=True)
    delivery_error = fields.Char(readonly=True)

    _hub_ref_unique = models.UniqueIndex("(hub_ref)", "This message is already in Odoo.")

    @api.model
    def _store(self, conversation, messages):
        known = {m.hub_ref: m for m in self.search([("hub_ref", "in", [m.uuid("id") for m in messages])])}
        fresh = []
        for message in messages:
            text = message.text("text", MESSAGE_LIMIT)
            state = {
                "delivery": message.choice("delivery", dict(DELIVERY)),
                "delivery_error": message.text("error", 200, required=False),
            }
            if existing := known.get(message.uuid("id")):
                if existing.author == "operator":
                    # A long reply goes out in parts, and the first of them takes its place here.
                    state["text"] = text
                existing.write(state)
                continue
            fresh.append(
                {
                    "hub_ref": message.uuid("id"),
                    "conversation_id": conversation.id,
                    "author": message.choice("author", dict(AUTHORS)),
                    "sent_at": message.moment("at"),
                    "text": text,
                    **state,
                }
            )
        created = self.create(fresh)
        if created and (not conversation.last_message_at or created[-1].sent_at >= conversation.last_message_at):
            conversation.write({"last_message_at": created[-1].sent_at, "last_message": created[-1].text[:120]})
