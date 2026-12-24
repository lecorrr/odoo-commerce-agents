import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, ConcurrencyError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import AssistantCase


@tagged("post_install", "-at_install")
class TestConversation(AssistantCase):
    def test_a_chat_arrives_and_a_repeated_report_changes_nothing(self):
        messages = [self.message(text="Є намет на двох?"), self.message("assistant", "Так, 4200 грн")]
        conversation = self.sync(messages=messages)
        again = self.sync(conversation, messages=messages, revision=1)
        self.assertEqual(again, conversation)
        self.assertEqual(conversation.line_ids.mapped("text"), ["Є намет на двох?", "Так, 4200 грн"])
        self.assertEqual((conversation.last_message, conversation.display_name), ("Так, 4200 грн", "Олена, Telegram"))

    def test_a_chat_that_somebody_stored_meanwhile_is_no_refusal(self):
        conversation = self.sync()
        sees_nothing = patch.object(self.registry["assistant.conversation"], "search", lambda chats, *args, **more: chats.browse())
        with sees_nothing, mute_logger("odoo.sql_db"), self.assertRaises(ConcurrencyError), self.env.cr.savepoint():
            self.sync(conversation)

    def test_an_order_stored_in_the_same_moment_joins_its_chat_later(self):
        conversation = self.sync()
        order = self.quotation(conversation)
        order.assistant_conversation_id = False
        self.sync(conversation)
        self.assertEqual(conversation.order_ids, order)

    def test_the_delivery_of_a_message_is_corrected_later_and_its_words_are_not(self):
        message = self.message("assistant", delivery="queued")
        conversation = self.sync(messages=[message])
        self.sync(conversation, messages=[{**message, "text": "інший текст", "delivery": "failed", "error": "blocked by the customer"}])
        line = conversation.line_ids
        self.assertEqual((line.delivery, line.delivery_error, line.text), ("failed", "blocked by the customer", "Добрий день"))

    def test_a_long_reply_is_shown_in_the_parts_that_were_sent(self):
        whole = self.message("operator", "Перша частина. Друга частина.", "queued")
        conversation = self.sync(messages=[whole])
        first = {**whole, "text": "Перша частина.", "delivery": "sent"}
        second = self.message("operator", "Друга частина.")
        self.sync(conversation, [first, second])
        self.assertEqual(conversation.line_ids.mapped("text"), ["Перша частина.", "Друга частина."])

    def test_a_report_that_overtook_a_newer_one_does_not_move_the_state(self):
        conversation = self.sync(revision=5, state="operator")
        self.sync(conversation, revision=4, state="assistant")
        self.assertEqual((conversation.state, conversation.revision), ("operator", 5))

    def test_a_button_wins_over_a_report_sent_before_the_hub_heard_of_it(self):
        conversation = self.sync()
        conversation.with_user(self.operator).action_take_over()
        self.sync(conversation, state="assistant")
        self.assertEqual(conversation.state, "operator")
        self.events("take_over").state = "sent"
        self.sync(conversation, revision=7, state="assistant")
        self.assertEqual(conversation.state, "assistant")

    def test_a_reply_of_an_operator_goes_to_the_hub_and_silences_the_assistant(self):
        conversation = self.waiting()
        mine = conversation.with_user(self.operator)
        mine.draft_reply = "  Вітаю! Замінимо намет безкоштовно.  "
        mine.action_send()
        self.assertEqual((conversation.state, conversation.user_id, conversation.draft_reply), ("operator", self.operator, False))
        line = conversation.line_ids
        self.assertEqual((line.author, line.delivery, line.text), ("operator", "queued", "Вітаю! Замінимо намет безкоштовно."))
        event = self.events("operator_message")
        self.assertEqual(event.topic, f"conversation:{conversation.hub_ref}")
        self.assertEqual(
            event.payload, {"conversation": conversation.hub_ref, "message": line.hub_ref, "text": line.text, "operator": "Ірина"}
        )

    def test_a_reply_that_cannot_arrive_is_refused_at_once(self):
        conversation = self.sync(channel="instagram", reply_until=self.utc(hours=-1)).with_user(self.operator)
        for draft, message in ((" ", "Write a reply first"), ("а" * 4097, "longer than 4096"), ("Вітаю", "Instagram no longer accepts")):
            conversation.draft_reply = draft
            with self.subTest(message=message), self.assertRaisesRegex(UserError, message):
                conversation.action_send()
        self.assertFalse(self.events())

    def test_giving_back_and_closing(self):
        conversation = self.waiting().with_user(self.operator)
        conversation.action_give_back()
        self.assertEqual((conversation.state, conversation.user_id.id), ("assistant", False))
        conversation.action_close()
        self.assertEqual(conversation.state, "closed")
        self.assertEqual(self.events().mapped("kind"), ["give_back", "close"])

    def test_the_time_to_answer_runs_in_working_hours(self):
        self.env.company.tz = "Europe/Kyiv"
        self.env.company.resource_calendar_id = self.env["resource.calendar"].create(
            {"name": "Склад", "attendance_ids": [
                (0, 0, {"dayofweek": str(day), "hour_from": 9, "hour_to": 18}) for day in range(5)
            ]}
        )
        # Friday 17:50 in Kyiv, ten working minutes are left. The other five are on Monday from 9:00.
        conversation = self.waiting(at="2026-12-11 15:50:00")
        self.assertEqual(conversation.answer_before, datetime(2026, 12, 14, 7, 5))

    def test_a_late_answer_is_reported_once(self):
        with freeze_time("2026-12-10 10:00:00"):
            conversation = self.waiting(at="2026-12-10 10:00:00")
            conversation.answer_before = datetime(2026, 12, 10, 10, 15)
        with freeze_time("2026-12-10 10:14:00"):
            self.env["assistant.conversation"]._cron_find_late()
            self.assertFalse(self.events("handoff_late"))
        with freeze_time("2026-12-10 10:16:00"):
            self.env["assistant.conversation"]._cron_find_late()
            self.env["assistant.conversation"]._cron_find_late()
        self.assertEqual(self.events("handoff_late").payload["waiting_since"], "2026-12-10 10:00:00")
        self.assertTrue(conversation.is_late)

    def test_nonsense_from_the_hub_is_refused_with_its_place(self):
        good = self.message()
        for changes, message in (
            ({"state": "sleeping"}, "conversation.state"),
            ({"id": "1; DROP TABLE"}, "conversation.id"),
            ({"messages": [good, {**good, "author": "admin"}]}, r"messages\[1\].author"),
            ({"state": "waiting", "handoff": {"reason": "because", "at": self.utc()}}, "handoff.reason"),
        ):
            messages = changes.pop("messages", [])
            with self.subTest(message=message), self.assertRaisesRegex(ValidationError, message), self.env.cr.savepoint():
                self.sync(messages=messages, **changes)

    def test_a_chat_is_forgotten_after_a_year_and_its_order_is_not(self):
        old, recent = self.sync(messages=[self.message()]), self.sync(messages=[self.message()])
        order = self.env["sale.order"].create({"partner_id": self.env.user.partner_id.id, "assistant_conversation_id": old.id})
        now = fields.Datetime.now()
        old.last_message_at, recent.last_message_at = now - timedelta(days=366), now - timedelta(days=364)
        self.env["assistant.conversation"]._gc_old()
        self.assertEqual((old.exists() | recent.exists(), order.exists()), (recent, order))
        self.assertFalse(self.env["assistant.message"].search([("conversation_id", "=", old.id)]))

    def test_who_reads_the_chats(self):
        conversation = self.sync(messages=[self.message()])
        self.assertEqual(conversation.with_user(self.operator).line_ids.text, "Добрий день")
        for user in (self.seller, self.hub_user):
            with self.subTest(user=user.name), self.assertRaises(AccessError):
                conversation.with_user(user).read(["customer_name"])
        portal = new_test_user(self.env, "customer", groups="base.group_portal")
        for user in (self.seller, self.hub_user, self.automation_env.user, portal):
            for button in ("action_take_over", "action_give_back", "action_close", "action_send"):
                with self.subTest(user=user.name, button=button), self.assertRaises(AccessError):
                    getattr(conversation.with_user(user), button)()
        self.assertEqual((conversation.state, len(self.events())), ("assistant", 0))
        with self.assertRaises(AccessError):
            conversation.line_ids.with_user(self.operator).text = "Я цього не писав"
        with self.assertRaises(AccessError):
            self.env(user=self.operator)["assistant.conversation"].hub_sync({"conversation": {"id": str(uuid.uuid4())}})
