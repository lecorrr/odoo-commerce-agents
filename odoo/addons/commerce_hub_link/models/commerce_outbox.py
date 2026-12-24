"""Events for the hub, sent after the transaction that caused them.

A button in Odoo must not wait for another service, and an event must not leave before the change
behind it is committed. So an event is a row written in the same transaction, and a scheduled
action, woken at once, sends it.
"""

import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import timedelta

import requests

from odoo import api, fields, models
from odoo.tools import SQL

_logger = logging.getLogger(__name__)

CRON = "commerce_hub_link.cron_send_events"
RETRY_MINUTES = (1, 2, 5, 15, 60, 180, 360, 720)
TIMEOUT_SECONDS = (3, 10)  # to connect, to answer
# With these the hub asks to come back later. Any other 4xx will not get better by repeating it.
RETRIABLE_4XX = {408, 409, 425, 429}


def sign(secret, timestamp, body):
    """The signature the hub checks: HMAC-SHA256 over the time and the exact bytes sent."""
    return hmac.new(secret.encode(), b"%d." % timestamp + body, hashlib.sha256).hexdigest()


class CommerceOutbox(models.Model):
    _name = "commerce.outbox"
    _description = "Event for the hub"
    _order = "id desc"
    _rec_name = "kind"

    uuid = fields.Char(string="Event ID", required=True, readonly=True, copy=False, default=lambda self: str(uuid.uuid4()))
    topic = fields.Char(required=True, readonly=True, help="Events of one topic are sent one after another.")
    kind = fields.Char(required=True, readonly=True)
    payload = fields.Json(readonly=True)  # Odoo keeps an empty object as NULL
    state = fields.Selection(
        [("pending", "Waiting"), ("sent", "Sent"), ("failed", "Gave up")], required=True, readonly=True, default="pending"
    )
    attempts = fields.Integer(readonly=True)
    next_attempt_at = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    sent_at = fields.Datetime(readonly=True)
    last_error = fields.Char(readonly=True)

    _uuid_unique = models.UniqueIndex("(uuid)")
    _waiting_idx = models.Index("(topic, id) WHERE state = 'pending'")

    @api.private
    def emit(self, topic, kind, payload):
        """Queue an event in the current transaction. A rollback takes the event with it."""
        event = self.sudo().create({"topic": topic, "kind": kind, "payload": payload})
        self.env.ref(CRON).sudo()._trigger()
        return event

    def action_send_again(self):
        self.write({"state": "pending", "attempts": 0, "next_attempt_at": fields.Datetime.now(), "last_error": False})
        self.env.ref(CRON).sudo()._trigger()

    @api.model
    def _connection(self):
        parameters = self.env["ir.config_parameter"].sudo()
        return parameters.get_str("commerce_hub.url").rstrip("/"), parameters.get_str("commerce_hub.secret")

    @api.model
    def _next_event(self):
        """The oldest event that is due and has no earlier one of its topic still waiting."""
        self.flush_model()
        rows = self.env.execute_query(
            SQL(
                """
                SELECT event.id FROM commerce_outbox AS event
                WHERE event.state = 'pending' AND event.next_attempt_at <= %s
                  AND NOT EXISTS (
                    SELECT 1 FROM commerce_outbox AS earlier
                    WHERE earlier.topic = event.topic AND earlier.state = 'pending' AND earlier.id < event.id
                  )
                ORDER BY event.id LIMIT 1 FOR UPDATE SKIP LOCKED
                """,
                fields.Datetime.now(),
            )
        )
        return self.browse(rows[0][0] if rows else None)

    @api.model
    def _cron_send(self):
        url, secret = self._connection()
        if not url or not secret:
            _logger.info("The hub is not set up, so its events wait")
            return
        while event := self._next_event():
            event._send(url, secret)
            if not self.env["ir.cron"]._commit_progress(1):
                break

    def _send(self, url, secret):
        self.ensure_one()
        body = json.dumps({"id": self.uuid, "kind": self.kind, "payload": self.payload or {}}, ensure_ascii=False).encode()
        now = int(time.time())
        headers = {
            "Content-Type": "application/json",
            "X-Commerce-Signature": f"t={now},v1={sign(secret, now, body)}",
        }
        try:
            response = requests.post(f"{url}/hooks/odoo", data=body, headers=headers, timeout=TIMEOUT_SECONDS)
        except requests.RequestException as error:
            self._postpone(type(error).__name__)
            return
        if response.ok:
            self.write({"state": "sent", "sent_at": fields.Datetime.now(), "last_error": False})
        elif 400 <= response.status_code < 500 and response.status_code not in RETRIABLE_4XX:
            self._give_up(f"HTTP {response.status_code}: {response.text[:200]}")
        else:
            self._postpone(f"HTTP {response.status_code}")

    def _postpone(self, reason):
        if self.attempts >= len(RETRY_MINUTES):
            self._give_up(reason)
            return
        due = fields.Datetime.now() + timedelta(minutes=RETRY_MINUTES[self.attempts])
        self.write({"attempts": self.attempts + 1, "next_attempt_at": due, "last_error": reason})
        self.env.ref(CRON).sudo()._trigger(due)

    def _give_up(self, reason):
        _logger.error("Event %s (%s) was not delivered to the hub: %s", self.uuid, self.kind, reason)
        self.write({"state": "failed", "last_error": reason})

    @api.autovacuum
    def _gc_sent(self):
        """Sent events are kept for 30 days."""
        self.search([("state", "=", "sent"), ("sent_at", "<", fields.Datetime.now() - timedelta(days=30))], limit=5000).unlink()
