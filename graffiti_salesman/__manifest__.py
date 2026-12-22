{
    'name': 'Graffiti Salesman (Employee)',
    'version': '20.0.1.1.1',
    'category': 'Sales',
    'summary': 'Pick an employee as Salesman on quotations, orders and invoices, and report sales by them',
    'author': 'AMP Data Solutions L.L.C.',
    'depends': ['sale', 'account', 'hr'],
    'data': [
        'views/sale_order_views.xml',
        'views/account_move_views.xml',
        'views/report_views.xml',
        'report/sale_report_templates.xml',
        'report/invoice_report_templates.xml',
    ],
    'license': 'LGPL-3',
    'installable': True,
    'application': False,
}
