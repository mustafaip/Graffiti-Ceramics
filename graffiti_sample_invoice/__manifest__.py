{
    'name': 'Sample Invoices (Free of Cost)',
    'version': '20.0.1.1.0',
    'category': 'Accounting/Accounting',
    'summary': 'Free-of-cost sample invoices with their own numbers: SAM-001, SAM-002...',
    'description': """
Sample invoices (FOC)
=====================
* Created in Accounting > Customers > Sample Invoices. Every price is 0.
* Sample invoices have their own numbers, SAM-001, SAM-002... They use their own
  journal "Sample Invoices" (one per company), so the numbering of the normal
  invoices has no gaps.
* The PDF is titled "Sample Invoice" and says "Free of Cost".
    """,
    'author': 'AMP Data Solutions L.L.C.',
    'website': 'https://ampdatasolutions.com',
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [
        'views/account_move_views.xml',
        'report/report_templates.xml',
    ],
    'post_init_hook': '_post_init_hook',
    'installable': True,
    'application': False,
}
