from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    salesman_employee_id = fields.Many2one(
        'hr.employee',
        string='Salesman',
        tracking=True,
        copy=True,
        index=True,
    )

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        vals['salesman_employee_id'] = self.salesman_employee_id.id
        return vals
