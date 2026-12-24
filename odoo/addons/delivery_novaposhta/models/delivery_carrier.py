from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.phone_validation.tools import phone_validation

from ..client import NovaPoshtaClient, NovaPoshtaError

LIGHTEST_KG = 0.1
LOOKED_BACK = timedelta(days=30)


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    delivery_type = fields.Selection(
        selection_add=[("novaposhta", "Nova Poshta")], ondelete={"novaposhta": "set default"}
    )
    novaposhta_api_key = fields.Char(string="API key", groups="base.group_system", copy=False)
    novaposhta_sender_ref = fields.Char(string="Sender", copy=False)
    novaposhta_sender_contact_ref = fields.Char(string="Sender's contact person", copy=False)
    novaposhta_sender_phone = fields.Char(string="Sender's phone")
    novaposhta_sender_city_id = fields.Many2one("novaposhta.city", string="Sent from")
    novaposhta_sender_branch_id = fields.Many2one(
        "novaposhta.branch", string="Sent from branch", domain="[('city_id', '=', novaposhta_sender_city_id)]"
    )
    novaposhta_payer = fields.Selection(
        [("Recipient", "Recipient"), ("Sender", "Sender")], string="Delivery is paid by", default="Recipient"
    )
    novaposhta_description = fields.Char(string="Contents of parcels", default="Товари")

    @api.depends("delivery_type")
    def _compute_supports_cash_on_delivery(self):
        super()._compute_supports_cash_on_delivery()
        self.filtered(lambda c: c.delivery_type == "novaposhta").supports_cash_on_delivery = True

    def _novaposhta_client(self):
        self.ensure_one()
        key = self.sudo().novaposhta_api_key
        if not key:
            raise NovaPoshtaError(self.env._("Enter the API key of Nova Poshta in the delivery method «%s».", self.name))
        return NovaPoshtaClient(self.env, self.env["ir.config_parameter"].sudo().get_str("delivery_novaposhta.url"), key)

    def action_novaposhta_load_sender(self):
        """Take the sender and its contact person from the account that the key belongs to."""
        self.ensure_one()
        self.check_access("write")
        client = self._novaposhta_client()
        senders = client.call("Counterparty", "getCounterparties", CounterpartyProperty="Sender", Page="1")
        if not senders:
            raise UserError(self.env._("The account of this key has no sender."))
        people = client.call("Counterparty", "getCounterpartyContactPersons", Ref=senders[0]["Ref"], Page="1")
        if not people:
            raise UserError(self.env._("The sender %s has no contact person.", senders[0]["Description"]))
        self.write(
            {
                "novaposhta_sender_ref": senders[0]["Ref"],
                "novaposhta_sender_contact_ref": people[0]["Ref"],
                "novaposhta_sender_phone": people[0]["Phones"],
            }
        )

    # The four methods that Odoo asks of a shipping provider

    def novaposhta_rate_shipment(self, order):
        self.ensure_one()
        weight, value = order._novaposhta_goods()
        try:
            return self._novaposhta_rate(order.novaposhta_city_id, order.novaposhta_branch_id, weight, value)
        except UserError as error:
            return {"success": False, "price": 0.0, "error_message": str(error), "warning_message": False}

    def _novaposhta_rate(self, city, branch, weight, value):
        if not city:
            raise UserError(self.env._("Choose the recipient's city in the order."))
        if not self.novaposhta_sender_city_id:
            raise NovaPoshtaError(self.env._("Set where parcels are sent from in the delivery method «%s».", self.name))
        self._novaposhta_check_weight(branch, weight)
        client = self._novaposhta_client()
        route = {
            "CitySender": self.novaposhta_sender_city_id.ref,
            "CityRecipient": city.ref,
            "ServiceType": self._novaposhta_service(branch),
        }
        price = client.call(
            "InternetDocument",
            "getDocumentPrice",
            **route,
            Weight=self._novaposhta_weight(weight),
            Cost=str(round(value)),
            CargoType="Parcel",
            SeatsAmount="1",
        )
        arrival = client.call("InternetDocument", "getDocumentDeliveryDate", **route)
        return {
            "success": True,
            "price": float(price[0]["Cost"]),
            "error_message": False,
            "warning_message": False,
            "arrives_on": self._novaposhta_arrival(arrival),
        }

    def novaposhta_send_shipping(self, pickings):
        return [self._novaposhta_send(picking) for picking in pickings]

    def novaposhta_get_tracking_link(self, picking):
        return f"https://novaposhta.ua/tracking/?cargo_number={picking.carrier_tracking_ref}"

    def novaposhta_cancel_shipment(self, pickings):
        for picking in pickings:
            self._novaposhta_client().call("InternetDocument", "delete", DocumentRefs=picking.novaposhta_ref)
            picking.write({"novaposhta_ref": False, "novaposhta_state": False, "novaposhta_status": False})

    # Creating a waybill

    def _novaposhta_send(self, picking):
        self._novaposhta_check(picking)
        client = self._novaposhta_client()
        # A request that timed out may have created the waybill all the same. It carries the mark of
        # the delivery, so the next attempt finds it instead of paying for a second one.
        waybill = self._novaposhta_find(client, picking) or self._novaposhta_create(client, picking)
        picking.write({"novaposhta_ref": waybill["Ref"], "novaposhta_state": "created"})
        return {"exact_price": float(waybill["CostOnSite"] or 0), "tracking_number": waybill["IntDocNumber"]}

    def _novaposhta_check(self, picking):
        order = picking.sale_id
        missing = [
            label
            for label, value in (
                (self.env._("the sender"), self.novaposhta_sender_ref and self.novaposhta_sender_contact_ref),
                (self.env._("the branch parcels are sent from"), self.novaposhta_sender_branch_id),
                (self.env._("the recipient's branch"), order.novaposhta_branch_id),
                (self.env._("the recipient's first and last name"), order.novaposhta_first_name and order.novaposhta_last_name),
                (self.env._("the recipient's phone"), self._novaposhta_recipient_phone(picking)),
            )
            if not value
        ]
        if missing:
            raise UserError(self.env._("Nova Poshta needs: %s.", ", ".join(missing)))
        self._novaposhta_check_weight(order.novaposhta_branch_id, self._novaposhta_picking_weight(picking))

    def _novaposhta_check_weight(self, branch, weight):
        if branch.max_weight and weight > branch.max_weight:
            raise UserError(
                self.env._(
                    "%(branch)s takes parcels up to %(limit)g kg, and this one weighs %(weight)g kg.",
                    branch=branch.name, limit=branch.max_weight, weight=weight,
                )
            )

    def _novaposhta_find(self, client, picking):
        """The waybill that the post has already made for this delivery, though Odoo does not know it.

        The answer was lost on its way, or Odoo came back from a backup that is older than the waybill.
        """
        today = fields.Date.context_today(self)
        since = max(fields.Date.context_today(self, picking.create_date), today - LOOKED_BACK)
        waybills = client.call(
            "InternetDocument", "getDocumentList",
            DateTimeFrom=since.strftime("%d.%m.%Y"), DateTimeTo=today.strftime("%d.%m.%Y"), GetFullList="1",
        )
        return next((w for w in waybills if w.get("InfoRegClientBarcodes") == picking._novaposhta_mark()), None)

    def _novaposhta_create(self, client, picking):
        order = picking.sale_id
        phone = self._novaposhta_phone(self._novaposhta_recipient_phone(picking))
        recipient = client.call(
            "Counterparty",
            "save",
            FirstName=order.novaposhta_first_name,
            MiddleName="",
            LastName=order.novaposhta_last_name,
            Phone=phone,
            Email="",
            CounterpartyType="PrivatePerson",
            CounterpartyProperty="Recipient",
        )[0]
        payer = "Sender" if self._novaposhta_is_free(order._novaposhta_goods()[1]) else self.novaposhta_payer
        to_collect = round(picking._novaposhta_to_collect(payer)) if order.novaposhta_cash_on_delivery else 0
        created = client.call(
            "InternetDocument",
            "save",
            PayerType=payer,
            PaymentMethod="Cash",
            DateTime=fields.Date.context_today(self).strftime("%d.%m.%Y"),
            CargoType="Parcel",
            Weight=self._novaposhta_weight(self._novaposhta_picking_weight(picking)),
            ServiceType=self._novaposhta_service(order.novaposhta_branch_id),
            SeatsAmount="1",
            Description=self.novaposhta_description or "Товари",
            Cost=str(round(picking._novaposhta_value())),
            CitySender=self.novaposhta_sender_city_id.ref,
            Sender=self.novaposhta_sender_ref,
            SenderAddress=self.novaposhta_sender_branch_id.ref,
            ContactSender=self.novaposhta_sender_contact_ref,
            SendersPhone=self._novaposhta_phone(self.novaposhta_sender_phone),
            CityRecipient=order.novaposhta_city_id.ref,
            Recipient=recipient["Ref"],
            RecipientAddress=order.novaposhta_branch_id.ref,
            ContactRecipient=recipient["ContactPerson"]["data"][0]["Ref"],
            RecipientsPhone=phone,
            InfoRegClientBarcodes=picking._novaposhta_mark(),
            **({"AfterpaymentOnGoodsCost": str(to_collect)} if to_collect else {}),
        )
        if not created or not created[0].get("IntDocNumber"):
            raise NovaPoshtaError(self.env._("Nova Poshta gave no number for the waybill."))
        return created[0]

    def _novaposhta_is_free(self, value):
        """Whether the shop pays for the delivery, by the «free if the order is above» of the method."""
        return bool(self.free_over and value >= self.amount)

    @api.model
    def _novaposhta_recipient_phone(self, picking):
        """The phone given for this order. The card of a customer may hold an older one."""
        order = picking.sale_id
        return order.novaposhta_phone or picking.partner_id.phone or order.partner_id.phone

    @api.model
    def _novaposhta_picking_weight(self, picking):
        return picking.shipping_weight or picking._get_estimated_weight()

    @api.model
    def _novaposhta_weight(self, weight):
        return f"{max(weight, LIGHTEST_KG):.2f}"

    @api.model
    def _novaposhta_service(self, branch):
        return "WarehousePostomat" if branch.kind == "locker" else "WarehouseWarehouse"

    @api.model
    def _novaposhta_phone(self, number):
        """380671234567, the only form Nova Poshta takes. Raises on what is not a phone number."""
        return phone_validation.phone_format(number or "", "UA", 380, force_format="E164").lstrip("+")

    @api.model
    def _novaposhta_arrival(self, data):
        # {"date": "2026-12-27 00:00:00.000000", "timezone_type": 3, "timezone": "Europe/Kiev"}, bare or
        # under "DeliveryDate": both forms are met in the wild.
        date = (data[0].get("DeliveryDate") or data[0]).get("date") if data else None
        return date[:10] if date else False
