from odoo.exceptions import AccessError, ConcurrencyError, ValidationError
from odoo.tests import new_test_user
from odoo.tools import mute_logger

from odoo.addons.commerce_hub_link.access import Payload, automation_method, hub_method

from .common import HubCase


class Probe:
    """The smallest thing with an environment and one method for the hub."""

    def __init__(self, env):
        self.env = env

    def sudo(self):
        return Probe(self.env(su=True))

    def with_context(self, context):
        return Probe(self.env(context=context))

    @hub_method
    def answer(self, value):
        return self.env.su, value

    @hub_method
    def surroundings(self):
        return self.env.context

    @hub_method
    def store_twice(self):
        for _ in range(2):
            self.env["res.users"].create({"name": "Twin", "login": "twin"})

    @automation_method
    def count(self):
        return self.env.su


class TestAccess(HubCase):
    def test_the_hub_may_call_and_the_method_then_has_full_rights(self):
        self.assertEqual(Probe(self.hub_env).answer(7), (True, 7))

    def test_a_method_works_in_the_language_of_the_account_and_not_with_the_context_of_the_caller(self):
        self.env["res.lang"]._activate_lang("uk_UA")
        self.hub_user.lang = "uk_UA"
        sent = {"lang": "en_US", "default_state": "sale"}
        context = Probe(self.hub_env(context=sent)).surroundings()
        self.assertEqual(context["lang"], "uk_UA")
        self.assertNotIn("default_state", context)

    def test_a_name_that_json_2_keeps_for_itself_is_noticed_at_once(self):
        with self.assertRaisesRegex(TypeError, "taken needs another name for ids"):

            @hub_method
            def taken(self, ids):
                return ids

    def test_a_sales_person_may_not_call_a_method_of_the_hub(self):
        seller = new_test_user(self.env, "seller", groups="base.group_user")
        with self.assertRaisesRegex(AccessError, "answer is for an integration account only"):
            Probe(self.env(user=seller)).answer(7)

    def test_the_hub_and_the_automations_have_separate_doors(self):
        self.assertTrue(Probe(self.automation_env).count())
        with self.assertRaises(AccessError):
            Probe(self.automation_env).answer(7)
        with self.assertRaises(AccessError):
            Probe(self.hub_env).count()

    def test_a_row_that_somebody_stored_meanwhile_is_no_refusal(self):
        """Odoo begins a transaction again when it ends with this error, and then the row is seen."""
        with mute_logger("odoo.sql_db"), self.assertRaisesRegex(ConcurrencyError, "store_twice"), self.env.cr.savepoint():
            Probe(self.hub_env).store_twice()

    def test_the_hub_account_reads_nothing_by_itself(self):
        partner = self.env["res.partner"].create({"name": "Olena", "phone": "+380670000001"})
        self.assertFalse(self.hub_env["res.partner"].search([("id", "=", partner.id)]))
        for model in ("commerce.outbox", "ir.config_parameter", "ir.cron"):
            with self.subTest(model=model), self.assertRaises(AccessError):
                self.hub_env[model].search([])

    def test_the_hub_account_is_not_an_internal_user(self):
        self.assertFalse(self.hub_user._is_internal())


class TestPayload(HubCase):
    def refused(self, message, reader):
        with self.assertRaisesRegex(ValidationError, message):
            reader()

    def test_a_wrong_value_is_named_by_its_path(self):
        payload = Payload(self.env, {"items": [{"sku": "A"}, {"sku": 5}]})
        self.refused(r"payload\.items\[1\]\.sku must be a text", lambda: payload.items("items", 10)[1].text("sku"))

    def test_limits(self):
        payload = Payload(self.env, {"name": "x" * 11, "many": [{}] * 3, "price": -1, "flag": True, "when": "2026-12-24T10:00"})
        self.refused("1 to 10 characters", lambda: payload.text("name", 10))
        self.refused("1 to 2 objects", lambda: payload.items("many", 2))
        self.refused("from 0 to 5", lambda: payload.number("price", 0, 5))
        self.refused("from 0 to 5", lambda: payload.number("flag", 0, 5))
        self.refused("a time in UTC", lambda: payload.moment("when"))
        self.refused("a UUID", lambda: payload.uuid("name"))
        self.refused("one of: a, b", lambda: payload.choice("name", {"a", "b"}))

    def test_a_text_of_a_stranger_is_cut_and_not_refused(self):
        payload = Payload(self.env, {"comment": "  Подзвоніть ввечері  ", "blank": " \n"})
        self.assertEqual(payload.text("comment", 10, cut=True), "Подзвоніть")
        self.assertEqual(payload.text("comment", 100), "Подзвоніть ввечері")
        self.assertEqual(payload.text("blank", 10, required=False), "")
        self.refused("a text of 1 to 10 characters", lambda: payload.text("blank", 10, cut=True))

    def test_what_may_be_missing(self):
        payload = Payload(self.env, {})
        self.assertEqual(payload.text("name", required=False), "")
        self.assertEqual(payload.items("lines", 5, required=False), [])
        self.assertIsNone(payload.number("price", 0, 5, required=False))
        self.assertIsNone(payload.nested("customer", required=False))
        self.refused("must be an object", lambda: Payload(self.env, []))
