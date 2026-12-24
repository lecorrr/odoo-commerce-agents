"""Prepares Odoo for the shop: company, accounts, delivery, articles.

With the sandbox it is the invented shop of demo/shop.toml, with its products, prices and rules. A
real shop begins empty, and the invented articles wait in the archive as samples.

Read by `odoo shell`, which provides `env`. It adds what is missing and leaves alone what somebody
has changed since. Only what .env holds is written every time.
"""

import os
import sys
import tomllib
from datetime import timedelta
from functools import partial
from pathlib import Path

from odoo import SUPERUSER_ID, Command, fields
from odoo.http.retrying import retrying

HERE = Path("/opt/shop")
LANGUAGE = "uk_UA"
ACCOUNTS = {
    # login: (name, group, the variable that takes its key)
    "hub": ("Commerce hub", "commerce_hub_link.group_hub_account", "ODOO_API_KEY"),
    "automation": ("n8n", "commerce_hub_link.group_automation_account", "ODOO_AUTOMATION_KEY"),
}
KEY_LIVES = timedelta(days=90)  # the longest that the groups of these accounts allow


def main(env):
    settings = env["ir.config_parameter"].sudo()
    is_invented = bool(os.environ.get("SANDBOX"))
    kind = "invented" if is_invented else "real"
    is_first_time = is_new(settings, kind)
    if is_invented:
        shop = tomllib.loads((HERE / "shop.toml").read_text(encoding="utf-8"))
    else:
        shop = {"company": {"name": needed("SHOP_NAME")}, "products": []}
    if is_first_time:
        set_up_company(env, shop["company"])
    connect_hub(env, settings)
    promise_answers(env, settings)
    add_accounts(env)
    set_up_delivery(env, settings, shop["company"])
    if is_first_time:
        add_products(env, shop)
        add_listings(env, shop)
        add_articles(env, active=is_invented)
    # Last, because the directory of the post is stored page by page. A first setup that broke off
    # there has to add the products the next time.
    settings.set_str("commerce.shop", kind)
    settings.set_str("commerce.modules", needed("MODULES"))
    return (
        f"Odoo is ready: {count(env, 'product.product', [('sale_ok', '=', True)])} products,"
        f" {count(env, 'assistant.article')} articles, {count(env, 'novaposhta.branch')} branches."
    )


def is_new(settings, shop):
    """Whether nothing is in this database yet. One shop never moves into the place of the other."""
    there = settings.get_str("commerce.shop")
    if there and there != shop:
        raise SystemExit(
            f"The database holds the {there} shop, and .env describes the {shop} one (SANDBOX).\n"
            "Begin with an empty database, or put SANDBOX back: docs/GO_LIVE.md"
        )
    return not there


def set_up_company(env, company):
    main_company = env.ref("base.main_company")
    main_company.write(
        {
            **{
                name: company[name]
                for name in ("name", "phone", "email", "website")
                if name in company
            },
            "account_sale_tax_id": False,  # without VAT, as most small shops work
            # And in a shop that pays it, the price that a customer is told holds the tax already.
            "account_price_include": "tax_included",
            # The customer hears of the parcel in the chat. Text messages of Odoo cost money, and
            # without an answer here the first parcel stops at a question about them.
            "stock_text_confirmation": False,
            "has_received_warning_stock_sms": True,
        }
    )
    # Every delivery shows the name of the warehouse, which Odoo gave it before the company had one.
    warehouse = env["stock.warehouse"].search([("company_id", "=", main_company.id)], limit=1)
    warehouse.name = company["name"]
    admin = env.ref("base.user_admin")
    admin.tour_enabled = False  # its first hint covers the buttons of our screens
    if password := os.environ.get("ODOO_ADMIN_PASSWORD"):
        admin.password = password


def connect_hub(env, settings):
    settings.set_str("commerce_hub.url", needed("HUB_URL"))
    settings.set_str("commerce_hub.secret", needed("ODOO_WEBHOOK_SECRET"))


def promise_answers(env, settings):
    """How soon a person answers, and by which clock. The assistant says the same to customers."""
    env.ref("base.main_company").tz = needed("TIME_ZONE")
    settings.set_int("commerce_assistant.answer_minutes", int(needed("ANSWER_MINUTES")))


def add_accounts(env):
    users = env["res.users"].with_context(no_reset_password=True, active_test=False)
    for login, (name, group, _) in ACCOUNTS.items():
        if not users.search([("login", "=", login)]):
            groups = env.ref("base.group_portal") | env.ref(group)
            users.create(
                {
                    "login": login,
                    "name": name,
                    "group_ids": [Command.set(groups.ids)],
                    # Customers read what these accounts are given: names, features, refusals.
                    "lang": LANGUAGE,
                }
            )


def new_keys(env):
    return [f"{variable}={new_key(env, login)}" for login, (_, _, variable) in ACCOUNTS.items()]


def new_key(env, login):
    """The only key of this account from now on."""
    user = env["res.users"].search([("login", "=", login)])
    if not user:
        raise SystemExit(f"there is no account «{login}» yet: run the setup first")
    keys = env["res.users.apikeys"].sudo()
    keys.search([("user_id", "=", user.id)]).unlink()
    expires = fields.Datetime.now() + KEY_LIVES
    return env["res.users.apikeys"].with_user(user).sudo()._generate("rpc", "commerce", expires)


def set_up_delivery(env, settings, company):
    settings.set_str("delivery_novaposhta.url", os.environ.get("NOVAPOSHTA_URL", ""))
    key = os.environ.get("NOVAPOSHTA_API_KEY")
    if not key:
        say("NOVAPOSHTA_API_KEY is not set: the assistant cannot count deliveries yet.")
        return
    carrier = env["delivery.carrier"].search([("delivery_type", "=", "novaposhta")], limit=1)
    if not carrier:
        carrier = carrier.create(
            {
                "name": "Нова пошта",
                "delivery_type": "novaposhta",
                "product_id": env.ref("delivery_novaposhta.product_delivery_novaposhta").id,
                "free_over": "free_delivery_from" in company,
                "amount": company.get("free_delivery_from", 0),
            }
        )
    carrier.novaposhta_api_key = key
    if not env["novaposhta.directory"]._was_read():
        say("Copying the directory of Nova Poshta.")
        env["novaposhta.directory"]._renew(carrier._novaposhta_client())
    if not carrier.novaposhta_sender_ref:
        carrier.action_novaposhta_load_sender()
    if not carrier.novaposhta_sender_branch_id and "sent_from" not in company:
        say("Choose where parcels are sent from in the delivery method «Нова пошта».")
    elif not carrier.novaposhta_sender_branch_id:
        origin = company["sent_from"]
        carrier.novaposhta_sender_city_id = env["novaposhta.city"].find(origin["city"], limit=1)
        carrier.novaposhta_sender_branch_id = env["novaposhta.branch"].search(
            [
                ("city_id", "=", carrier.novaposhta_sender_city_id.id),
                ("number", "=", origin["branch"]),
            ]
        )
    if os.environ.get("SANDBOX"):
        # The post of the sandbox moves when somebody presses a button, and they want to see it.
        env.ref("delivery_novaposhta.cron_novaposhta_track").interval_number = 1


def add_products(env, shop):
    location = env["stock.warehouse"].search([], limit=1).lot_stock_id
    options = {product["option"] for product in shop["products"] if "option" in product}
    for product in shop["products"]:
        template = env["product.template"].create(
            {
                "name": product["name"],
                "categ_id": found_or_new(env["product.category"], product["category"]).id,
                "description_sale": product["description"],
                "type": "consu",
                "is_storable": True,
                "weight": product["weight"],
                "list_price": min(row["price"] for row in product["variants"]),
                "taxes_id": False,
                "attribute_line_ids": [
                    Command.create(line) for line in attribute_lines(env, product, options)
                ],
            }
        )
        for row in product["variants"]:
            variant = template.product_variant_ids.filtered(partial(is_variant, product, row))
            variant.ensure_one()
            variant.default_code = row["sku"]
            if "option" in product:
                value = option_value(variant, product["option"])
                value.price_extra = row["price"] - template.list_price
            count_stock(env, variant, location, row["stock"])


def attribute_lines(env, product, options):
    lines = {name: [value] for name, value in product["features"].items()}
    if "option" in product:
        lines[product["option"]] = [row["value"] for row in product["variants"]]
    for name, values in lines.items():
        attribute = found_or_new(
            env["product.attribute"],
            name,
            create_variant="always" if name in options else "no_variant",
        )
        yield {
            "attribute_id": attribute.id,
            "value_ids": [
                Command.link(
                    found_or_new(
                        env["product.attribute.value"], value, attribute_id=attribute.id
                    ).id
                )
                for value in values
            ],
        }


def is_variant(product, row, variant):
    return "option" not in product or option_value(variant, product["option"]).name == row["value"]


def option_value(variant, option):
    return variant.product_template_attribute_value_ids.filtered(
        lambda v: v.attribute_id.name == option
    )


def count_stock(env, variant, location, quantity):
    if quantity:
        env["stock.quant"].with_user(SUPERUSER_ID).with_context(inventory_mode=True).create(
            {"product_id": variant.id, "location_id": location.id, "inventory_quantity": quantity}
        ).action_apply_inventory()


def add_listings(env, shop):
    for product in shop["products"]:
        for row in product["variants"]:
            for marketplace, external_id in row.get("marketplaces", {}).items():
                env["marketplace.listing"].create(
                    {
                        "marketplace": marketplace,
                        "product_id": env["product.product"]
                        .search([("default_code", "=", row["sku"])])
                        .id,
                        "external_id": external_id,
                        **shop["marketplaces"][marketplace],
                    }
                )


def add_articles(env, active):
    for path in sorted((HERE / "knowledge").glob("*.md")):
        head, _, rest = path.read_text(encoding="utf-8").partition("\n\n")
        title, _, body = rest.partition("\n")
        env["assistant.article"].create(
            {
                "topic": head.removeprefix("topic: ").strip(),
                "name": title.removeprefix("# ").strip(),
                "body": body.strip(),
                "active": active,
            }
        )


def found_or_new(model, name, **values):
    domain = [
        ("name", "=", name),
        *((key, "=", value) for key, value in values.items() if key.endswith("_id")),
    ]
    return model.search(domain, limit=1) or model.create({"name": name, **values})


def count(env, model, domain=()):
    return env[model].search_count(list(domain))


def needed(variable):
    if value := os.environ.get(variable):
        return value
    raise SystemExit(f"{variable} is not set")


def say(text):
    """To stderr: stdout carries the keys."""
    print(text, file=sys.stderr)


def in_one_transaction(function):
    """A shop at work may change the same rows in the same moment. Then all of it is done again."""
    return retrying(partial(function, env), env, close_on_commit=False)  # noqa: F821


if os.environ.get("ONLY_KEYS"):
    print(*in_one_transaction(new_keys), sep="\n")
else:
    say(in_one_transaction(main))
