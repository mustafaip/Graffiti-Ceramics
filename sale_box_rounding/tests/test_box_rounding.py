# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged

from odoo.addons.sale_box_rounding.models import box_math


@tagged('post_install', '-at_install')
class TestBoxRounding(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Customer'})
        cls.tile = cls.env['product.product'].create({
            'name': 'Tile', 'type': 'consu', 'list_price': 10.0,
            'sqm_per_piece': 0.72, 'pieces_per_box': 2,
        })
        cls.plain = cls.env['product.product'].create({
            'name': 'Plain', 'type': 'consu', 'list_price': 10.0,
        })

    def _so(self, product, **line_vals):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, dict(product_id=product.id, **line_vals))],
        })

    def test_math_example(self):
        res = box_math.normalize('qty', 50, 0.72, 2)
        self.assertEqual(res, {'qty': 50.4, 'boxes': 35, 'pieces': 70})

    def test_math_exact_multiple_not_bumped(self):
        self.assertEqual(box_math.normalize('qty', 50.4, 0.72, 2)['boxes'], 35)

    def test_create_rounds_up(self):
        line = self._so(self.tile, product_uom_qty=50).order_line
        self.assertEqual(line.box_qty, 35)
        self.assertEqual(line.piece_qty, 70)
        self.assertAlmostEqual(line.product_uom_qty, 50.4)

    def test_write_qty(self):
        line = self._so(self.tile, product_uom_qty=1.44).order_line
        line.product_uom_qty = 3
        self.assertEqual((line.box_qty, line.piece_qty), (3, 6))
        self.assertAlmostEqual(line.product_uom_qty, 4.32)

    def test_write_boxes_and_pieces(self):
        line = self._so(self.tile, product_uom_qty=1).order_line
        line.box_qty = 10
        self.assertAlmostEqual(line.product_uom_qty, 14.4)
        self.assertEqual(line.piece_qty, 20)
        line.piece_qty = 7  # 7 pieces -> 4 boxes -> 8 pieces
        self.assertEqual(line.box_qty, 4)
        self.assertEqual(line.piece_qty, 8)
        self.assertAlmostEqual(line.product_uom_qty, 5.76)

    def test_product_without_factors_untouched(self):
        line = self._so(self.plain, product_uom_qty=50).order_line
        self.assertEqual(line.product_uom_qty, 50)
        self.assertEqual((line.box_qty, line.piece_qty), (0, 0))

    def test_math_piece_size_only(self):
        # No box size: whole pieces, boxes stay 0, typing boxes does nothing.
        self.assertEqual(box_math.normalize('pieces', 5, 0.72, 0),
                         {'qty': 3.6, 'boxes': 0, 'pieces': 5})
        self.assertEqual(box_math.normalize('qty', 3, 0.72, 0)['pieces'], 5)
        self.assertIsNone(box_math.normalize('boxes', 2, 0.72, 0))

    def test_math_rounded_qty_is_stable(self):
        # 3 x 0.333 = 0.999 -> stored as 1.00, must read back as 3 pieces.
        res = box_math.normalize('pieces', 3, 0.333, 0)
        self.assertEqual(res['qty'], 1.0)
        self.assertEqual(box_math.normalize('qty', res['qty'], 0.333, 0)['pieces'], 3)

    def test_pieces_drive_line(self):
        line = self._so(self.tile, piece_qty=9).order_line  # 9 pcs -> 5 boxes
        self.assertEqual((line.box_qty, line.piece_qty), (5, 10))
        self.assertAlmostEqual(line.product_uom_qty, 7.2)

    def test_piece_only_product(self):
        product = self.env['product.product'].create({
            'name': 'Slab', 'type': 'consu', 'sqm_per_piece': 1.8})
        line = self._so(product, piece_qty=4).order_line
        self.assertEqual((line.box_qty, line.piece_qty), (0, 4))
        self.assertAlmostEqual(line.product_uom_qty, 7.2)

    def test_unit_product_with_box_size(self):
        # Sold per piece (Units): 1 piece = 1 unit, rounded to whole boxes.
        product = self.env['product.product'].create({
            'name': 'Skirting', 'type': 'consu', 'pieces_per_box': 10,
            'uom_id': self.env.ref('uom.product_uom_unit').id})
        line = self._so(product, piece_qty=25).order_line
        self.assertEqual((line.box_qty, line.piece_qty), (3, 30))
        self.assertAlmostEqual(line.product_uom_qty, 30)

    def test_default_quantity_line(self):
        line = self._so(self.tile).order_line  # no quantity -> Odoo default 1
        self.assertEqual(line.box_qty, 1)
        self.assertAlmostEqual(line.product_uom_qty, 1.44)
