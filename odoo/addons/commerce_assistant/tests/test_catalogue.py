from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from odoo.addons.delivery_novaposhta.client import NovaPoshtaClient, NovaPoshtaError

from .common import AssistantCase


@tagged("post_install", "-at_install")
class TestCatalogue(AssistantCase):
    def pages(self, **arguments):
        after, rows = 0, []
        while after is not None:
            page = self.hub_env["product.product"].hub_catalogue(after_id=after, limit=2, **arguments)
            self.assertLessEqual(len(page["rows"]), 2)
            rows += page["rows"]
            after = page["next_id"]
        return {row["sku"]: row for row in rows}

    def test_the_catalogue_comes_in_pages_and_without_prices(self):
        colour = self.env["product.attribute"].create({"name": "Колір", "value_ids": [Command.create({"name": n}) for n in ("зелений", "синій")]})
        size = self.env["product.attribute"].create({"name": "Обʼєм", "value_ids": [Command.create({"name": "60 л"})]})
        template = self.env["product.template"].create(
            {"name": "Рюкзак", "type": "consu", "attribute_line_ids": [
                Command.create({"attribute_id": a.id, "value_ids": [Command.set(a.value_ids.ids)]}) for a in (colour, size)
            ]}
        )
        for number, variant in enumerate(template.product_variant_ids):
            variant.default_code = f"PACK-{number}"
        cards = self.pages()
        self.assertEqual(cards["PACK-0"]["attributes"], {"Колір": "зелений", "Обʼєм": "60 л"})
        self.assertEqual(cards["PACK-0"]["group"], cards["PACK-1"]["group"])
        self.assertEqual(cards["TENT-2"]["description"], "Двомісний, 2,4 кг")
        self.assertEqual(set(cards["TENT-2"]), {"sku", "group", "name", "category", "description", "attributes", "active"})

    def test_a_product_that_left_the_shop_is_reported_as_inactive(self):
        self.tent.active = False
        self.stove.sale_ok = False
        cards = self.pages()
        self.assertEqual((cards["TENT-2"]["active"], cards["STOVE-1"]["active"]), (False, False))

    def test_only_changes_after_a_moment(self):
        self.assertEqual(self.pages(changed_since="2999-01-01 00:00:00"), {})
        self.assertIn("TENT-2", self.pages(changed_since=self.utc(hours=-1)))

    def test_price_and_stock_are_of_this_second(self):
        ask = self.hub_env["product.product"].hub_offers
        offers = {offer["sku"]: offer for offer in ask(["TENT-2", "STOVE-1", "NO-SUCH"])}
        self.assertEqual(set(offers), {"TENT-2", "STOVE-1"})
        self.assertEqual((offers["TENT-2"]["price"], offers["TENT-2"]["available"]), ("4200.00", 5))
        self.order().action_confirm()
        self.tent.list_price = 3990
        after = ask(["TENT-2"])[0]
        self.assertEqual((after["price"], after["available"]), ("3990.00", 4))

    def test_what_has_no_price_yet_is_not_offered_for_nothing(self):
        self.stove.list_price = 0
        offers = self.hub_env["product.product"].hub_offers(["STOVE-1", "TENT-2"])
        self.assertEqual([offer["sku"] for offer in offers], ["TENT-2"])

    def test_articles_and_the_ones_taken_back(self):
        article = self.env["assistant.article"].create({"name": "Обмін", "topic": "returns", "body": "## Строк\n14 днів"})
        rows = {row["id"]: row for row in self.hub_env["assistant.article"].hub_articles()["rows"]}
        self.assertEqual(rows[article.id], {"id": article.id, "title": "Обмін", "topic": "returns", "text": "## Строк\n14 днів", "active": True})
        article.active = False
        changed = self.hub_env["assistant.article"].hub_articles(changed_since=self.utc(minutes=-5))["rows"]
        self.assertIn((article.id, False), [(row["id"], row["active"]) for row in changed])
        self.assertEqual(self.hub_env["assistant.article"].hub_articles(changed_since="2999-01-01 00:00:00")["rows"], [])

    def test_an_article_is_archived_and_not_deleted(self):
        editor = new_test_user(self.env, "editor", groups="commerce_assistant.group_editor")
        article = self.env["assistant.article"].with_user(editor).create({"name": "Обмін", "topic": "returns", "body": "14 днів"})
        article.active = False
        with self.assertRaises(AccessError):
            article.unlink()

    def test_a_shop_without_nova_poshta_does_not_deny_that_lviv_exists(self):
        self.carrier.active = False
        with self.assertRaisesRegex(UserError, "no delivery by Nova Poshta"):
            self.hub_env["delivery.carrier"].hub_cities("Львів")

    def test_trouble_with_nova_poshta_is_no_refusal(self):
        """An order goes on without the price of its delivery, and customers do not read why."""
        request = {"city_ref": "city-lviv", "branch_ref": "lviv-5", "lines": [{"sku": "TENT-2", "quantity": 1}]}
        self.carrier.write({"free_over": True, "amount": 3000})
        silence = patch.object(NovaPoshtaClient, "call", side_effect=NovaPoshtaError("API key expired"))
        for trouble, setting in ("no answer", {}), ("no key", {"novaposhta_api_key": False}), ("no sender", {"novaposhta_sender_city_id": False}):
            with self.subTest(trouble), silence:
                self.carrier.write(setting)
                answer = self.hub_env["delivery.carrier"].hub_delivery_price(request)
                self.assertEqual((answer["available"], answer["price"], answer["paid_by_shop"]), (True, None, True))
                self.assertEqual(answer["reason"], "Nova Poshta does not name its price right now.")

    def test_the_price_of_a_delivery(self):
        carriers = self.hub_env["delivery.carrier"]
        self.assertEqual(carriers.hub_cities("м. Львів")[0]["ref"], "city-lviv")
        self.assertEqual([b["ref"] for b in carriers.hub_branches("city-lviv", "поштомат на Чорновола")], ["lviv-26005"])
        self.assertEqual(carriers.hub_branches("city-nowhere"), [])
        self.assertEqual(carriers.hub_cities("Атлантида"), [])
        request = {"city_ref": "city-lviv", "branch_ref": "lviv-5", "lines": [{"sku": "TENT-2", "quantity": 1}]}
        answers = {"getDocumentPrice": [{"Cost": 95}], "getDocumentDeliveryDate": [{"date": "2026-12-27 00:00:00.000000"}]}
        with self.nova_poshta(answers):
            self.assertEqual(
                carriers.hub_delivery_price(request),
                {"available": True, "price": "95.00", "paid_by_shop": False, "arrives_on": "2026-12-27"},
            )
            self.carrier.write({"free_over": True, "amount": 3000})
            self.assertTrue(carriers.hub_delivery_price(request)["paid_by_shop"])
            heavy = {**request, "branch_ref": "lviv-26005", "lines": [{"sku": "TENT-2", "quantity": 10}]}
            self.assertIn("up to 20 kg", carriers.hub_delivery_price(heavy)["reason"])
            with self.assertRaises(ValidationError):
                carriers.hub_delivery_price({**request, "lines": [{"sku": "NO-SUCH", "quantity": 1}]})
