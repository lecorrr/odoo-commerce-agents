{
    "name": "Nova Poshta",
    "summary": "Delivery prices, waybills, tracking and the directory of branches of Nova Poshta",
    "version": "20.0.1.0.0",
    "category": "Shipping Connectors",
    "author": "lecor",
    "website": "https://github.com/lecorrr/odoo-commerce-agents",
    "license": "LGPL-3",
    "depends": ["stock_delivery", "phone_validation"],
    "data": [
        "security/ir.access.csv",
        "data/delivery_novaposhta_data.xml",
        "data/ir_cron.xml",
        "views/novaposhta_directory_views.xml",
        "views/delivery_carrier_views.xml",
        "views/sale_order_views.xml",
        "views/stock_picking_views.xml",
    ],
}
