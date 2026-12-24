import hashlib
import hmac
import json
from datetime import timedelta
from unittest.mock import Mock, patch

import requests

from odoo import fields
from odoo.modules.neutralize import neutralize_database
from odoo.tests import tagged

from .common import HubCase

POST = "odoo.addons.commerce_hub_link.models.commerce_outbox.requests.post"


def reply(status, text=""):
    return Mock(ok=200 <= status < 300, status_code=status, text=text)


@tagged("post_install", "-at_install")
class TestOutbox(HubCase):
    def setUp(self):
        super().setUp()
        self.env["commerce.outbox"].search([]).unlink()

    def send(self, *replies):
        """Run the scheduled action against a hub that gives these replies; return the calls."""
        with self.enter_registry_test_mode(), patch(POST, side_effect=list(replies)) as post:
            self.env.ref("commerce_hub_link.cron_send_events").method_direct_trigger()
        self.env.invalidate_all()
        return post.call_args_list

    def test_an_event_is_signed_over_the_bytes_that_are_sent(self):
        event = self.env["commerce.outbox"].emit("conversation:1", "operator_message", {"text": "Вітаю"})
        call = self.send(reply(200))[0]
        body = call.kwargs["data"]
        self.assertEqual(json.loads(body), {"id": event.uuid, "kind": "operator_message", "payload": {"text": "Вітаю"}})
        stamp, signature = (part.split("=")[1] for part in call.kwargs["headers"]["X-Commerce-Signature"].split(","))
        expected = hmac.new(b"a-secret-for-tests", stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        self.assertEqual(signature, expected)
        self.assertEqual(call.args[0], "http://hub.test/hooks/odoo")
        self.assertEqual(event.state, "sent")

    def test_a_copy_of_the_shop_says_nothing_to_the_hub(self):
        event = self.env["commerce.outbox"].emit("conversation:1", "operator_message", {"text": "Вітаю"})
        self.env.flush_all()
        neutralize_database(self.env.cr)
        self.env.invalidate_all()
        self.env.transaction.invalidate_ormcache("stable")  # where the parameters are kept
        self.assertEqual(self.env["commerce.outbox"]._connection(), ("", ""))
        self.assertEqual(event.state, "failed")

    def test_a_failure_holds_back_its_own_topic_only(self):
        outbox = self.env["commerce.outbox"]
        first = outbox.emit("conversation:1", "a", {})
        second = outbox.emit("conversation:1", "b", {})
        other = outbox.emit("conversation:2", "c", {})
        self.send(reply(503), reply(200))
        self.assertEqual((first.state, second.state, other.state), ("pending", "pending", "sent"))
        self.assertEqual((first.attempts, first.last_error, second.attempts), (1, "HTTP 503", 0))
        first.next_attempt_at = fields.Datetime.now() - timedelta(seconds=1)
        calls = self.send(reply(200), reply(200))
        self.assertEqual([json.loads(call.kwargs["data"])["kind"] for call in calls], ["a", "b"])

    def test_a_refusal_is_final_and_lets_the_next_event_through(self):
        outbox = self.env["commerce.outbox"]
        refused, following = outbox.emit("t", "a", {}), outbox.emit("t", "b", {})
        with self.assertLogs("odoo.addons.commerce_hub_link.models.commerce_outbox", "ERROR"):
            self.send(reply(422, "unknown kind"), reply(200))
        self.assertEqual((refused.state, refused.last_error), ("failed", "HTTP 422: unknown kind"))
        self.assertEqual(following.state, "sent")
        refused.action_send_again()
        self.send(reply(200))
        self.assertEqual(refused.state, "sent")

    def test_the_hub_being_busy_is_not_a_refusal(self):
        event = self.env["commerce.outbox"].emit("t", "a", {})
        self.send(reply(429))
        self.assertEqual((event.state, event.attempts), ("pending", 1))

    def test_it_gives_up_after_the_last_delay(self):
        event = self.env["commerce.outbox"].emit("t", "a", {})
        event.attempts = 8
        with self.assertLogs("odoo.addons.commerce_hub_link.models.commerce_outbox", "ERROR"):
            self.send(requests.ConnectTimeout())
        self.assertEqual((event.state, event.last_error), ("failed", "ConnectTimeout"))

    def test_events_wait_until_the_hub_is_set_up(self):
        self.env["ir.config_parameter"].sudo().set_str("commerce_hub.url", "")
        event = self.env["commerce.outbox"].emit("t", "a", {})
        self.assertEqual(self.send(), [])
        self.assertEqual((event.state, event.attempts), ("pending", 0))
