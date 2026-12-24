from psycopg2 import DataError, IntegrityError

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.commerce_hub_link.access import Payload, hub_method


class OnecImport(models.Model):
    _name = "onec.import"
    _description = "One exchange with 1C"
    _order = "id desc"
    _rec_name = "kind"

    kind = fields.Selection([("products", "Products"), ("offers", "Prices and stock"), ("orders", "Orders sent")], required=True, readonly=True)
    session = fields.Char(readonly=True, help="All parts of one exchange share it.")
    received = fields.Integer(readonly=True)
    created_count = fields.Integer(string="New", readonly=True)
    changed_count = fields.Integer(string="Changed", readonly=True)
    problems = fields.Text(readonly=True)

    @api.model
    def _log(self, kind, session, received, created=0, changed=0, problems=()):
        self.create(
            {
                "kind": kind, "session": session, "received": received, "created_count": created, "changed_count": changed,
                "problems": "\n".join(problems) or False,
            }
        )
        return {"received": received, "created": created, "changed": changed, "problems": list(problems)}

    @api.autovacuum
    def _gc_old(self):
        self.search([("create_date", "<", fields.Datetime.subtract(fields.Datetime.now(), days=90))]).unlink()

    @api.model
    @hub_method
    def hub_import_products(self, session, rows):
        payload = Payload(self.env, {"session": session, "rows": rows}, "products")
        return self._import("products", payload, self.env["product.product"]._onec_apply_product)

    @api.model
    @hub_method
    def hub_import_offers(self, session, rows):
        payload = Payload(self.env, {"session": session, "rows": rows}, "offers")
        return self._import("offers", payload, self.env["product.product"]._onec_apply_offer)

    @api.model
    def _import(self, kind, payload, apply):
        """Apply each row by itself: one bad product does not stop the other nine hundred."""
        rows = payload.items("rows", 1000, required=False)
        outcomes, problems = {"created": 0, "changed": 0, "same": 0}, []
        for row in rows:
            try:
                with self.env.cr.savepoint():
                    outcome, problem = apply(row)
            except (UserError, IntegrityError, DataError) as error:
                name = row.data.get("name") or row.data.get("sku") or row.data.get("ref")
                outcome, problem = None, f"{name}: {error}"
            if problem:
                problems.append(problem)
            else:
                outcomes[outcome] += 1
        return self._log(kind, payload.text("session", 64), len(rows), outcomes["created"], outcomes["changed"], problems)
