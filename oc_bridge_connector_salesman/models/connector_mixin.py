import logging

from odoo import models

_logger = logging.getLogger(__name__)


class OcConnectorMixin(models.AbstractModel):
    _inherit = 'oc.connector.mixin'

    def _oc_find_employee(self, data, remote_id):
        """The sync link first, then the work email, then the name."""
        employee = self._oc_existing_record('hr.employee', [], remote_id)
        for field, key in (('work_email', 'email'), ('name', 'name')):
            if not employee and data.get(key):
                employee = self._oc_existing_record(
                    'hr.employee', [(field, '=ilike', data[key])], False)
        return employee

    # ---- hr.employee (Enterprise -> Community) ----------------------------
    def _oc_receive_hr_employee(self, operation, data, remote_id):
        found = self._oc_find_employee(data, remote_id)
        domain = [('id', '=', found.id)]
        early = self._oc_preflight('hr.employee', domain, remote_id, data)
        if early:
            return early
        vals = {'name': data.get('name'), 'work_email': data.get('email') or False,
                'active': data.get('active', True)}
        if not found:
            # Odoo makes a contact for every new employee. Theirs has already
            # come across as a contact: use it instead of adding a second one.
            contact = self._oc_existing_record(
                'res.partner', [('email', '=ilike', data['email'])] if data.get('email') else [],
                data.get('work_contact_remote_id'))
            if contact:
                vals['work_contact_id'] = contact.id
        local_id, outcome = self.with_context(oc_connector_sync=True)._oc_find_or_create(
            'hr.employee', domain, vals, remote_id, with_outcome=True)
        return {'local_id': local_id, 'outcome': outcome}

    # ---- sale.order (Community -> Enterprise) -----------------------------
    def _oc_order_header_vals(self, model_name, data):
        vals = super()._oc_order_header_vals(model_name, data)
        salesman = data.get('salesman')
        if salesman and model_name == 'sale.order':
            employee = self._oc_find_employee(salesman, salesman.get('remote_id'))
            if employee:
                vals['salesman_employee_id'] = employee.id
            else:
                _logger.warning("OC Connector: salesman '%s' of order %s does not exist here.",
                                salesman.get('name'), data.get('source_reference'))
        return vals
