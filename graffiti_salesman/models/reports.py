from ast import literal_eval

from odoo import api, fields, models
from odoo.tools import SQL


class SaleReport(models.Model):
    _inherit = 'sale.report'

    salesman_employee_id = fields.Many2one('hr.employee', string='Salesman', readonly=True)

    def _select_dict(self, table):
        res = super()._select_dict(table)
        res['salesman_employee_id'] = table.order_id.salesman_employee_id
        return res

    @api.model
    def _salesman_report_action(self):
        """The report behind the menu. It counts confirmed orders; a database
        that only makes quotations (sale_hide_confirm) has none, so there it
        counts the quotations."""
        action = self.env['ir.actions.act_window']._for_xml_id('graffiti_salesman.action_sale_report_salesman_employee')
        if self.env['ir.module.module']._get('sale_hide_confirm').state == 'installed':
            context = literal_eval(action['context'])
            context.pop('search_default_Sales', None)
            action['context'] = dict(context, search_default_filter_not_cancelled=1)
        return action


class AccountInvoiceReport(models.Model):
    _inherit = 'account.invoice.report'

    salesman_employee_id = fields.Many2one('hr.employee', string='Salesman', readonly=True)

    def _select_list(self, table):
        return super()._select_list(table) + [
            SQL('%s AS salesman_employee_id', table.move_id.salesman_employee_id)]
