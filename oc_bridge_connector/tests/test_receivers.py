# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestReceivers(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.R = cls.env['oc.connector.mixin'].sudo()

    def _partner(self, remote_id, **data):
        data.setdefault('_match_key', {k: data.get(k) for k in ('vat', 'email', 'name')})
        return self.env['res.partner'].browse(
            self.R._oc_receive_res_partner('write', data, remote_id)['local_id'])

    def test_vat_always_arrives(self):
        # A VAT the local country rules would refuse must not drop the contact.
        partner = self._partner(9001, name='Gulf Tiles LLC', is_company=True,
                                country_code='BE', vat='BE-NOT-A-VAT')
        self.assertEqual(partner.name, 'Gulf Tiles LLC')
        self.assertTrue(partner.vat)

    def test_placeholder_from_order_is_completed(self):
        # The order arrived first and created the customer without a VAT.
        placeholder = self.R._oc_partner_from_match({'name': 'Atlas Build', 'email': 'ap@atlas.test'})
        partner = self._partner(9002, name='Atlas Build', email='ap@atlas.test',
                                vat='100123456700003', street='Street 1')
        self.assertEqual(partner, placeholder, 'matched by email, not duplicated')
        self.assertEqual(partner.vat, '100123456700003')
        self.assertEqual(partner.street, 'Street 1')

    def test_same_name_other_vat_not_merged(self):
        a = self._partner(9003, name='Star Trading', vat='111111111111111')
        b = self._partner(9004, name='Star Trading', vat='222222222222222')
        self.assertNotEqual(a, b)

    def test_link_only_fills_blanks(self):
        existing = self.env['res.partner'].create({'name': 'Old Co', 'email': 'x@old.test',
                                                    'phone': '123'})
        self._partner(9005, name='Old Co', email='x@old.test', vat='300000000000003',
                      phone='999', _link_only=True)
        self.assertEqual(existing.vat, '300000000000003', 'empty VAT filled in')
        self.assertEqual(existing.phone, '123', 'existing value kept')

    def test_product_fields(self):
        res = self.R._oc_receive_product_template('write', {
            'name': 'Porcelain 60x60', 'default_code': 'P6060', 'type': 'consu',
            'list_price': 50, 'categ_name': 'All / Tiles / Porcelain',
            'description_sale': 'Matt finish', 'weight': 25.5,
        }, 9100)
        tmpl = self.env['product.template'].browse(res['local_id'])
        self.assertEqual(tmpl.categ_id.complete_name, 'All / Tiles / Porcelain')
        self.assertEqual(tmpl.description_sale, 'Matt finish')
        self.assertEqual(tmpl.weight, 25.5)

    def test_duplicate_barcode_does_not_lose_product(self):
        self.env['product.template'].create({'name': 'Other', 'barcode': '6290000000001'})
        res = self.R._oc_receive_product_template('write', {
            'name': 'New Tile', 'default_code': 'NT1', 'barcode': '6290000000001',
        }, 9101)
        tmpl = self.env['product.template'].browse(res['local_id'])
        self.assertEqual(tmpl.name, 'New Tile')
        self.assertFalse(tmpl.barcode)

    def test_order_line_without_reference(self):
        product = self.env['product.product'].create({'name': 'No Code Item'})
        res = self.R._oc_receive_sale_order('write', {
            'source_reference': 'S-T-1',
            'partner_match': {'name': 'Walk-in'},
            'lines': [
                {'display_type': 'line_section', 'name': 'Ground floor'},
                {'product_name': 'No Code Item', 'name': 'No Code Item',
                 'product_uom_qty': 2, 'price_unit': 10},
            ],
        }, 9200)
        order = self.env['sale.order'].browse(res['local_id'])
        lines = order.order_line.sorted('sequence')
        self.assertEqual(lines[0].display_type, 'line_section')
        self.assertEqual(lines[1].product_id, product)
