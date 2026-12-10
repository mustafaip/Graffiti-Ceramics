# -*- coding: utf-8 -*-
from unittest.mock import patch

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
