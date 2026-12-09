from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Products without a regular-name entry never appear in the sales line
    product picker. Create the missing entries once."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["product.alternate.name"]._ensure_primary_names()
