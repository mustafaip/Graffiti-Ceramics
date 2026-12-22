# -*- coding: utf-8 -*-
{
    'name': 'Community-Enterprise Bridge Connector',
    'version': '20.0.1.11.0',
    'category': 'Sales/Connector',
    'summary': 'Syncs Contacts and Products in both directions, UoM/Pricelists from Enterprise to '
               'Community, and Quotations/Sales Orders (and, with the purchase add-on, Purchase '
               'Orders) from Community to Enterprise. Includes a duplicate-safe initial sync.',
    'description': """
Odoo Community <-> Enterprise Bridge Connector
================================================
Install this SAME module on BOTH databases, then configure the role under
Settings > Connector Bridge:

Enterprise database  -> role = "Enterprise (master data source)"
    - Pushes UoM and Pricelists to Community whenever those records are
      created or updated.
    - Pushes AND receives Contacts (customers/vendors) and Products, both
      directions.
    - Receives Quotations / Sales Orders pushed from Community.

Community database    -> role = "Community (sales source)"
    - Receives master data pushed from Enterprise (creates/updates records
      locally, matched by business key so nothing is duplicated).
    - Pushes AND receives Contacts (customers/vendors) and Products, both
      directions, so salespersons can create them directly on Community.
    - Pushes Quotations / Sales Orders to Enterprise whenever they are
      created or updated.

Sync never blocks a user's save: changes are written to a queue in the same
transaction and sent right after by a background job (retried automatically if the
remote is down) - see Connector Bridge > Sync Queue to monitor / debug failures.
""",
    'author': 'Custom Build',
    'depends': ['sale', 'product', 'uom'],
    'data': [
        'security/ir.access.csv',
        'data/ir_cron_data.xml',
        'views/connector_config_views.xml',
        'views/connector_queue_views.xml',
        'views/connector_menus.xml',
    ],
    'installable': True,
    'application': True,
    'license': 'LGPL-3',
}
