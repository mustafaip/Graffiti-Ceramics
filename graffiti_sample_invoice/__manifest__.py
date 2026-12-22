{
    'name': 'Sample Invoices (Free of Cost)',
    'version': '20.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': 'Free-of-cost sample invoices with their own numbers: SAM-001, SAM-002...',
    'description': """
Sample invoices (FOC)
=====================
* Tick "Sample (Free of Cost)" on a quotation: every price becomes 0. The goods
  are delivered from stock as usual, and the invoice made from the order is a
  sample invoice.
* Or create one directly: Accounting > Customers > Sample Invoices.
* Sample invoices have their own numbers, SAM-001, SAM-002... They use their own
  journal "Sample Invoices" (one per company), so the numbering of the normal
  invoices has no gaps.
* The PDF is titled "Sample Invoice" and says "Free of Cost".
* The Community <-> Enterprise connector sends the tick (install on both
  databases).
    """,
    'author': 'AMP Data Solutions L.L.C.',
    'website': 'https://ampdatasolutions.com',
    'license': 'LGPL-3',
    'depends': ['sale', 'account'],
    'data': [
        'views/account_move_views.xml',
        'views/sale_order_views.xml',
        'report/report_templates.xml',
    ],
    'post_init_hook': '_post_init_hook',
    'installable': True,
    'application': False,
}
