{
    "name": "Exchange with 1C",
    "summary": "Products, prices and stock from 1C or BAS, orders back to it",
    "version": "20.0.1.0.0",
    "category": "Sales/Sales",
    "author": "lecor",
    "website": "https://github.com/lecorrr/odoo-commerce-agents",
    "license": "LGPL-3",
    "depends": ["commerce_hub_link", "sale_stock"],
    "data": [
        "security/ir.access.csv",
        "views/onec_import_views.xml",
        "views/product_views.xml",
        "views/sale_order_views.xml",
    ],
}
