{
    "name": "Marketplaces",
    "summary": "Orders from Rozetka and Prom, prices and stock back to them",
    "version": "20.0.1.0.0",
    "category": "Sales/Sales",
    "author": "lecor",
    "website": "https://github.com/lecorrr/odoo-commerce-agents",
    "license": "LGPL-3",
    "depends": ["commerce_hub_link", "sale_stock", "delivery_novaposhta"],
    "data": [
        "security/ir.access.csv",
        "views/marketplace_listing_views.xml",
        "views/sale_order_views.xml",
    ],
}
