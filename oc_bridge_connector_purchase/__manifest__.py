# -*- coding: utf-8 -*-
{
    'name': 'Community-Enterprise Bridge Connector - Purchase Orders',
    'version': '20.0.1.1.0',
    'category': 'Purchase/Connector',
    'summary': 'Adds Purchase Orders (Community -> Enterprise) to the Bridge Connector.',
    'description': """
Add-on for oc_bridge_connector
==============================
Install on BOTH databases (after oc_bridge_connector), only where the Purchase
app is installed.

- Community: every Purchase Order created/edited is queued and sent to Enterprise.
- Enterprise: receives it as a DRAFT Request for Quotation (never auto-confirmed,
  so receipts / stock moves are not duplicated). The Community number is kept in
  the Source Document field as "Community: P00005".
- No duplicates: an order is matched by the mapping table, then by that Source
  Document. An order already confirmed on Enterprise is never overwritten.
- Included in the "Preview Sync" / "Sync Existing Records" buttons.

Separate from oc_bridge_connector so installing the connector never forces the
Purchase app onto a database that does not use it.
""",
    'author': 'Custom Build',
    'depends': ['oc_bridge_connector', 'purchase'],
    'data': [],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
