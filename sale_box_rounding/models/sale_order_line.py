# -*- coding: utf-8 -*-
from odoo import api, fields, models

from . import box_math
from .product import SELL_BY

# Writing any of these can change the box maths.
BOX_TRIGGER_FIELDS = {'product_uom_qty', 'box_qty', 'piece_qty', 'product_id',
                      'product_uom_id', 'sell_by'}
# Units shown as "SQM".
SQM_NAMES = {'sqm', 'sq.m', 'sq m', 'm2', 'm²', 'square meter', 'square metre'}
# Which field the user actually typed -> which driver the maths starts from.
DRIVERS = (('product_uom_qty', 'qty'), ('box_qty', 'boxes'), ('piece_qty', 'pieces'))


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    sell_by = fields.Selection(
        SELL_BY, string='Sell By', compute='_compute_sell_by', store=True, readonly=False,
        help='The quantity, the unit price and the total follow this unit. '
             'Stock still moves in the product unit.')
    piece_qty = fields.Float(
        string='Pieces', copy=True, digits=(16, 2),
        help='You can type it: the quantity and the boxes follow. Rounded up to whole '
             'boxes when the product is sold in full boxes only.')
    box_qty = fields.Float(
        string='Boxes', copy=True, digits=(16, 2),
        help='You can type it: the quantity and the pieces follow.')
    box_area_qty = fields.Float(
        string='SQM', digits='Product Unit', compute='_compute_box_area_qty',
        help='The line in the product unit: this is what leaves the stock.')
    box_unit_name = fields.Char(
        compute='_compute_box_unit_name',
        help="The product's own unit, shown in Sell By (SQM, Running Mtr...).")
    box_conversion_active = fields.Boolean(compute='_compute_box_conversion_active')
    box_entry_active = fields.Boolean(compute='_compute_box_conversion_active')

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @api.model
    def _box_factors(self, product):
        """(size of one piece in the product's unit, pieces per box)."""
        return product._box_factors()

    @api.model
    def _box_is_active(self, product, uom):
        """Conversion applies to a product whose piece size is known, sold in
        its own unit (e.g. SQM) or in its Pcs / Box unit."""
        return bool(
            product
            and box_math.can_convert(*product._box_factors())
            and (not uom or product._box_sell_by(uom)))

    @api.model
    def _box_values(self, product, uom, driver, value, pieces_hint=None):
        """{'product_uom_qty', 'box_qty', 'piece_qty'} or {} (nothing to do)."""
        if not self._box_is_active(product, uom):
            return {}
        res = box_math.compute(
            driver, value, *product._box_factors(),
            sell_by=product._box_sell_by(uom or product.uom_id),
            full_boxes=product.full_boxes_only,
            qty_digits=self.env['decimal.precision'].precision_get('Product Unit'),
            pieces_hint=pieces_hint)
        if not res:
            return {}
        return {
            'product_uom_qty': res['sell_qty'],
            'box_qty': res['boxes'],
            'piece_qty': res['pieces'],
        }

    def _box_sync_from_qty(self):
        """Re-round saved lines from their current quantity (used after a
        product / unit change or when a line was created without a quantity)."""
        for line in self:
            if line.display_type:
                continue
            if line._box_is_active(line.product_id, line.product_uom_id):
                vals = line._box_values(
                    line.product_id, line.product_uom_id, 'qty', line.product_uom_qty,
                    pieces_hint=line.piece_qty)
            else:
                vals = {'box_qty': 0, 'piece_qty': 0}
            vals = {k: v for k, v in vals.items() if line[k] != v}
            if vals:
                line.with_context(skip_box_rounding=True).write(vals)

    # ------------------------------------------------------------------
    # computes / onchanges (live feedback in the form)
    # ------------------------------------------------------------------
    @api.depends('product_id', 'display_type')
    def _compute_product_uom_id(self):
        super()._compute_product_uom_id()
        for line in self:
            if line.product_id and not line.display_type and line.product_id._box_factors()[0]:
                line.product_uom_id = line.product_id._box_default_uom()

    @api.depends('product_id', 'product_uom_id')
    def _compute_sell_by(self):
        for line in self:
            active = line._box_is_active(line.product_id, line.product_uom_id)
            line.sell_by = active and line.product_id._box_sell_by(line.product_uom_id)

    @api.depends('product_id')
    def _compute_box_unit_name(self):
        sqm = self.env.ref('uom.product_uom_square_meter', raise_if_not_found=False)
        for line in self:
            uom = line.product_id.uom_id
            is_sqm = uom == sqm or (uom.name or '').strip().lower() in SQM_NAMES
            line.box_unit_name = 'SQM' if is_sqm else uom.name

    @api.depends('product_id', 'product_uom_id', 'product_uom_qty', 'display_type')
    def _compute_box_area_qty(self):
        for line in self:
            line.box_area_qty = line.product_uom_id._compute_quantity(
                line.product_uom_qty, line.product_id.uom_id, rounding_method='HALF-UP'
            ) if line.box_conversion_active else 0.0

    @api.depends('product_id', 'product_uom_id', 'display_type')
    def _compute_box_conversion_active(self):
        for line in self:
            active = bool(
                not line.display_type
                and line._box_is_active(line.product_id, line.product_uom_id))
            line.box_conversion_active = active
            line.box_entry_active = active and box_math.can_use_boxes(
                *line._box_factors(line.product_id))

    def _box_apply_onchange(self, driver, value):
        for line in self:
            if line.box_conversion_active:
                vals = line._box_values(
                    line.product_id, line.product_uom_id, driver, value,
                    pieces_hint=line.piece_qty)
            else:
                vals = {'box_qty': 0, 'piece_qty': 0} if (line.box_qty or line.piece_qty) else {}
            changed = {k: v for k, v in vals.items() if line[k] != v}
            if changed:
                line.update(changed)

    @api.onchange('sell_by')
    def _onchange_sell_by(self):
        """Same goods, other unit: 4.32 SQM becomes 12 Pcs."""
        for line in self:
            if not line.box_conversion_active or not line.sell_by:
                continue
            uom = line.product_id._box_uom(line.sell_by)
            if not uom:  # e.g. Box on a product without a box size
                line.sell_by = line.product_id._box_sell_by(line.product_uom_id)
                return {'warning': {
                    'title': self.env._('No box size'),
                    'message': self.env._('Fill in "Pieces per Box" on the product first.')}}
            if uom != line.product_uom_id:
                pieces = line.piece_qty
                line.product_uom_id = uom
                line._box_apply_onchange('pieces', pieces)

    @api.onchange('product_id', 'product_uom_id', 'product_uom_qty')
    def _onchange_box_from_qty(self):
        for line in self:
            line._box_apply_onchange('qty', line.product_uom_qty)

    @api.onchange('box_qty')
    def _onchange_box_qty(self):
        for line in self:
            line._box_apply_onchange('boxes', line.box_qty)

    @api.onchange('piece_qty')
    def _onchange_piece_qty(self):
        for line in self:
            line._box_apply_onchange('pieces', line.piece_qty)

    # ------------------------------------------------------------------
    # server side (API, imports, quotation templates, copies...)
    # ------------------------------------------------------------------
    @api.model
    def _box_vals_uom(self, vals, product, current_uom=None):
        """The line's unit after `vals`; `sell_by` given alone sets it."""
        if vals.get('product_uom_id'):
            return self.env['uom.uom'].browse(vals['product_uom_id'])
        if vals.get('sell_by') and box_math.can_convert(*product._box_factors()):
            uom = product._box_uom(vals['sell_by'])
            if uom:
                vals['product_uom_id'] = uom.id
                return uom
        if current_uom and not vals.get('product_id'):
            return current_uom
        return product._box_default_uom()

    @api.model_create_multi
    def create(self, vals_list):
        skip = self.env.context.get('skip_box_rounding')
        needs_sync = []
        for vals in vals_list:
            if vals.get('display_type') or not vals.get('product_id'):
                needs_sync.append(False)
                continue
            product = self.env['product.product'].browse(vals['product_id'])
            uom = self._box_vals_uom(vals, product)
            if skip:
                needs_sync.append(False)
                continue
            driver = next(((d, vals[f]) for f, d in DRIVERS if f in vals), None)
            if driver:
                vals.update(self._box_values(
                    product, uom, *driver, pieces_hint=vals.get('piece_qty')))
                needs_sync.append(False)
            else:
                needs_sync.append(True)  # quantity comes from Odoo's default
        lines = super().create(vals_list)
        lines.filtered(lambda l: needs_sync[lines.ids.index(l.id)])._box_sync_from_qty()
        return lines

    def write(self, vals):
        if self.env.context.get('skip_box_rounding') or not BOX_TRIGGER_FIELDS & vals.keys():
            return super().write(vals)
        driver = next(((d, vals[f]) for f, d in DRIVERS if f in vals), None)
        res = True
        for line in self:
            line_vals = dict(vals)
            product = (self.env['product.product'].browse(vals['product_id'])
                       if vals.get('product_id') else line.product_id)
            uom = self._box_vals_uom(line_vals, product, line.product_uom_id)
            line_driver = driver
            if not driver and vals.get('sell_by') and not vals.get('product_id'):
                line_driver = ('pieces', line.piece_qty)  # same goods, other unit
            if line_driver:
                line_vals.update(self._box_values(
                    product, uom, *line_driver,
                    pieces_hint=vals.get('piece_qty', line.piece_qty)))
            res &= super(SaleOrderLine, line).write(line_vals)
            if not line_driver:
                # product / unit changed only: let Odoo recompute, then re-round.
                line._box_sync_from_qty()
        return res
