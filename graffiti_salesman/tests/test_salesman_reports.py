from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestSalesmanReports(TransactionCase):

    def test_reports(self):
        ali, sara = self.env['hr.employee'].create([{'name': 'Ali Salesman'}, {'name': 'Sara Salesman'}])
        product = self.env['product.product'].create({
            'name': 'Salesman Tile', 'type': 'consu', 'invoice_policy': 'order', 'taxes_id': [(5,)]})
        partner = self.env['res.partner'].create({'name': 'Salesman Customer'})
        orders = self.env['sale.order'].create([{
            'partner_id': partner.id, 'salesman_employee_id': employee.id,
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': qty, 'price_unit': 10})],
        } for employee, qty in ((ali, 5), (sara, 2), (ali, 1))])
        orders.action_confirm()
        invoices = self.env['account.move']
        for order in orders:
            invoices |= order._create_invoices()
        invoices.action_post()
        refund = invoices[1]._reverse_moves()
        refund.action_post()
        self.assertEqual(refund.salesman_employee_id, sara)
        self.env.flush_all()
        # A sales manager without HR rights sees the names too.
        manager = new_test_user(self.env, 'salesman_report_manager',
                                groups='sales_team.group_sale_manager')
        report = self.env['sale.report'].with_user(manager)
        rows = report.formatted_read_group(
            [('partner_id', '=', partner.id)], ['salesman_employee_id'], ['price_subtotal:sum'])
        self.assertEqual({r['salesman_employee_id'][1]: r['price_subtotal:sum'] for r in rows},
                         {'Ali Salesman': 60, 'Sara Salesman': 20})
        report.search([('partner_id', '=', partner.id)]).web_read(
            {'salesman_employee_id': {'fields': {'display_name': {}}}})
        groups = dict(self.env['account.invoice.report']._read_group(
            [('partner_id', '=', partner.id)], ['salesman_employee_id'], ['price_subtotal:sum']))
        self.assertEqual({e.name: v for e, v in groups.items()},
                         {'Ali Salesman': 60, 'Sara Salesman': 0}, 'the credit note is deducted')

    def test_menu_counts_quotations_where_nothing_is_confirmed(self):
        module = self.env['ir.module.module']._get('sale_hide_confirm')
        if not module:
            self.skipTest('sale_hide_confirm not available')
        Report = self.env['sale.report']
        module.state = 'uninstalled'
        self.assertIn('search_default_Sales', str(Report._salesman_report_action()['context']))
        module.state = 'installed'
        self.assertNotIn('search_default_Sales', str(Report._salesman_report_action()['context']))

    def test_menu_opens_for_a_sales_manager(self):
        manager = new_test_user(self.env, 'salesman_menu_manager', groups='sales_team.group_sale_manager')
        action = self.env.ref('graffiti_salesman.menu_sale_report_salesman_employee').action
        result = action.with_user(manager).run()
        self.assertEqual(result['res_model'], 'sale.report')
