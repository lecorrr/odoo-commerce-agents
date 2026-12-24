{
    "name": "AI assistant for shops",
    "summary": "Chats from Telegram, Instagram, Messenger and the site, hand-over to people, orders drafted by the assistant",
    "version": "20.0.1.0.0",
    "category": "Sales/Sales",
    "author": "lecor",
    "website": "https://github.com/lecorrr/odoo-commerce-agents",
    "license": "LGPL-3",
    "application": True,
    "depends": ["commerce_hub_link", "delivery_novaposhta", "sale_crm", "sale_stock"],
    "data": [
        "security/commerce_assistant_groups.xml",
        "security/ir.access.csv",
        "data/ir_cron.xml",
        "views/assistant_conversation_views.xml",
        "views/assistant_article_views.xml",
        "views/sale_order_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": ["commerce_assistant/static/src/**/*"],
    },
}
