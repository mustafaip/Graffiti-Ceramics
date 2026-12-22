from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSaleDiscount(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Customer'})
        cls.vat = cls.env['account.tax'].create({
            'name': 'VAT 5', 'amount': 5, 'type_tax_use': 'sale', 'price_include_override': 'tax_excluded'})
        cls.a, cls.b = cls.env['product.product'].create([
            {'name': n, 'list_price': p, 'type': 'consu', 'invoice_policy': 'delivery',
             'taxes_id': [(6, 0, cls.vat.ids)]} for n, p in (('A', 100.0), ('B', 50.0))])

    def _order(self, **vals):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {'product_id': self.a.id, 'product_uom_qty': 6}),
                           (0, 0, {'product_id': self.b.id, 'product_uom_qty': 8})],
            **vals})  # 1000 + 5% = 1050

    def test_basis(self):
        order = self._order(fixed_discount=50)
        self.assertAlmostEqual(order.amount_total, 1000.0, 2)
        self.assertAlmostEqual(order.amount_before_discount, 1000.0, 2)
        order.fixed_discount_basis = 'untaxed'
        self.assertAlmostEqual(order.amount_untaxed, 950.0, 2)
        self.assertAlmostEqual(order.amount_total, 997.5, 2)
        # More goods, a line edited or removed: the figure stays.
        order.order_line.filtered(lambda l: l.product_id == self.a).product_uom_qty = 10
        self.assertAlmostEqual(order.amount_untaxed, 1350.0, 2)
        self.env['sale.order.line'].create({'order_id': order.id, 'product_id': self.b.id})
        self.assertAlmostEqual(order.amount_untaxed, 1400.0, 2)
        discount = order.order_line.filtered('is_fixed_discount_line')
        self.assertEqual(order.order_line.sorted('sequence')[-1], discount)
        order.fixed_discount = 0
        self.assertFalse(order.order_line.filtered('is_fixed_discount_line'))
        self.assertAlmostEqual(order.amount_untaxed, 1450.0, 2)

    def test_too_much(self):
        with self.assertRaises(ValidationError):
            self._order(fixed_discount=2000)

    def test_form_copy_and_prices(self):
        with Form(self.env['sale.order']) as form:
            form.partner_id = self.partner
            with form.order_line.new() as line:
                line.product_id = self.a
                line.product_uom_qty = 10
            form.fixed_discount = 105
        order = form.record
        self.assertAlmostEqual(order.amount_total, 945.0, 2)
        with Form(order) as form:
            with form.order_line.edit(0) as line:
                line.product_uom_qty = 20
        self.assertAlmostEqual(order.amount_total, 1995.0, 2)
        order._recompute_prices()
        order._recompute_taxes()
        self.assertAlmostEqual(order.amount_total, 1995.0, 2)
        copy = order.copy()
        self.assertEqual(len(copy.order_line), 2)
        self.assertAlmostEqual(copy.amount_total, 1995.0, 2)

    def test_pdf(self):
        order = self._order(fixed_discount=50)
        html = self.env['ir.qweb']._render('sale.report_saleorder_document', {
            'doc': order, 'docs': order, 'is_proforma': False, 'res_company': order.company_id})
        self.assertIn('Sub Total', str(html))
        self.assertIn('Total Amount', str(html))
        self.assertNotIn(order.order_line.filtered('is_fixed_discount_line'), order._get_order_lines_to_report())

    def test_partial_invoices(self):
        """Each invoice takes its share of the discount."""
        order = self._order(fixed_discount=105)
        order.action_confirm()
        discount = order.order_line.filtered('is_fixed_discount_line')
        self.assertEqual(order.invoice_status, 'no', 'the discount alone is nothing to invoice')
        a, b = order.order_line - discount
        for line in (a, b):
            line.qty_delivered_method = 'manual'
        a.qty_delivered = 3  # 300 of 1000
        self.assertAlmostEqual(discount.qty_to_invoice, 0.3, 2)
        first = order._create_invoices()
        self.assertAlmostEqual(first.amount_total, 315 - 31.5, 2)
        first.action_post()
        self.assertAlmostEqual(first.amount_total, 315 - 31.5, 2)
        a.qty_delivered = 6
        b.qty_delivered = 8
        second = order._create_invoices()
        second.action_post()
        self.assertAlmostEqual(first.amount_total + second.amount_total, 945.0, 2)
        self.assertEqual(order.invoice_status, 'invoiced')
        if 'fixed_discount' in first._fields:
            self.assertAlmostEqual(first.fixed_discount, 31.5, 2)
            self.assertAlmostEqual(second.fixed_discount, 73.5, 2)

    def test_change_discount_on_invoice(self):
        if 'fixed_discount' not in self.env['account.move']._fields:
            self.skipTest('graffiti_invoice_custom not installed')
        (self.a | self.b).invoice_policy = 'order'
        order = self._order(fixed_discount=105)
        order.action_confirm()
        invoice = order._create_invoices()
        self.assertAlmostEqual(invoice.amount_total, 945.0, 2)
        invoice.fixed_discount = 210
        self.assertAlmostEqual(invoice.amount_total, 840.0, 2)
        self.assertEqual(len(invoice.invoice_line_ids.filtered('is_fixed_discount_line')), 1)
        self.assertEqual(order.invoice_status, 'invoiced')
        invoice.action_post()
        self.assertAlmostEqual(invoice.amount_total, 840.0, 2)

    def test_two_orders_one_invoice(self):
        (self.a | self.b).invoice_policy = 'order'
        orders = self._order(fixed_discount=105) | self._order(fixed_discount=50)
        orders.action_confirm()
        invoice = orders._create_invoices()
        self.assertEqual(len(invoice), 1)
        invoice.action_post()
        self.assertAlmostEqual(invoice.amount_total, 1945.0, 2)

    def test_down_payment(self):
        (self.a | self.b).invoice_policy = 'order'
        order = self._order(fixed_discount=50)  # 1000
        order.action_confirm()
        wizard = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order', active_ids=order.ids)
        wizard.create({'advance_payment_method': 'percentage', 'amount': 50}).create_invoices()
        advance = order.invoice_ids
        self.assertAlmostEqual(advance.amount_total, 500.0, 2)
        advance.action_post()
        wizard.create({'advance_payment_method': 'delivered'}).create_invoices()
        final = order.invoice_ids - advance
        final.action_post()
        self.assertAlmostEqual(final.amount_total, 500.0, 2)
