# -*- coding: utf-8 -*-
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSellBy(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Customer'})
        sqm = cls.env.ref('uom.product_uom_square_meter')
        common = {'type': 'consu', 'uom_id': sqm.id, 'taxes_id': False, 'invoice_policy': 'order'}
        cls.tile = cls.env['product.product'].create(dict(
            common, name='Tile', list_price=50.0, sqm_per_piece=0.36, pieces_per_box=4))
        cls.skirting = cls.env['product.product'].create(dict(
            common, name='Skirting', list_price=250.0, sqm_per_piece=0.06, pieces_per_box=10,
            sell_by='pcs', full_boxes_only=False))

    def _line(self, product, **vals):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, dict(product_id=product.id, **vals))],
        }).order_line

    def assertLine(self, line, qty, pieces, boxes, area, subtotal):
        self.assertAlmostEqual(line.product_uom_qty, qty, 2)
        self.assertAlmostEqual(line.piece_qty, pieces, 2)
        self.assertAlmostEqual(line.box_qty, boxes, 2)
        self.assertAlmostEqual(line.box_area_qty, area, 2)
        self.assertAlmostEqual(line.price_subtotal, subtotal, 2)

    def test_sell_by_each_unit(self):
        self.assertLine(self._line(self.tile, piece_qty=10), 4.32, 12, 3, 4.32, 216)
        # 20 per piece: 12 pieces = 240, not 4.32 x 20
        self.assertLine(self._line(self.tile, sell_by='pcs', product_uom_qty=10, price_unit=20),
                        12, 12, 3, 4.32, 240)
        self.assertLine(self._line(self.tile, sell_by='box', product_uom_qty=2), 2, 8, 2, 2.88, 144)

    def test_loose_pieces(self):
        line = self._line(self.skirting, product_uom_qty=3)
        self.assertEqual(line.sell_by, 'pcs')
        self.assertLine(line, 3, 3, 0.3, 0.18, 45)
        line.piece_qty = 0.5
        self.assertLine(line, 0.5, 0.5, 0.05, 0.03, 7.5)
        line.box_qty = 0.5
        self.assertLine(line, 5, 5, 0.5, 0.3, 75)

    def test_switch_unit_keeps_goods(self):
        line = self._line(self.tile, product_uom_qty=4.32)
        for sell_by, qty in (('pcs', 12), ('box', 3), ('sqm', 4.32)):
            line.sell_by = sell_by
            self.assertLine(line, qty, 12, 3, 4.32, 216)

    def test_form(self):
        with Form(self.env['sale.order']) as order:
            order.partner_id = self.partner
            with order.order_line.new() as line:
                line.product_id = self.tile
                line.sell_by = 'pcs'
                line.piece_qty = 10
                self.assertEqual((line.product_uom_qty, line.box_qty), (12, 3))
                line.price_unit = 20
            with order.order_line.new() as line:
                line.product_id = self.skirting
                line.piece_qty = 0.5
                self.assertEqual(line.product_uom_qty, 0.5)
        first, second = order.record.order_line
        self.assertLine(first, 12, 12, 3, 4.32, 240)
        self.assertLine(second, 0.5, 0.5, 0.05, 0.03, 7.5)

    def test_invoice_follows(self):
        line = self._line(self.tile, sell_by='pcs', product_uom_qty=10, price_unit=20)
        line.order_id.sudo().action_confirm()
        inv_line = line.order_id._create_invoices().invoice_line_ids
        self.assertEqual((inv_line.quantity, inv_line.price_subtotal), (12, 240))
        self.assertEqual(inv_line.product_uom_id.name, 'Pcs')
        if 'piece_qty' in inv_line._fields:  # invoice columns: Enterprise only
            self.assertEqual((inv_line.piece_qty, inv_line.box_qty), (12, 3))

    def test_delivery_in_product_unit(self):
        if 'stock.move' not in self.env:
            self.skipTest('stock not installed')
        self.tile.is_storable = True
        location = self.env['stock.warehouse'].search(
            [('company_id', '=', self.env.company.id)], limit=1).lot_stock_id
        self.env['stock.quant']._update_available_quantity(self.tile, location, 100)
        line = self._line(self.tile, sell_by='pcs', product_uom_qty=12)
        line.order_id.sudo().action_confirm()
        picking = line.order_id.picking_ids
        picking.action_assign()
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertAlmostEqual(self.tile.qty_available, 100 - 4.32, 2)
        self.assertAlmostEqual(line.qty_delivered, 12, 2)

    def test_other_units(self):
        """Units and running metres show their own unit; tiles show SQM."""
        metre = self.env['uom.uom'].create({'name': 'Running Mtr'})
        rail, tap = self.env['product.product'].create([
            {'name': 'Rail', 'type': 'consu', 'uom_id': metre.id, 'list_price': 10},
            {'name': 'Tap', 'type': 'consu', 'list_price': 10}])
        for product, unit in ((rail, 'Running Mtr'), (tap, 'Units')):
            line = self._line(product, product_uom_qty=2.5)
            self.assertFalse(line.box_conversion_active)
            self.assertEqual(line.product_uom_id.name, unit)
            self.assertEqual(line.price_subtotal, 25)
        self.assertEqual(self._line(self.tile).box_unit_name, 'SQM')
        # Sold by length in 2.4 m pieces.
        rail.write({'sqm_per_piece': 2.4, 'full_boxes_only': False})
        line = self._line(rail, piece_qty=2)
        self.assertEqual((line.box_unit_name, line.product_uom_qty), ('Running Mtr', 4.8))
