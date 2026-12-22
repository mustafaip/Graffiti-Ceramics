from odoo import models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _oc_order_payload(self, rec):
        payload = super()._oc_order_payload(rec)
        salesman = rec.sudo().salesman_employee_id
        payload['salesman'] = {
            'remote_id': salesman.id, 'name': salesman.name, 'email': salesman.work_email or False,
        } if salesman else False
        return payload
