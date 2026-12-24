"""Shared by the tests of every module that talks to the hub."""

from datetime import timedelta

from odoo import Command, fields
from odoo.tests import TransactionCase


class HubCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The tests read the messages as the code has them, whatever the language of the database.
        cls.env["res.lang"]._activate_lang("en_US")
        parameters = cls.env["ir.config_parameter"].sudo()
        parameters.set_str("commerce_hub.url", "http://hub.test")
        parameters.set_str("commerce_hub.secret", "a-secret-for-tests")
        cls.hub_user = cls.account("hub", "commerce_hub_link.group_hub_account")
        cls.hub_env = cls.env(user=cls.hub_user)
        cls.automation_env = cls.env(user=cls.account("n8n", "commerce_hub_link.group_automation_account"))

    @classmethod
    def account(cls, login, group):
        groups = [cls.env.ref("base.group_portal").id, cls.env.ref(group).id]
        return cls.env["res.users"].create(
            {"name": login, "login": f"{login}-account", "group_ids": [Command.set(groups)], "lang": "en_US"}
        )

    def events(self, kind=None):
        """Events queued so far, oldest first."""
        domain = [("kind", "=", kind)] if kind else []
        return self.env["commerce.outbox"].search(domain, order="id")

    @classmethod
    def utc(cls, **delta):
        return fields.Datetime.to_string(fields.Datetime.now() + timedelta(**delta))
