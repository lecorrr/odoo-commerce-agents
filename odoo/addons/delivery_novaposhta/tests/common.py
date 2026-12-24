"""A shop that ships with Nova Poshta, and a Nova Poshta that answers from a script."""

from unittest.mock import patch

from odoo.tests import TransactionCase

from odoo.addons.delivery_novaposhta.client import NovaPoshtaClient


class NovaPoshtaCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kyiv, cls.lviv = cls.env["novaposhta.city"].create(
            [
                {"ref": "city-kyiv", "name": "Київ", "area": "Київська", "kind": "місто"},
                {"ref": "city-lviv", "name": "Львів", "area": "Львівська", "kind": "місто"},
            ]
        )
        cls.warehouse, cls.branch, cls.locker = cls.env["novaposhta.branch"].create(
            [
                {"ref": "kyiv-1", "city_id": cls.kyiv.id, "number": "1", "name": "Відділення №1: вул. Пирогівський шлях, 135"},
                {"ref": "lviv-5", "city_id": cls.lviv.id, "number": "5", "name": "Відділення №5 (до 30 кг): вул. Городоцька, 120", "max_weight": 30},
                {"ref": "lviv-26005", "city_id": cls.lviv.id, "number": "26005", "name": "Поштомат №26005: просп. Чорновола, 67", "kind": "locker", "max_weight": 20},
            ]
        )
        cls.carrier = cls.env["delivery.carrier"].create(
            {
                "name": "Нова пошта",
                "delivery_type": "novaposhta",
                "product_id": cls.env.ref("delivery_novaposhta.product_delivery_novaposhta").id,
                "novaposhta_api_key": "test-key",
                "novaposhta_sender_ref": "sender",
                "novaposhta_sender_contact_ref": "sender-contact",
                "novaposhta_sender_phone": "0441112233",
                "novaposhta_sender_city_id": cls.kyiv.id,
                "novaposhta_sender_branch_id": cls.warehouse.id,
            }
        )
        cls.tent = cls.env["product.product"].create(
            {"name": "Намет", "default_code": "TENT-2", "type": "consu", "weight": 2.4, "list_price": 4200, "taxes_id": False}
        )

    def nova_poshta(self, answers):
        """Answer each method from a dict: a list, or a function of the properties. Records the calls."""
        self.calls = calls = []

        def call(client, model, method, **properties):
            calls.append((method, properties))
            if method not in answers:
                raise AssertionError(f"unexpected call: {method}")
            answer = answers[method]
            return answer(properties) if callable(answer) else answer

        return patch.object(NovaPoshtaClient, "call", call)

    def called(self, method):
        return [properties for name, properties in self.calls if name == method]
