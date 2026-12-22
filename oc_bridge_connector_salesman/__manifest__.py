{
    'name': 'Community-Enterprise Bridge Connector - Salesman',
    'version': '20.0.1.0.0',
    'category': 'Sales/Connector',
    'summary': 'Sends the Salesman of a quotation from Community to Enterprise.',
    'description': """
Add-on for oc_bridge_connector and graffiti_salesman
====================================================
Install on BOTH databases.

- Enterprise -> Community: the employees, so both sides pick from one list. Only
  the name, the work email and whether the employee is archived are sent; no
  other HR data. New and changed employees go by themselves. For those that
  exist already press "Sync Existing Records" once on Enterprise.
- Community -> Enterprise: the Salesman of each quotation. An order without one
  never clears a salesman picked on Enterprise.
""",
    'author': 'AMP Data Solutions L.L.C.',
    'depends': ['oc_bridge_connector', 'graffiti_salesman'],
    'data': [],
    'installable': True,
    'auto_install': True,
    'license': 'LGPL-3',
}
