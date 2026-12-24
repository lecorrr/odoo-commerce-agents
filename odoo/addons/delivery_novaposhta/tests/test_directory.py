from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from odoo.addons.delivery_novaposhta.client import NovaPoshtaError

from .common import NovaPoshtaCase

CITY = {"Ref": "city-lviv", "Description": "Львів", "AreaDescription": "Львівська", "SettlementTypeDescription": "місто"}
BRANCH = {
    "Ref": "lviv-7", "CityRef": "city-lviv", "Number": "7", "Description": "Відділення №7: вул. Наукова, 7",
    "CategoryOfWarehouse": "Branch", "PlaceMaxWeightAllowed": "0",
}


@tagged("post_install", "-at_install")
class TestDirectory(NovaPoshtaCase):
    def renew(self, cities, branches):
        def page(rows):
            return rows if callable(rows) else lambda properties: rows if properties["Page"] == "1" else []

        with self.enter_registry_test_mode(), self.nova_poshta({"getCities": page(cities), "getWarehouses": page(branches)}):
            self.env.ref("delivery_novaposhta.cron_novaposhta_directory").method_direct_trigger()
        self.env.invalidate_all()

    def test_new_branches_appear_and_closed_ones_go_out_of_use(self):
        self.renew([CITY], [BRANCH, {**BRANCH, "Ref": "lviv-5", "Number": "5", "Description": "Відділення №5: нова адреса"}])
        self.assertEqual(self.branch.name, "Відділення №5: нова адреса")
        self.assertEqual((self.branch.active, self.locker.active, self.kyiv.active), (True, False, False))
        self.assertEqual(self.lviv.branch_ids.mapped("number"), ["5", "7"])

    def test_a_directory_that_broke_off_or_came_empty_closes_nothing(self):
        def silent(_properties):
            raise NovaPoshtaError("no answer")

        directory = self.env["novaposhta.directory"]
        self.env["ir.config_parameter"].sudo().set_str("delivery_novaposhta.directory_read_at", "")
        for branches in (silent, []):
            with self.subTest(branches=branches):
                with self.assertLogs("odoo.addons.base.models.ir_cron", "ERROR"):
                    self.renew([CITY], branches)
                self.assertTrue(self.branch.active and self.locker.active and self.kyiv.active)
                self.assertFalse(directory._was_read())
        self.renew([CITY], [BRANCH])
        self.assertTrue(directory._was_read())

    def test_a_branch_of_an_unknown_city_is_left_out(self):
        self.renew([CITY], [BRANCH | {"Ref": "lviv-8"}, {**BRANCH, "CityRef": "city-nowhere"}])
        self.assertFalse(self.env["novaposhta.branch"].search([("ref", "=", "lviv-7")]))

    def test_cities_are_found_the_way_people_write_them(self):
        small = self.env["novaposhta.city"].create({"ref": "city-lvivske", "name": "Львівське", "area": "Херсонська"})
        for query in ("Львів", "м. Львів", "львів", "місто Львів"):
            with self.subTest(query=query):
                self.assertEqual(self.env["novaposhta.city"].find(query), self.lviv + small)
        self.assertFalse(self.env["novaposhta.city"].find("Атлантида"))

    def test_branches_are_found_by_number_or_by_street(self):
        find = self.env["novaposhta.branch"].find
        for query, expected in (
            ("5", self.branch),
            ("відділення №5", self.branch),
            ("на Городоцькій", self.branch),
            ("поштомат на Чорновола", self.locker),
            ("поштомат 26005", self.locker),
            ("", self.branch + self.locker),
            ("відділення на Чорновола", self.env["novaposhta.branch"]),
        ):
            with self.subTest(query=query):
                self.assertEqual(find(self.lviv, query), expected)

    def test_staff_read_the_directory_and_do_not_change_it(self):
        user = new_test_user(self.env, "storekeeper", groups="base.group_user")
        self.assertEqual(self.lviv.with_user(user).name, "Львів")
        with self.assertRaises(AccessError):
            self.lviv.with_user(user).name = "Lviv"
