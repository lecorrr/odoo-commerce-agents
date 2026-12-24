"""A chat with a customer, as the people of the shop see it.

The hub decides who answers, because it must decide in the same moment as it sends. The state here
is a copy: the buttons ask the hub, and what the hub decided comes back with a growing revision.
"""

import uuid
from datetime import UTC, timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.commerce_hub_link.access import Payload, hub_method

CHANNELS = [("web", "Site"), ("telegram", "Telegram"), ("instagram", "Instagram"), ("messenger", "Messenger")]
STATES = [("assistant", "Assistant answers"), ("waiting", "Waits for a person"), ("operator", "Operator answers"), ("closed", "Closed")]
REASONS = [
    ("asked_for_person", "Asked for a person"),
    ("complaint", "Complaint"),
    ("return", "Return or exchange"),
    ("order_change", "Change of an order"),
    ("unknown_answer", "The assistant does not know"),
    ("assistant_failed", "The assistant failed"),
    ("budget", "Daily budget is spent"),
]
MESSAGE_LIMIT = 4096
KEPT_DAYS = 365  # as long as in the hub


class AssistantConversation(models.Model):
    _name = "assistant.conversation"
    _description = "Conversation with a customer"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "last_message_at desc, id desc"

    hub_ref = fields.Char(string="ID in the hub", required=True, readonly=True, copy=False)
    revision = fields.Integer(readonly=True, copy=False)
    channel = fields.Selection(CHANNELS, required=True, readonly=True)
    customer_name = fields.Char(readonly=True)
    customer_phone = fields.Char(readonly=True)
    partner_id = fields.Many2one("res.partner", string="Customer", tracking=True)
    state = fields.Selection(STATES, required=True, readonly=True, default="assistant", tracking=True, index=True, group_expand=True)
    user_id = fields.Many2one("res.users", string="Operator", tracking=True, domain="[('share', '=', False)]")
    handoff_reason = fields.Selection(REASONS, string="Why", readonly=True, tracking=True)
    handoff_summary = fields.Text(string="What it is about", readonly=True)
    waiting_since = fields.Datetime(readonly=True)
    answer_before = fields.Datetime(readonly=True, help="In the working hours of the company.")
    is_late = fields.Boolean(string="Answered late", readonly=True)
    reply_until = fields.Datetime(string="The channel accepts replies until", readonly=True)
    line_ids = fields.One2many("assistant.message", "conversation_id", string="Chat", readonly=True)
    last_message_at = fields.Datetime(readonly=True, index=True)
    last_message = fields.Char(readonly=True)
    draft_reply = fields.Text(string="Your reply", copy=False)
    order_ids = fields.One2many("sale.order", "assistant_conversation_id", string="Orders")
    order_count = fields.Integer(compute="_compute_order_count")

    _hub_ref_unique = models.UniqueIndex("(hub_ref)", "This conversation is already in Odoo.")
    _waiting_idx = models.Index("(answer_before) WHERE state = 'waiting' AND is_late IS NOT TRUE")

    @api.depends("channel", "customer_name")
    def _compute_display_name(self):
        channels = dict(self._fields["channel"]._description_selection(self.env))
        for conversation in self:
            name = conversation.customer_name or self.env._("Customer")
            conversation.display_name = f"{name}, {channels.get(conversation.channel, '')}"

    @api.depends("order_ids")
    def _compute_order_count(self):
        for conversation in self:
            conversation.order_count = len(conversation.order_ids)

    # What an operator does

    def action_send(self):
        self.ensure_one()
        text = (self.draft_reply or "").strip()
        if not text:
            raise UserError(self.env._("Write a reply first."))
        if len(text) > MESSAGE_LIMIT:
            raise UserError(self.env._("The reply is longer than %s characters.", MESSAGE_LIMIT))
        if self.reply_until and self.reply_until < fields.Datetime.now():
            raise UserError(
                self.env._("The customer wrote too long ago, and %s no longer accepts a reply. Call them instead.",
                           dict(self._fields["channel"]._description_selection(self.env))[self.channel])
            )
        message = self.env["assistant.message"].sudo().create(
            {
                "hub_ref": str(uuid.uuid4()),
                "conversation_id": self.id,
                "author": "operator",
                "user_id": self.env.user.id,
                "text": text,
                "delivery": "queued",
            }
        )
        self._handled_by_me()
        self.draft_reply = False
        self._tell_hub("operator_message", message=message.hub_ref, text=text, operator=self.env.user.name)

    def action_take_over(self):
        self.ensure_one()
        self._handled_by_me()
        self._tell_hub("take_over", operator=self.env.user.name)

    def action_give_back(self):
        self.ensure_one()
        self.check_access("write")
        self.sudo().write({"state": "assistant", "user_id": False})
        self._tell_hub("give_back")

    def action_close(self):
        self.ensure_one()
        self.check_access("write")
        self.sudo().state = "closed"
        self._tell_hub("close")

    def action_view_orders(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("sale.action_quotations_with_onboarding")
        return {**action, "domain": [("id", "in", self.order_ids.ids)], "context": {"create": False}}

    def _handled_by_me(self):
        self.check_access("write")
        self.sudo().write({"state": "operator", "user_id": self.env.user.id})

    def _tell_hub(self, kind, **payload):
        self.env["commerce.outbox"].emit(self._topic(), kind, {"conversation": self.hub_ref, **payload})

    def _topic(self):
        return f"conversation:{self.hub_ref}"

    @api.autovacuum
    def _gc_old(self):
        """A chat is forgotten a year after its last message. The orders made in it stay."""
        last_day = fields.Datetime.now() - timedelta(days=KEPT_DAYS)
        self.search([("last_message_at", "<", last_day)], limit=1000).unlink()

    # What the hub reports

    @api.model
    @hub_method
    def hub_sync(self, update):
        """Bring a conversation and some of its messages up to date. Repeating it changes nothing."""
        payload = Payload(self.env, update)
        about = payload.nested("conversation")
        hub_ref = about.uuid("id")
        messages = payload.items("messages", 200, required=False)
        conversation = self.search([("hub_ref", "=", hub_ref)])
        if not conversation:
            channel = about.choice("channel", dict(CHANNELS))
            conversation = self.create({"hub_ref": hub_ref, "channel": channel, "revision": -1})
        # An order can get here before its chat, or in the same moment, when neither sees the other.
        orders = self.env["sale.order"].search([("assistant_conversation_ref", "=", hub_ref), ("assistant_conversation_id", "=", False)])
        orders.assistant_conversation_id = conversation
        conversation._apply(about)
        self.env["assistant.message"]._store(conversation, messages)
        conversation._announce()
        return {"id": conversation.id}

    def _apply(self, about):
        values = {"reply_until": about.moment("reply_until", required=False)}
        for field, limit in (("customer_name", 120), ("customer_phone", 20)):
            if text := about.text(field, limit, required=False):
                values[field] = text
        revision = int(about.number("revision", 0, 2**31 - 1))
        state = about.choice("state", dict(STATES))
        # While a button's event is still on its way, the hub's word on the state is older than ours.
        if revision > self.revision and not self._has_waiting_event():
            values |= {"revision": revision, "state": state}
            if state == "waiting" and self.state != "waiting":
                values |= self._waiting_values(about.nested("handoff"))
            elif state != "waiting":
                values |= {"answer_before": False}
        self.write(values)

    def _has_waiting_event(self):
        return bool(self.env["commerce.outbox"].search_count([("topic", "=", self._topic()), ("state", "=", "pending")], limit=1))

    def _waiting_values(self, handoff):
        since = fields.Datetime.to_datetime(handoff.moment("at"))
        return {
            "handoff_reason": handoff.choice("reason", dict(REASONS)),
            "handoff_summary": handoff.text("summary", 2000, required=False),
            "waiting_since": since,
            "answer_before": self._deadline(since),
            "is_late": False,
        }

    @api.model
    def _deadline(self, since):
        minutes = self.env["ir.config_parameter"].sudo().get_int("commerce_assistant.answer_minutes", 15)
        calendar = self.env.company.resource_calendar_id
        planned = calendar and calendar.plan_hours(minutes / 60, since.replace(tzinfo=UTC), compute_leaves=True)
        return planned.astimezone(UTC).replace(tzinfo=None) if planned else since + timedelta(minutes=minutes)

    def _announce(self):
        """Refresh the conversation on the screens where it is open. Only its id goes out."""
        operators = self.env.ref("commerce_assistant.group_operator")
        for conversation in self:
            operators._bus_send("assistant_conversation", {"id": conversation.id})

    @api.model
    def _cron_find_late(self):
        """Tell the hub, once per hand-over, that a customer has waited longer than promised."""
        late = self.search([("state", "=", "waiting"), ("is_late", "=", False), ("answer_before", "<", fields.Datetime.now())])
        for conversation in late:
            conversation.is_late = True
            conversation._tell_hub("handoff_late", waiting_since=fields.Datetime.to_string(conversation.waiting_since))
