# -*- coding: utf-8 -*-
from odoo import api, fields, models

from . import box_math

SQM_PER_PIECE_HELP = (
    'Area (in the product\'s unit, normally SQM) of ONE piece, e.g. 0.72.')
PIECES_PER_BOX_HELP = (
    'Number of pieces in ONE box, e.g. 2. Together with "SQM per Piece" this '
    'gives the SQM per box that sale quantities are rounded up to.')

SELL_BY = [('sqm', 'SQM'), ('pcs', 'Pcs'), ('box', 'Box')]
SELL_BY_HELP = (
    'Unit proposed on new quotation lines; it can be changed per line. The '
    'price and the total follow it. Stock always moves in the product unit.')
FULL_BOXES_HELP = (
    'On: quantities are rounded up to full boxes (tiles). Off: loose and '
    'part quantities such as 3 or 0.5 pieces are accepted (skirting).')


class ProductProduct(models.Model):
    _inherit = 'product.product'

    # Stored per variant: every size packs a different number of pieces.
    sqm_per_piece = fields.Float(
        string='SQM per Piece', digits=(16, 4), help=SQM_PER_PIECE_HELP)
    pieces_per_box = fields.Integer(
        string='Pieces per Box', help=PIECES_PER_BOX_HELP)
    sqm_per_box = fields.Float(
        string='SQM per Box', digits=(16, 4),
        compute='_compute_sqm_per_box')

    sell_by = fields.Selection(
        SELL_BY, string='Sell By', default='sqm', required=True, help=SELL_BY_HELP)
    full_boxes_only = fields.Boolean(
        string='Full Boxes Only', default=True, help=FULL_BOXES_HELP)

    @api.depends('sqm_per_piece', 'pieces_per_box')
    def _compute_sqm_per_box(self):
        for product in self:
            product.sqm_per_box = product.sqm_per_piece * product.pieces_per_box

    def _box_factors(self):
        """(size of one piece in the product's unit, pieces per box)."""
        if not self:
            return 0.0, 0
        size = self.sqm_per_piece
        if not size and self.pieces_per_box > 0:
            unit = self.env.ref('uom.product_uom_unit', raise_if_not_found=False)
            if unit and self.uom_id == unit:
                size = 1.0
        return size, self.pieces_per_box

    def _box_uom(self, sell_by, create=True):
        """Unit for selling this product by 'sqm' (its own unit), 'pcs' or
        'box'; empty when the product has no such size."""
        self.ensure_one()
        size, per_box = self._box_factors()
        factor = round({'sqm': 1.0, 'pcs': size, 'box': size * per_box}[sell_by], 6)
        if factor <= 0:
            return self.env['uom.uom']
        if sell_by == 'sqm' or (sell_by == 'pcs' and factor == 1.0):
            return self.uom_id
        return self.env['uom.uom']._box_get(sell_by, self.uom_id, factor, create=create)

    def _box_sell_by(self, uom):
        """'pcs' / 'box' / 'sqm' for a unit of this product, else False."""
        if not self or not uom:
            return False
        size, per_box = self._box_factors()
        if uom == self.uom_id:
            return 'pcs' if round(size, 6) == 1.0 else 'sqm'
        kind = uom.sudo().box_kind
        if not kind or uom.sudo().relative_uom_id != self.uom_id:
            return False
        factor = size if kind == 'pcs' else size * per_box
        return kind if round(uom.sudo().relative_factor, 6) == round(factor, 6) else False

    def _box_delivery_values(self, qty, uom):
        """{'pieces', 'boxes'} as text for a delivered quantity, or False. Never
        rounded up to full boxes: a delivery note shows what really leaves."""
        size, per_box = self._box_factors()
        if not qty or not uom or not box_math.can_convert(size, per_box):
            return False
        area = uom._compute_quantity(qty, self.uom_id, round=False)
        digits = self.env['decimal.precision'].precision_get('Product Unit')
        pieces, boxes = box_math.split(area, size, per_box, digits)
        return {'pieces': '%g' % pieces, 'boxes': '%g' % boxes if boxes else ''}

    def _box_default_uom(self):
        return self._box_uom(self.sell_by or 'sqm') or self.uom_id

    def _get_available_uoms(self):
        res = super()._get_available_uoms()
        if self and self._box_factors()[0]:
            create = not getattr(self.env.cr, 'readonly', False)
            for kind in ('pcs', 'box'):
                res |= self._box_uom(kind, create=create)
        return res


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    # Same pattern as Internal Reference / Barcode: stored on the variant,
    # edited on the template while it has a single variant.
    sqm_per_piece = fields.Float(
        string='SQM per Piece', digits=(16, 4),
        compute='_compute_box_factors', inverse='_inverse_sqm_per_piece',
        help=SQM_PER_PIECE_HELP)
    pieces_per_box = fields.Integer(
        string='Pieces per Box',
        compute='_compute_box_factors', inverse='_inverse_pieces_per_box',
        help=PIECES_PER_BOX_HELP)
    sqm_per_box = fields.Float(
        string='SQM per Box', digits=(16, 4),
        compute='_compute_box_factors')

    sell_by = fields.Selection(
        SELL_BY, string='Sell By', compute='_compute_sell_options',
        inverse='_inverse_sell_by', help=SELL_BY_HELP)
    full_boxes_only = fields.Boolean(
        string='Full Boxes Only', compute='_compute_sell_options',
        inverse='_inverse_full_boxes_only', help=FULL_BOXES_HELP)

    @api.depends('product_variant_ids.sell_by', 'product_variant_ids.full_boxes_only')
    def _compute_sell_options(self):
        for template in self:
            variants = template.product_variant_ids
            single = len(variants) == 1
            template.sell_by = variants.sell_by if single else 'sqm'
            template.full_boxes_only = variants.full_boxes_only if single else True

    def _inverse_sell_by(self):
        for template in self:
            if len(template.product_variant_ids) == 1:
                template.product_variant_ids.sell_by = template.sell_by or 'sqm'

    def _inverse_full_boxes_only(self):
        for template in self:
            if len(template.product_variant_ids) == 1:
                template.product_variant_ids.full_boxes_only = template.full_boxes_only

    @api.depends('product_variant_ids.sqm_per_piece', 'product_variant_ids.pieces_per_box')
    def _compute_box_factors(self):
        for template in self:
            variants = template.product_variant_ids
            single = len(variants) == 1
            template.sqm_per_piece = variants.sqm_per_piece if single else 0.0
            template.pieces_per_box = variants.pieces_per_box if single else 0
            template.sqm_per_box = template.sqm_per_piece * template.pieces_per_box

    def _inverse_sqm_per_piece(self):
        for template in self:
            if len(template.product_variant_ids) == 1:
                template.product_variant_ids.sqm_per_piece = template.sqm_per_piece

    def _inverse_pieces_per_box(self):
        for template in self:
            if len(template.product_variant_ids) == 1:
                template.product_variant_ids.pieces_per_box = template.pieces_per_box

    @api.model_create_multi
    def create(self, vals_list):
        templates = super().create(vals_list)
        # The inverse runs before the variants exist on create: set again.
        for template, vals in zip(templates, vals_list):
            if len(template.product_variant_ids) == 1:
                variant_vals = {k: vals[k] for k in (
                    'sqm_per_piece', 'pieces_per_box', 'sell_by', 'full_boxes_only')
                    if k in vals and (k != 'sell_by' or vals[k])}
                if variant_vals:
                    template.product_variant_ids.write(variant_vals)
        return templates
