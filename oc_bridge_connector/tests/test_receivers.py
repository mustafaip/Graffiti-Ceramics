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

    def test_contact_person_not_merged_into_company(self):
        """Odoo copies the company's VAT onto its contacts: matching a person
        by VAT used to land on the company (recursive hierarchy error)."""
        company = self._partner(9010, name='Atlas Build', is_company=True, vat='100123456700003')
        person = self._partner(9011, name='Sara', email='sara@atlas.test', vat='100123456700003',
                               parent_match={'vat': '100123456700003', 'name': 'Atlas Build'})
        self.assertNotEqual(person, company)
        self.assertEqual(person.parent_id, company)
        order = self.env['sale.order'].browse(self.R._oc_receive_sale_order('write', {
            'source_reference': 'S-T-3',
            'partner_match': {'remote_id': 9011, 'vat': '100123456700003', 'name': 'Sara'},
            'lines': [],
        }, 9202)['local_id'])
        self.assertEqual(order.partner_id, person, 'order keeps the contact person')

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

    def test_tile_size_thickness_origin(self):
        Template = self.env['product.template']
        if 'tile_size_id' not in Template._fields:
            self.skipTest('product_tile_attributes not installed')
        data = {
            'name': 'Adresia - 120x240 - 9mm - Turkey', 'type': 'consu',
            'tile_size': '120x240', 'tile_thickness': '9mm', 'tile_origin': 'Turkey',
        }
        tmpl = Template.browse(self.R._oc_receive_product_template('write', data, 9120)['local_id'])
        self.assertEqual(tmpl.name, 'Adresia - 120x240 - 9mm - Turkey')
        self.assertEqual(tmpl.tile_size_id.name, '120x240')
        self.assertEqual(tmpl.tile_origin_id.name, 'Turkey')
        # A value the other side added to its list arrives too.
        data.update(name='Adresia - 120x240 - 9mm - Spain', tile_origin='Spain')
        self.R._oc_receive_product_template('write', data, 9120)
        self.assertEqual(tmpl.tile_origin_id.name, 'Spain')
        self.assertEqual(tmpl.name, 'Adresia - 120x240 - 9mm - Spain')
        payload = tmpl._oc_product_payload(tmpl)
        self.assertEqual((payload['tile_size'], payload['tile_origin']), ('120x240', 'Spain'))

    def test_duplicate_barcode_does_not_lose_product(self):
        self.env['product.template'].create({'name': 'Other', 'barcode': '6290000000001'})
        res = self.R._oc_receive_product_template('write', {
            'name': 'New Tile', 'default_code': 'NT1', 'barcode': '6290000000001',
        }, 9101)
        tmpl = self.env['product.template'].browse(res['local_id'])
        self.assertEqual(tmpl.name, 'New Tile')
        self.assertFalse(tmpl.barcode)

    def test_code_on_one_side_only_not_duplicated(self):
        existing = self.env['product.template'].create({'name': 'Marble Slab'})  # no code here
        res = self.R._oc_receive_product_template('write', {
            'name': 'Marble Slab', 'default_code': 'MS-1'}, 9102)
        self.assertEqual(res['local_id'], existing.id)
        self.assertEqual(existing.default_code, 'MS-1')

    def test_same_name_different_codes_stay_apart(self):
        a = self.env['product.template'].create({'name': 'Grout', 'default_code': 'G-WHITE'})
        res = self.R._oc_receive_product_template('write', {
            'name': 'Grout', 'default_code': 'G-GREY'}, 9103)
        self.assertNotEqual(res['local_id'], a.id)
        self.assertEqual(a.default_code, 'G-WHITE')

    def test_order_line_uses_product_link(self):
        # Two products share a name; the stored link picks the right one.
        self.env['product.template'].create({'name': 'Twin'})
        res = self.R._oc_receive_product_template('write', {'name': 'Twin', 'default_code': 'TW2'}, 9104)
        linked = self.env['product.template'].browse(res['local_id'])
        order = self.env['sale.order'].browse(self.R._oc_receive_sale_order('write', {
            'source_reference': 'S-T-2', 'partner_match': {'name': 'Walk-in'},
            'lines': [{'product_name': 'Twin', 'product_tmpl_remote_id': 9104,
                       'product_uom_qty': 1, 'price_unit': 5}],
        }, 9201)['local_id'])
        self.assertEqual(order.order_line.product_id, linked.product_variant_id)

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

    def test_pcs_and_box_lines(self):
        """"Pcs" has another size per product: matched by size, kept exactly."""
        if 'box_kind' not in self.env['uom.uom']._fields:
            self.skipTest('sale_box_rounding not installed')
        sqm = self.env.ref('uom.product_uom_square_meter')
        big, small = self.env['product.product'].create([
            {'name': 'Big Tile', 'uom_id': sqm.id, 'sqm_per_piece': 0.72, 'pieces_per_box': 2},
            # Full boxes here, sold loose by Community: 3 pieces must stay 3.
            {'name': 'Skirting', 'uom_id': sqm.id, 'sqm_per_piece': 0.06, 'pieces_per_box': 10}])
        order = self.env['sale.order'].browse(self.R._oc_receive_sale_order('write', {
            'source_reference': 'S-T-PCS', 'partner_match': {'name': 'Walk-in'},
            'lines': [
                {'product_name': 'Big Tile', 'product_uom_qty': 4, 'price_unit': 20, 'uom_name': 'Pcs',
                 'uom_kind': 'pcs', 'uom_factor': 0.72, 'piece_qty': 4, 'box_qty': 2},
                {'product_name': 'Skirting', 'product_uom_qty': 3, 'price_unit': 15, 'uom_name': 'Pcs',
                 'uom_kind': 'pcs', 'uom_factor': 0.06, 'piece_qty': 3, 'box_qty': 0.3},
                {'product_name': 'Big Tile', 'product_uom_qty': 2, 'price_unit': 40, 'uom_name': 'Box',
                 'uom_kind': 'box', 'uom_factor': 1.44, 'piece_qty': 4, 'box_qty': 2},
            ]}, 9210)['local_id'])
        lines = order.order_line.sorted('sequence')
        self.assertEqual(lines.mapped('sell_by'), ['pcs', 'pcs', 'box'])
        self.assertEqual(lines.mapped('product_uom_qty'), [4, 3, 2])
        self.assertEqual(lines.mapped('piece_qty'), [4, 3, 4])
        self.assertEqual([round(q, 2) for q in lines.mapped('box_area_qty')], [2.88, 0.18, 2.88])
        self.assertEqual(lines.mapped('price_subtotal'), [80, 45, 80])

    def test_product_pcs_unit_never_matched_by_name(self):
        if 'box_kind' not in self.env['uom.uom']._fields:
            self.skipTest('sale_box_rounding not installed')
        sqm = self.env.ref('uom.product_uom_square_meter')
        unit = self.env['uom.uom']._box_get('pcs', sqm, 0.4321)
        self.assertNotEqual(self.R._oc_find_uom('Pcs'), unit)
        res = self.R._oc_receive_uom_uom('write', {'name': 'Pcs', 'relative_factor': 1.0}, 9300)
        self.assertNotEqual(res['local_id'], unit.id)
        self.assertEqual(round(unit.relative_factor, 4), 0.4321)
