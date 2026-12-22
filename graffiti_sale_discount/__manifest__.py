{
    'name': 'Quotation Fixed Discount',
    'version': '20.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': 'Fixed-amount discount on the quotation / sales order total, carried to the invoice',
    'description': """
Fixed-amount discount on quotations and sales orders
====================================================
The same discount as on the invoice (module "Graffiti Invoice Customization"):

* Type one figure above the totals: "Off the Total (incl. VAT)" or "Before VAT".
* The PDF and the customer portal show Sub Total / Discount / VAT / Total.
* The invoice made from the order gets the same discount. When an order is
  invoiced in parts, each invoice takes its share, in proportion to the goods.
* The Community <-> Enterprise connector sends it (install on both databases).
    """,
    'author': 'AMP Data Solutions L.L.C.',
    'website': 'https://ampdatasolutions.com',
    'license': 'LGPL-3',
    'depends': ['sale'],
    'data': [
        'views/sale_order_views.xml',
        'report/sale_report_templates.xml',
    ],
    'installable': True,
    'application': False,
}
