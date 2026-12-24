import logging

from odoo import api, models
from odoo.exceptions import UserError

from odoo.addons.commerce_hub_link.access import Payload, hub_method
from odoo.addons.delivery_novaposhta.client import NovaPoshtaError

_logger = logging.getLogger(__name__)


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    @api.model
    @hub_method
    def hub_cities(self, query):
        if not self.env["sale.order"]._assistant_carrier():
            # An empty answer would mean «there is no such city», and the customer would hear it.
            raise UserError(self.env._("The shop has no delivery by Nova Poshta yet."))
        cities = self.env["novaposhta.city"].find(Payload(self.env, {"query": query}).text("query", 80))
        return [{"ref": city.ref, "name": city.name, "area": city.area or "", "kind": city.kind or ""} for city in cities]

    @api.model
    @hub_method
    def hub_branches(self, city_ref, query=""):
        payload = Payload(self.env, {"city_ref": city_ref, "query": query}, "branches")
        city = self.env["novaposhta.city"].search([("ref", "=", payload.text("city_ref", 64))])
        found = self.env["novaposhta.branch"].find(city, payload.text("query", 120, required=False)) if city else []
        return [
            {"ref": b.ref, "number": b.number, "name": b.name, "kind": b.kind, "max_weight": b.max_weight or None} for b in found
        ]

    @api.model
    @hub_method
    def hub_delivery_price(self, request):
        """What Nova Poshta takes for these goods, and who pays it. A refusal comes with its reason.

        Nova Poshta that does not answer, or is not set up yet, is no refusal. It charges for the
        parcel that it gets, whatever was said before, so an order does not wait for a forecast.
        """
        payload = Payload(self.env, request, "request")
        carrier = self.env["sale.order"]._assistant_carrier()
        city = self.env["novaposhta.city"].search([("ref", "=", payload.text("city_ref", 64))])
        branch = self.env["novaposhta.branch"]
        if ref := payload.text("branch_ref", 64, required=False):
            branch = branch.search([("ref", "=", ref), ("city_id", "=", city.id)])
        weight = value = 0.0
        for line in payload.items("lines", 50):
            product = self.env["product.product"]._assistant_by_sku(line.text("sku", 64))
            quantity = int(line.number("quantity", 1, 999))
            weight += product.weight * quantity
            value += product.lst_price * quantity
        try:
            rate = carrier._novaposhta_rate(city, branch, weight, value)
        except NovaPoshtaError as error:
            _logger.warning("A delivery without its price: %s", error)
            answer = {"price": None, "arrives_on": None, "reason": self.env._("Nova Poshta does not name its price right now.")}
        except UserError as error:
            return {"available": False, "reason": str(error)}
        else:
            answer = {"price": f"{rate['price']:.2f}", "arrives_on": rate["arrives_on"] or None}
        is_paid_by_shop = carrier._novaposhta_is_free(value) or carrier.novaposhta_payer == "Sender"
        return {"available": True, "paid_by_shop": is_paid_by_shop, **answer}
