from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSampleInvoice(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Customer'})
        cls.product = cls.env['product.product'].create({
            'name': 'Sample Tile', 'list_price': 80.0, 'type': 'consu', 'invoice_policy': 'order'})
        cls.journal = cls.env['account.journal']._get_sample_journal(cls.env.company)

    def _number(self, name):
        self.assertRegex(name, r'^SAM-\d{3,}$')
        return int(name.split('-')[1])

    def _invoice(self, **vals):
        return self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.partner.id,
            'invoice_line_ids': [(0, 0, {'product_id': self.product.id, 'quantity': 2})], **vals})

    def test_own_numbers(self):
        normal = self._invoice()
        self.assertNotEqual(normal.journal_id, self.journal)
        self.assertEqual(normal.amount_untaxed, 160)
        normal.action_post()
        numbers = []
        for i, date in enumerate(('2026-12-20', '2026-12-21', '2027-01-05')):
            sample = self._invoice(is_sample=True, invoice_date=date)
            self.assertEqual((sample.amount_total, sample.journal_id), (0, self.journal))
            sample.action_post()
            numbers.append(self._number(sample.name))
        self.assertEqual(numbers, list(range(numbers[0], numbers[0] + 3)), 'no restart in January')
        if not self.env['account.move'].search_count(
                [('journal_id', '=', self.journal.id), ('name', '=like', 'SAM-%')]) > 3:
            self.assertEqual(numbers[0], 1)
        after = self._invoice()
        after.action_post()
        self.assertEqual(after.sequence_number, normal.sequence_number + 1, 'no gap in the normal numbers')
        self.assertTrue(normal.name.startswith(normal.journal_id.code))

    def test_tick_and_untick(self):
        with Form(self.env['account.move'].with_context(default_move_type='out_invoice')) as form:
            form.partner_id = self.partner
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product
            form.is_sample = True
        move = form.record
        self.assertEqual((move.amount_untaxed, move.journal_id), (0, self.journal))
        move.invoice_line_ids.price_unit = 10
        move.write({'invoice_line_ids': [(1, move.invoice_line_ids.id, {'price_unit': 10})]})
        self.assertEqual(move.amount_untaxed, 0, 'a sample stays free')
        with Form(move) as form:
            form.is_sample = False
        self.assertNotEqual(move.journal_id, self.journal)
        self.assertEqual(move.amount_untaxed, 80)

    def test_menu(self):
        with Form(self.env['account.move'].with_context(
                default_move_type='out_invoice', sample_invoice=True)) as form:
            form.partner_id = self.partner
            with form.invoice_line_ids.new() as line:
                line.product_id = self.product
        self.assertTrue(form.record.is_sample)
        self.assertEqual(form.record.amount_total, 0)

    def test_from_quotation(self):
        with Form(self.env['sale.order']) as form:
            form.partner_id = self.partner
            with form.order_line.new() as line:
                line.product_id = self.product
                line.product_uom_qty = 3
            form.is_sample = True
        order = form.record
        self.assertEqual(order.amount_total, 0)
        order.order_line.price_unit = 5
        self.assertEqual(order.amount_total, 0)
        normal = order.copy({'is_sample': False})
        normal._recompute_prices()
        self.assertEqual(normal.amount_untaxed, 240)
        (order | normal).action_confirm()
        invoices = (order | normal)._create_invoices()
        self.assertEqual(len(invoices), 2, 'never mixed on one invoice')
        invoices.action_post()
        self._number(order.invoice_ids.name)
        self.assertEqual(order.invoice_ids.amount_total, 0)
        self.assertEqual(order.invoice_ids.payment_state, 'paid')
        self.assertEqual(order.invoice_status, 'invoiced')
        self.assertFalse(normal.invoice_ids.is_sample)
        html = str(self.env['ir.qweb']._render('account.report_invoice_document', {
            'o': order.invoice_ids, 'docs': order.invoice_ids, 'lang': 'en_US', 'proforma': False,
            'res_company': order.company_id}))
        self.assertIn('Sample Invoice', html)
        self.assertIn('Free of Cost', html)

    def test_credit_note(self):
        sample = self._invoice(is_sample=True)
        sample.action_post()
        refund = sample._reverse_moves()
        refund.action_post()
        self.assertRegex(refund.name, r'^RSAM-\d{3}$')
