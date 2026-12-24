"""A copy of Nova Poshta's cities and branches, renewed every night.

People and the assistant look a branch up many times a day, and a parcel is created with the ids
from this directory, never with names: Ukraine has dozens of villages called Іванівка.
"""

import re

from odoo import api, fields, models

from ..client import NovaPoshtaError

PAGE = 500
READ_AT = "delivery_novaposhta.directory_read_at"


class NovaPoshtaCity(models.Model):
    _name = "novaposhta.city"
    _description = "City in the directory of Nova Poshta"
    _order = "name, area"

    ref = fields.Char(required=True, readonly=True)
    name = fields.Char(required=True, readonly=True, index="trigram")
    kind = fields.Char(readonly=True)
    area = fields.Char(readonly=True)
    active = fields.Boolean(default=True, readonly=True)
    seen_at = fields.Datetime(readonly=True)
    branch_ids = fields.One2many("novaposhta.branch", "city_id")

    _ref_unique = models.UniqueIndex("(ref)", "This city is already in the directory.")

    @api.depends("name", "area", "kind")
    def _compute_display_name(self):
        for city in self:
            city.display_name = f"{city.name} ({city.area})" if city.area else city.name

    @api.private
    def find(self, query, limit=5):
        """Cities by the start of their name, an exact match and bigger places first."""
        words = re.sub(r"^(м|с|смт|місто|село|селище)[.\s]+", "", query.strip(), flags=re.IGNORECASE)
        found = self.search([("name", "=ilike", words + "%")], limit=200)
        if not found:
            return found
        branches = {city.id: count for city, count in self.env["novaposhta.branch"]._read_group(
            [("city_id", "in", found.ids)], ["city_id"], ["__count"]
        )}
        exact = words.casefold()
        return found.sorted(lambda c: (c.name.casefold() != exact, -branches.get(c.id, 0), c.name))[:limit]


class NovaPoshtaBranch(models.Model):
    _name = "novaposhta.branch"
    _description = "Branch or parcel locker of Nova Poshta"
    _order = "city_id, number_order, id"

    ref = fields.Char(required=True, readonly=True)
    city_id = fields.Many2one("novaposhta.city", required=True, readonly=True, index=True, ondelete="cascade")
    number = fields.Char(required=True, readonly=True)
    number_order = fields.Integer(compute="_compute_number_order", store=True)
    name = fields.Char(required=True, readonly=True, index="trigram")
    kind = fields.Selection([("branch", "Branch"), ("locker", "Parcel locker")], required=True, readonly=True, default="branch")
    max_weight = fields.Float(string="Heaviest parcel, kg", readonly=True, help="0 means no limit.")
    active = fields.Boolean(default=True, readonly=True)
    seen_at = fields.Datetime(readonly=True)

    _ref_unique = models.UniqueIndex("(ref)", "This branch is already in the directory.")

    @api.depends("number")
    def _compute_number_order(self):
        for branch in self:
            branch.number_order = int(branch.number) if (branch.number or "").isdigit() else 0

    @api.private
    def find(self, city, query="", limit=5):
        """Branches of a city: by number when the text has one, else by the words of the address."""
        domain = [("city_id", "=", city.id)]
        locker = re.search(r"поштомат", query, re.IGNORECASE)
        if locker:
            domain.append(("kind", "=", "locker"))
        elif re.search(r"відділ", query, re.IGNORECASE):
            domain.append(("kind", "=", "branch"))
        if number := re.search(r"\d+", query):
            if found := self.search([*domain, ("number", "=", number.group())], limit=limit):
                return found
        words = [w for w in re.findall(r"[^\W\d_]{4,}", query) if not re.match(r"поштомат|відділ|нова|пошта|вулиц", w, re.IGNORECASE)]
        # The ending is dropped, because a customer writes «на Городоцькій» for «вул. Городоцька».
        return self.search([*domain, *[("name", "ilike", w[:-2] if len(w) > 5 else w) for w in words]], limit=limit)


class NovaPoshtaDirectory(models.AbstractModel):
    _name = "novaposhta.directory"
    _description = "Renewal of the directory of Nova Poshta"

    @api.model
    def _cron_renew(self):
        carrier = self.env["delivery.carrier"].search([("delivery_type", "=", "novaposhta")], limit=1)
        if carrier:
            self._renew(carrier._novaposhta_client())

    @api.model
    def _renew(self, client):
        started = fields.Datetime.now()
        cities = self.env["novaposhta.city"].with_context(active_test=False)
        branches = self.env["novaposhta.branch"].with_context(active_test=False)
        for rows in self._pages(client, "getCities"):
            self._store(cities, [self._city_values(row) for row in rows], started)
        known = {city["ref"]: city["id"] for city in cities.search_read([], ["ref"])}
        for rows in self._pages(client, "getWarehouses"):
            values = [self._branch_values(row, known) for row in rows if row.get("CityRef") in known]
            self._store(branches, values, started)
        # Reached only when every page was read: a broken run closes nothing.
        for model in (branches, cities):
            if not model.search_count([("seen_at", ">=", started)], limit=1):
                raise NovaPoshtaError(self.env._("Nova Poshta sent an empty directory. The old one stays."))
            model.search(["|", ("seen_at", "=", False), ("seen_at", "<", started)]).filtered("active").active = False
        self.env["ir.config_parameter"].sudo().set_str(READ_AT, fields.Datetime.to_string(started))
        self.env["ir.cron"]._commit_progress()

    @api.model
    def _was_read(self):
        """Whether the directory was ever read to its end. A few branches may be there without it."""
        return bool(self.env["ir.config_parameter"].sudo().get_str(READ_AT))

    @api.model
    def _pages(self, client, method):
        page = 1
        while rows := client.call("Address", method, Page=str(page), Limit=str(PAGE)):
            yield rows
            self.env["ir.cron"]._commit_progress(len(rows))
            if len(rows) < PAGE:
                return
            page += 1

    @api.model
    def _store(self, model, values, seen_at):
        existing = {record.ref: record for record in model.search([("ref", "in", [v["ref"] for v in values])])}
        fresh = []
        for vals in values:
            vals |= {"active": True, "seen_at": seen_at}
            if record := existing.get(vals["ref"]):
                record.write(vals)
            else:
                fresh.append(vals)
        model.create(fresh)

    @api.model
    def _city_values(self, row):
        return {
            "ref": row["Ref"],
            "name": row["Description"],
            "kind": row.get("SettlementTypeDescription") or "",
            "area": row.get("AreaDescription") or "",
        }

    @api.model
    def _branch_values(self, row, cities):
        return {
            "ref": row["Ref"],
            "city_id": cities[row["CityRef"]],
            "number": str(row["Number"]),
            "name": row["Description"],
            "kind": "locker" if row.get("CategoryOfWarehouse") == "Postomat" else "branch",
            "max_weight": float(row.get("PlaceMaxWeightAllowed") or 0),
        }
