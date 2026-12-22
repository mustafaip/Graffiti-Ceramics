# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models

from .tile_name import build_name, parse_name, strip_parts

_logger = logging.getLogger(__name__)

TILE_FIELDS = ('tile_size_id', 'tile_thickness_id', 'tile_origin_id')
SQM_UNIT_NAMES = {'sqm', 'sq.m', 'sq m', 'm2', 'm²', 'square meter', 'square metre'}


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    tile_size_id = fields.Many2one(
        'product.tile.size', string='Size', index=True, ondelete='restrict', tracking=True,
        help='Added to the product name. Also fills in SQM per Piece '
             '(products sold in SQM).')
    tile_thickness_id = fields.Many2one(
        'product.tile.thickness', string='Thickness', index=True, ondelete='restrict',
        tracking=True, help='Added to the product name.')
    tile_origin_id = fields.Many2one(
        'product.tile.origin', string='Origin', index=True, ondelete='restrict',
        tracking=True, help='Added to the product name.')
    # Not part of the name, so not in TILE_FIELDS.
    tile_brand_id = fields.Many2one(
        'product.tile.brand', string='Brand', index=True, ondelete='restrict',
        tracking=True, help='Used in the sales and invoice reports. Not part of the name.')
    tile_design = fields.Char(
        string='Design', compute='_compute_tile_design', store=True, index=True,
        help='The product name without size, thickness and origin, e.g. "Adresia".')

    # ------------------------------------------------------------------
    # Name: <design> - <size> - <thickness> - <origin>
    # ------------------------------------------------------------------
    @api.model
    def _tile_known_parts(self):
        """Lower-case names of every size, thickness and origin (archived too)."""
        known = set()
        for model in ('product.tile.size', 'product.tile.thickness', 'product.tile.origin'):
            known |= {n.lower() for n in self.env[model].sudo().with_context(
                active_test=False).search([]).mapped('name')}
        return known

    @api.model
    def _tile_name(self, name, size, thickness, origin, known=None):
        known = self._tile_known_parts() if known is None else known
        if isinstance(name, dict):
            # Duplicating a product passes the name in every language at once.
            return type(name)({
                lang: value and self._tile_name(value, size, thickness, origin, known)
                for lang, value in name.items()})
        design = strip_parts(name, known)
        return build_name(design, size.name, thickness.name, origin.name)

    @api.depends('name', *TILE_FIELDS)
    def _compute_tile_design(self):
        known = None
        for tmpl in self:
            if any(tmpl[f] for f in TILE_FIELDS):
                known = self._tile_known_parts() if known is None else known
                tmpl.tile_design = strip_parts(tmpl.name, known)
            else:
                tmpl.tile_design = False

    def _tile_is_sqm(self, uom):
        if not uom:
            return False
        sqm = self.env.ref('uom.product_uom_square_meter', raise_if_not_found=False)
        return uom == sqm or (uom.name or '').strip().lower() in SQM_UNIT_NAMES

    @api.onchange('name', *TILE_FIELDS)
    def _onchange_tile_name(self):
        for tmpl in self:
            has = any(tmpl[f] for f in TILE_FIELDS)
            had = any(tmpl._origin[f] for f in TILE_FIELDS) if tmpl._origin else False
            if tmpl.name and (has or had):
                name = self._tile_name(tmpl.name, tmpl.tile_size_id,
                                       tmpl.tile_thickness_id, tmpl.tile_origin_id)
                if name and name != tmpl.name:
                    tmpl.name = name

    @api.onchange('tile_size_id', 'uom_id')
    def _onchange_tile_size_sqm(self):
        for tmpl in self:
            area = tmpl.tile_size_id.sqm_per_piece
            if area and 'sqm_per_piece' in tmpl._fields and tmpl._tile_is_sqm(tmpl.uom_id):
                tmpl.sqm_per_piece = area

    @api.model_create_multi
    def create(self, vals_list):
        known = None
        for vals in vals_list:
            if not any(vals.get(f) for f in TILE_FIELDS):
                continue
            known = self._tile_known_parts() if known is None else known
            size = self.env['product.tile.size'].browse(vals.get('tile_size_id'))
            if vals.get('name'):
                vals['name'] = self._tile_name(
                    vals['name'], size,
                    self.env['product.tile.thickness'].browse(vals.get('tile_thickness_id')),
                    self.env['product.tile.origin'].browse(vals.get('tile_origin_id')),
                    known)
            if (size.sqm_per_piece and 'sqm_per_piece' in self._fields
                    and 'sqm_per_piece' not in vals and vals.get('uom_id')
                    and self._tile_is_sqm(self.env['uom.uom'].browse(vals['uom_id']))):
                vals['sqm_per_piece'] = size.sqm_per_piece
        return super().create(vals_list)

    def write(self, vals):
        touched = set(vals) & {'name', *TILE_FIELDS}
        if not touched or self.env.context.get('tile_keep_name'):
            return super().write(vals)
        attrs_changed = bool(set(vals) & set(TILE_FIELDS))
        known = self._tile_known_parts()
        per_record = {}
        for tmpl in self:
            def new(field, model):
                return (self.env[model].browse(vals[field]) if field in vals else tmpl[field])
            size = new('tile_size_id', 'product.tile.size')
            thickness = new('tile_thickness_id', 'product.tile.thickness')
            origin = new('tile_origin_id', 'product.tile.origin')
            rec_vals = {}
            base = vals.get('name') or tmpl.name
            if base and (size or thickness or origin or (
                    attrs_changed and any(tmpl[f] for f in TILE_FIELDS))):
                name = self._tile_name(base, size, thickness, origin, known)
                if name != tmpl.name or 'name' in vals:
                    rec_vals['name'] = name
            if ('tile_size_id' in vals and size.sqm_per_piece and 'sqm_per_piece' in self._fields
                    and 'sqm_per_piece' not in vals
                    and self._tile_is_sqm(new('uom_id', 'uom.uom'))):
                rec_vals['sqm_per_piece'] = size.sqm_per_piece
            per_record[tmpl] = rec_vals
        if not any(per_record.values()):
            return super().write(vals)
        # Names differ per product: write product by product.
        res = True
        for tmpl, rec_vals in per_record.items():
            res = super(ProductTemplate, tmpl).write(dict(vals, **rec_vals)) and res
        return res

    # ------------------------------------------------------------------
    # Existing products: read size and thickness from the old names
    # ------------------------------------------------------------------
    @api.model
    def _tile_fill_from_names(self, templates=None):
        """'Adresia Walnut-60x120-20mm' -> Size 60x120, Thickness 20mm and the
        name 'Adresia Walnut - 60x120 - 20mm'. Products whose name has no size
        or thickness, or that already have one set, are left alone.
        Returns the number of products updated."""
        Template = self.with_context(active_test=False)
        templates = templates if templates is not None else Template.search([
            ('tile_size_id', '=', False), ('tile_thickness_id', '=', False),
            ('tile_origin_id', '=', False)])
        Size = self.env['product.tile.size'].sudo().with_context(active_test=False)
        Thick = self.env['product.tile.thickness'].sudo().with_context(active_test=False)
        cache = {}

        def find(model, name):
            if not name:
                return model.browse()
            key = (model._name, name)
            if key not in cache:
                cache[key] = model.search([('name', '=', name)], limit=1) or model.create({'name': name})
            return cache[key]

        count = 0
        # No chatter message and no connector push per product: both
        # databases do this themselves when the module is installed.
        templates = templates.with_context(
            tracking_disable=True, mail_notrack=True, oc_connector_sync=True)
        for tmpl in templates:
            design, size, thickness = parse_name(tmpl.name)
            if not size and not thickness:
                continue
            tmpl.write({
                'name': design,
                'tile_size_id': find(Size, size).id,
                'tile_thickness_id': find(Thick, thickness).id,
            })
            count += 1
        _logger.info('Tile attributes: %s products read from their names.', count)
        return count

    def action_tile_fill_from_names(self):
        count = self.env['product.template']._tile_fill_from_names(self.filtered(
            lambda t: not any(t[f] for f in TILE_FIELDS)))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'type': 'success', 'sticky': False,
                       'message': self.env._('%s product(s) updated.', count),
                       'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}},
        }
