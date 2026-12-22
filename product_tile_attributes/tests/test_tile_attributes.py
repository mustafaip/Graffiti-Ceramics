# -*- coding: utf-8 -*-
from odoo.tools import mute_logger
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from ..models.tile_name import normalize_size, parse_name, size_area


@tagged('post_install', '-at_install')
class TestTileAttributes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Template = cls.env['product.template'].with_context(tracking_disable=True)
        cls.sqm = cls.env.ref('uom.product_uom_square_meter')
        cls.size = cls.env.ref('product_tile_attributes.tile_size_120x240')
        cls.size2 = cls.env.ref('product_tile_attributes.tile_size_60x120')
        cls.thick = cls.env.ref('product_tile_attributes.tile_thickness_9mm')
        cls.thick2 = cls.env.ref('product_tile_attributes.tile_thickness_12mm')
        cls.turkey = cls.env.ref('product_tile_attributes.tile_origin_turkey')

    def test_read_old_names(self):
        cases = {
            'Adresia Walnut-60x120-20mm': ('Adresia Walnut', '60x120', '20mm'),
            'ONICE REAL RUBBY FEATHER (120X240)-9MM': ('ONICE REAL RUBBY FEATHER', '120x240', '9mm'),
            'Portland Cream 1200x2700x6mm': ('Portland Cream', '120x270', '6mm'),
            'CALCUTTA GOLD-LUX ( 120X320 ) 12MM': ('CALCUTTA GOLD-LUX', '120x320', '12mm'),
            'Marquetry Original-60x120-9m': ('Marquetry Original', '60x120', '9mm'),
            'SAHARA NOIR 160X320': ('SAHARA NOIR', '160x320', None),
            'Single Lever Basin Mixer': ('Single Lever Basin Mixer', None, None),
            'Supply and installation 15x45 slim aluminium profile for sliding door':
                ('Supply and installation 15x45 slim aluminium profile for sliding door', None, None),
        }
        for name, expected in cases.items():
            self.assertEqual(parse_name(name), expected, name)
        self.assertEqual(normalize_size('120X280 '), '120x280')
        self.assertEqual(size_area('120x280'), 3.36)

    def test_lists(self):
        self.assertEqual(self.env.ref('product_tile_attributes.tile_size_120x280').sqm_per_piece, 3.36)
        size = self.env['product.tile.size'].create({'name': ' 100X100 '})
        self.assertEqual((size.name, size.sqm_per_piece), ('100x100', 1.0))
        self.assertEqual(self.env['product.tile.thickness'].create({'name': '10 MM'}).name, '10mm')
        self.assertEqual(sorted(self.env['product.tile.origin'].search([]).mapped('name'))[:5],
                         ['China', 'India', 'Italy', 'Malaysia', 'Turkey'])

    def test_name_is_built(self):
        tmpl = self.Template.create({
            'name': 'Adresia', 'uom_id': self.sqm.id, 'tile_size_id': self.size.id,
            'tile_thickness_id': self.thick.id, 'tile_origin_id': self.turkey.id,
        })
        self.assertEqual(tmpl.name, 'Adresia - 120x240 - 9mm - Turkey')
        self.assertEqual(tmpl.tile_design, 'Adresia')
        self.assertEqual(tmpl.sqm_per_piece, 2.88, '1.2 x 2.4')
        # Change one part: the name follows, the design stays.
        tmpl.tile_thickness_id = self.thick2
        self.assertEqual(tmpl.name, 'Adresia - 120x240 - 12mm - Turkey')
        tmpl.tile_size_id = self.size2
        self.assertEqual(tmpl.name, 'Adresia - 60x120 - 12mm - Turkey')
        self.assertEqual(tmpl.sqm_per_piece, 0.72)
        # Missing information is simply left out.
        tmpl.tile_origin_id = False
        self.assertEqual(tmpl.name, 'Adresia - 60x120 - 12mm')
        # Renaming the design keeps the parts.
        tmpl.name = 'Adresia Gold'
        self.assertEqual(tmpl.name, 'Adresia Gold - 60x120 - 12mm')
        tmpl.name = 'Adresia Gold - 60x120 - 12mm'
        self.assertEqual(tmpl.name, 'Adresia Gold - 60x120 - 12mm', 'not doubled')
        tmpl.write({'tile_size_id': False, 'tile_thickness_id': False})
        self.assertEqual(tmpl.name, 'Adresia Gold')

    def test_other_products_untouched(self):
        mixer = self.Template.create({'name': 'Basin Mixer - Italy'})
        mixer.name = 'Kitchen Mixer - Italy'
        self.assertEqual(mixer.name, 'Kitchen Mixer - Italy')
        self.assertFalse(mixer.tile_design)
        # A product in Units does not get an SQM per piece.
        unit_tile = self.Template.create({'name': 'Decor', 'tile_size_id': self.size.id})
        self.assertEqual(unit_tile.sqm_per_piece, 0.0)

    def test_form(self):
        form = Form(self.env['product.template'])
        form.name = 'Adresia'
        form.uom_id = self.sqm
        form.tile_size_id = self.size
        self.assertEqual(form.name, 'Adresia - 120x240')
        self.assertEqual(form.sqm_per_piece, 2.88)
        form.tile_thickness_id = self.thick
        form.tile_origin_id = self.turkey
        self.assertEqual(form.name, 'Adresia - 120x240 - 9mm - Turkey')
        form.tile_thickness_id = self.thick2
        self.assertEqual(form.name, 'Adresia - 120x240 - 12mm - Turkey')
        tmpl = form.save()
        self.assertEqual(tmpl.name, 'Adresia - 120x240 - 12mm - Turkey')

    def test_fill_from_old_names(self):
        old = self.Template.create({'name': 'Adresia Walnut-60x120-20mm', 'uom_id': self.sqm.id})
        mixer = self.Template.create({'name': 'Single Lever Basin Mixer'})
        self.Template._tile_fill_from_names(old | mixer)
        self.assertEqual(old.name, 'Adresia Walnut - 60x120 - 20mm')
        self.assertEqual(old.tile_size_id, self.size2)
        self.assertEqual(old.tile_thickness_id.name, '20mm')
        self.assertEqual(old.sqm_per_piece, 0.72)
        self.assertEqual(mixer.name, 'Single Lever Basin Mixer')

    def test_sales_and_invoice_reports(self):
        partner = self.env['res.partner'].create({'name': 'Report Customer'})
        products = []
        for origin, size in ((self.turkey, self.size), (self.env.ref(
                'product_tile_attributes.tile_origin_italy'), self.size2)):
            tmpl = self.Template.create({
                'name': 'Report Tile', 'list_price': 10,
                'tile_size_id': size.id, 'tile_thickness_id': self.thick.id,
                'tile_origin_id': origin.id, 'taxes_id': [(5,)], 'invoice_policy': 'order'})
            products.append(tmpl.product_variant_id)
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [(0, 0, {'product_id': p.id, 'product_uom_qty': q})
                           for p, q in zip(products, (10, 30))],
        })
        order.action_confirm()
        self.env.flush_all()
        groups = dict(self.env['sale.report']._read_group(
            [('name', '=', order.name)],
            ['tile_origin_id'], ['price_subtotal:sum']))
        self.assertEqual({o.name: round(v, 2) for o, v in groups.items()},
                         {'Turkey': 100.0, 'Italy': 300.0})
        design = self.env['sale.report']._read_group(
            [('name', '=', order.name)], ['tile_design'], ['__count'])
        self.assertEqual(design, [('Report Tile', 2)])

        invoice = order._create_invoices()
        invoice.action_post()
        self.env.flush_all()
        groups = dict(self.env['account.invoice.report']._read_group(
            [('move_id', '=', invoice.id)], ['tile_size_id'], ['price_subtotal:sum']))
        self.assertEqual({s.name: round(v, 2) for s, v in groups.items()},
                         {'120x240': 100.0, '60x120': 300.0})

    def test_duplicate(self):
        """Duplicate hands over the name in every language at once."""
        self.env['res.lang']._activate_lang('fr_FR')
        tmpl = self.Template.create({
            'name': 'Adresia', 'uom_id': self.sqm.id, 'tile_size_id': self.size.id,
            'tile_thickness_id': self.thick.id, 'tile_origin_id': self.turkey.id})
        tmpl.with_context(lang='fr_FR').name = 'Adresia FR'
        for source in (tmpl, tmpl.product_variant_id):
            copy = source.copy()
            copy = copy if copy._name == 'product.template' else copy.product_tmpl_id
            self.assertEqual(copy.name, 'Adresia (copy) - 120x240 - 9mm - Turkey')
            self.assertEqual(copy.tile_design, 'Adresia (copy)')
            self.assertEqual(copy.sqm_per_piece, 2.88)
            self.assertEqual((copy.tile_size_id, copy.tile_origin_id), (self.size, self.turkey))
        # Renaming the copy leaves no trace of "(copy)".
        copy.name = 'Bianco'
        self.assertEqual(copy.name, 'Bianco - 120x240 - 9mm - Turkey')
        self.assertIn('(copy)', self.Template.create({'name': 'Mixer'}).copy().name)

    def test_brand(self):
        """Reported per brand, in sales and in invoices; never in the name."""
        Brand = self.env['product.tile.brand']
        rak, other = Brand.create([{'name': ' RAK  Test '}, {'name': 'Other Test'}])
        self.assertEqual(rak.name, 'RAK Test')
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception), self.cr.savepoint():
            Brand.create({'name': 'rak test'})
        products = self.Template.create([
            {'name': 'Brand Tile', 'tile_size_id': self.size.id, 'tile_brand_id': rak.id,
             'taxes_id': [(5,)], 'invoice_policy': 'order'},
            {'name': 'Brand Basin', 'tile_brand_id': other.id,
             'taxes_id': [(5,)], 'invoice_policy': 'order'}]).product_variant_id
        self.assertEqual(products.mapped('name'), ['Brand Tile - 120x240', 'Brand Basin'])
        self.assertEqual(rak.product_count, 1)
        order = self.env['sale.order'].create({
            'partner_id': self.env['res.partner'].create({'name': 'Brand Customer'}).id,
            'order_line': [(0, 0, {'product_id': p.id, 'product_uom_qty': q, 'price_unit': 10})
                           for p, q in zip(products, (4, 7))]})
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        self.env.flush_all()
        expected = {rak: 40, other: 70}
        for model, domain in (('sale.report', [('name', '=', order.name)]),
                              ('account.invoice.report', [('move_id', '=', invoice.id)])):
            groups = dict(self.env[model]._read_group(domain, ['tile_brand_id'], ['price_subtotal:sum']))
            self.assertEqual({b: round(v, 2) for b, v in groups.items()}, expected, model)

    def test_brand_menu_opens_for_a_sales_manager(self):
        manager = new_test_user(self.env, 'brand_menu_manager', groups='sales_team.group_sale_manager')
        action = self.env.ref('product_tile_attributes.menu_sale_report_brand').action
        self.assertEqual(action.with_user(manager).run()['res_model'], 'sale.report')
