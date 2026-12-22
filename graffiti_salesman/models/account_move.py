from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    salesman_employee_id = fields.Many2one(
        'hr.employee',
        string='Salesman',
        tracking=True,
        copy=False,
        index=True,
    )

    def _reverse_moves(self, default_values_list=None, cancel=False):
        """A credit note counts against the same salesman in the reports."""
        default_values_list = default_values_list or [{} for _move in self]
        for move, values in zip(self, default_values_list):
            values.setdefault('salesman_employee_id', move.salesman_employee_id.id)
        return super()._reverse_moves(default_values_list, cancel=cancel)
