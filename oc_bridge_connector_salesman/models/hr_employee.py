from odoo import api, models

OC_EMPLOYEE_SYNC_FIELDS = {'name', 'work_email', 'active', 'work_contact_id'}


class HrEmployee(models.Model):
    _name = 'hr.employee'
    _inherit = ['hr.employee', 'oc.connector.mixin']

    @api.model_create_multi
    def create(self, vals_list):
        employees = super().create(vals_list)
        employees._oc_maybe_push('create')
        return employees

    def write(self, vals):
        res = super().write(vals)
        if OC_EMPLOYEE_SYNC_FIELDS & set(vals) and not self.env.context.get('oc_connector_sync'):
            self._oc_maybe_push('write')
        return res

    def _oc_maybe_push(self, operation):
        if self._oc_role() == 'enterprise':
            self._oc_push(operation, 'hr.employee', self._oc_employee_payload)

    def _oc_employee_payload(self, rec):
        # Nothing else: the rest is private HR data.
        return {'name': rec.name, 'email': rec.work_email or False, 'active': rec.active,
                'work_contact_remote_id': rec.work_contact_id.id or False}
