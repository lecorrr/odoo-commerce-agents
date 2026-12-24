{
    "name": "Commerce hub link",
    "summary": "The account, the settings and the outgoing events that connect Odoo to the hub",
    "version": "20.0.1.0.0",
    "category": "Sales/Sales",
    "author": "lecor",
    "website": "https://github.com/lecorrr/odoo-commerce-agents",
    "license": "LGPL-3",
    "depends": ["base_setup", "mail"],
    "data": [
        "security/commerce_hub_groups.xml",
        "security/ir.access.csv",
        "data/ir_cron.xml",
        "views/commerce_outbox_views.xml",
        "views/res_config_settings_views.xml",
    ],
}
