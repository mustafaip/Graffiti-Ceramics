# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSender(TransactionCase):
    """Community side: what gets queued and in which order it is sent.
    The HTTP call is replaced by a recorder."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['oc.connector.settings'].get_singleton().write({
            'role': 'community', 'remote_url': 'http://remote.test', 'api_key': 'k'})
        cls.Queue = cls.env['oc.connector.queue'].sudo()
        cls.customer = cls.env['res.partner'].create({'name': 'Cust', 'vat': '100000000000003'})
        cls.product = cls.env['product.product'].create({'name': 'New Tile', 'default_code': 'NT'})
        cls.Queue.search([]).unlink()  # start from an empty queue

    def _jobs(self, model):
        return self.Queue.search([('model', '=', model), ('state', '=', 'pending')])

    def test_empty_quotation_not_sent(self):
        order = self.env['sale.order'].create({'partner_id': self.customer.id})
        self.assertFalse(self._jobs('sale.order').filtered(lambda j: j.res_id == order.id))

    def test_catalog_style_line_sends_order(self):
        order = self.env['sale.order'].create({'partner_id': self.customer.id})
        # The Catalog creates lines directly, never writing the order.
        self.env['sale.order.line'].create({'order_id': order.id, 'product_id': self.product.id})
        self.assertTrue(self._jobs('sale.order').filtered(lambda j: j.res_id == order.id))

    def test_customer_and_products_sent_before_order(self):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [(0, 0, {'product_id': self.product.id})]})
        job = self._jobs('sale.order').filtered(lambda j: j.res_id == order.id)
        sent = []
        counter = iter(range(5000, 6000))

        def fake_send(_self, model, operation, payload, local_id):
            sent.append(model)
            return {'success': True, 'local_id': next(counter), 'outcome': 'created'}

        Mixin = type(self.env['oc.connector.mixin'])
        with patch.object(Mixin, '_oc_send_raw', fake_send):
            self.assertTrue(self.Queue._retry_one(job))
        self.assertEqual(sent[-1], 'sale.order')
        self.assertIn('res.partner', sent[:-1])
        self.assertIn('product.template', sent[:-1])
        # Second send: both are known now, only the order goes.
        sent.clear()
        with patch.object(Mixin, '_oc_send_raw', fake_send):
            self.Queue._retry_one(job)
        self.assertEqual(sent, ['sale.order'])

    def test_failed_dependency_holds_order(self):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [(0, 0, {'product_id': self.product.id})]})
        job = self._jobs('sale.order').filtered(lambda j: j.res_id == order.id)

        def fake_send(_self, model, operation, payload, local_id):
            if model == 'product.template':
                raise ValueError('remote refused the product')
            return {'success': True, 'local_id': 1, 'outcome': 'created'}

        with patch.object(type(self.env['oc.connector.mixin']), '_oc_send_raw', fake_send):
            self.assertFalse(self.Queue._retry_one(job))
        self.assertEqual(job.state, 'failed')
        self.assertIn('could not be sent first', job.last_error)

    def test_discount_travels(self):
        """What Community sends for a discounted order arrives the same."""
        Order = self.env['sale.order']
        if 'fixed_discount' not in Order._fields:
            self.skipTest('graffiti_sale_discount not installed')
        self.product.write({'list_price': 100, 'taxes_id': False})
        lines = [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 5}),
                 (0, 0, {'product_id': self.product.id, 'product_uom_qty': 5})]
        source = Order.create({'partner_id': self.customer.id, 'order_line': lines, 'fixed_discount': 600})
        self.assertEqual(source.amount_total, 400)
        payload = source._oc_order_payload(source)
        self.assertEqual(len(payload['lines']), 2, 'the discount is a figure, not a product')
        self.assertNotIn(self.env.company.sale_discount_product_id,
                         source._oc_sync_dependencies()[1][1].product_variant_id)
        receiver = self.env['oc.connector.mixin'].sudo()

        def receive(ref=9900):
            payload = source._oc_order_payload(source)
            payload['source_reference'] = 'COMM-%s' % ref
            return Order.browse(receiver._oc_receive_sale_order('write', payload, ref)['local_id'])
        order = receive()
        # Each line alone (500) is smaller than the discount: applied at the end.
        self.assertEqual((order.amount_total, order.fixed_discount), (400, 600))
        source.fixed_discount = 100
        self.assertEqual(receive(), order)
        self.assertEqual((order.amount_total, len(order.order_line)), (900, 3))
        # Confirmed on Enterprise: a re-send is fine, a changed discount is reported.
        source.fixed_discount = 50
        order = receive(9901)
        order.with_context(oc_connector_sync=True).sudo().action_confirm()
        receive(9901)
        source.fixed_discount = 70
        with self.assertRaises(UserError):
            receive(9901)

    def test_running_metre_travels(self):
        metre = self.env['uom.uom'].create({'name': 'Running Mtr Test'})
        self.product.uom_id = metre
        source = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 2.5})]})
        payload = source._oc_order_payload(source)
        payload['source_reference'] = 'COMM-RM'
        order = self.env['sale.order'].browse(self.env['oc.connector.mixin'].sudo()._oc_receive_sale_order(
            'write', payload, 9950)['local_id'])
        self.assertEqual((order.order_line.product_uom_id, order.order_line.product_uom_qty), (metre, 2.5))

    def test_missing_unit_is_created(self):
        """A unit only the sender has must not turn into "Units" here."""
        mixin = self.env['oc.connector.mixin'].sudo()
        metre = self.env['uom.uom'].create({'name': 'Running Mtr Test'})
        roll = self.env['uom.uom'].create(
            {'name': 'Roll Test', 'relative_uom_id': metre.id, 'relative_factor': 25})
        self.product.uom_id = roll
        data = self.product.product_tmpl_id._oc_product_payload(self.product.product_tmpl_id)
        self.assertEqual(data['uom_name'], 'Roll Test')
        # As if this database had never seen either unit.
        roll.name, metre.name = 'Roll Old', 'Metre Old'
        uom = mixin._oc_find_uom(data['uom_name'], data['uom_relative'])
        self.assertEqual((uom.name, uom.relative_uom_id.name, uom.relative_factor),
                         ('Roll Test', 'Running Mtr Test', 25))
        self.assertEqual(mixin._oc_find_uom('roll test', data['uom_relative']), uom, "never twice")
        self.assertFalse(mixin._oc_find_uom('Unknown Unit'), "older sender: not invented")

    def test_brand_travels(self):
        """A brand the receiving side lacks is created there, once."""
        if 'tile_brand_id' not in self.product._fields:
            self.skipTest('product_tile_attributes not installed')
        Brand = self.env['product.tile.brand']
        tmpl = self.product.product_tmpl_id
        tmpl.tile_brand_id = Brand.create({'name': 'Brand Test'})
        self.assertTrue(self._jobs('product.template').filtered(lambda j: j.res_id == tmpl.id))
        data = tmpl._oc_product_payload(tmpl)
        self.assertEqual(data['tile_brand'], 'Brand Test')
        tmpl.tile_brand_id = False
        Brand.search([('name', '=', 'Brand Test')]).unlink()
        receiver = self.env['oc.connector.mixin'].sudo()
        data.update(name='Branded Elsewhere', default_code='BRX', barcode=False,
                    _match_key={'default_code': 'BRX', 'name': 'Branded Elsewhere'})
        for _i in range(2):
            receiver._oc_receive_product_template('write', dict(data), 987654)
        product = self.env['product.template'].search([('default_code', '=', 'BRX')])
        self.assertEqual((len(product), product.tile_brand_id.name), (1, 'Brand Test'))
        self.assertEqual(Brand.search_count([('name', '=ilike', 'brand test')]), 1)
