# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .tile_name import normalize_size, normalize_thickness, size_area, thickness_value


class ProductTileSize(models.Model):
    _name = 'product.tile.size'
    _description = 'Tile Size'
    _order = 'sequence, sqm_per_piece, name'

    name = fields.Char(
        string='Size', required=True,
        help='Width x length in cm, e.g. 120x280. Written in mm (1200x2700) '
             'it is changed to cm (120x270).')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    sqm_per_piece = fields.Float(
        string='SQM per Piece', digits=(16, 4),
        compute='_compute_sqm_per_piece', store=True, readonly=False,
        help='Area of one piece: 120x280 cm = 1.2 x 2.8 = 3.36 SQM. Filled in '
             'on a product (sold in SQM) when this size is chosen.')
    product_count = fields.Integer(compute='_compute_product_count', string='Products')

    _name_uniq = models.Constraint('unique (name)', 'This size already exists.')

    @api.depends('name')
    def _compute_sqm_per_piece(self):
        for size in self:
            size.sqm_per_piece = size_area(size.name)

    def _compute_product_count(self):
        _compute_count(self, 'tile_size_id')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name'):
                vals['name'] = normalize_size(vals['name'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('name'):
            vals['name'] = normalize_size(vals['name'])
        return super().write(vals)

    def action_open_products(self):
        return _open_products(self, 'tile_size_id')


class ProductTileThickness(models.Model):
    _name = 'product.tile.thickness'
    _description = 'Tile Thickness'
    _order = 'sequence, value_mm, name'

    name = fields.Char(string='Thickness', required=True, help='e.g. 9mm')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    value_mm = fields.Float(string='Millimetres', compute='_compute_value_mm', store=True)
    product_count = fields.Integer(compute='_compute_product_count', string='Products')

    _name_uniq = models.Constraint('unique (name)', 'This thickness already exists.')

    @api.depends('name')
    def _compute_value_mm(self):
        for rec in self:
            rec.value_mm = thickness_value(rec.name)

    def _compute_product_count(self):
        _compute_count(self, 'tile_thickness_id')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name'):
                vals['name'] = normalize_thickness(vals['name'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('name'):
            vals['name'] = normalize_thickness(vals['name'])
        return super().write(vals)

    def action_open_products(self):
        return _open_products(self, 'tile_thickness_id')


class ProductTileOrigin(models.Model):
    _name = 'product.tile.origin'
    _description = 'Tile Origin'
    _order = 'sequence, name'

    name = fields.Char(string='Origin', required=True, help='e.g. Turkey')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    product_count = fields.Integer(compute='_compute_product_count', string='Products')

    _name_uniq = models.Constraint('unique (name)', 'This origin already exists.')

    def _compute_product_count(self):
        _compute_count(self, 'tile_origin_id')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name'):
                vals['name'] = vals['name'].strip()
        return super().create(vals_list)

    def action_open_products(self):
        return _open_products(self, 'tile_origin_id')


class ProductTileBrand(models.Model):
    _name = 'product.tile.brand'
    _description = 'Product Brand'
    _order = 'sequence, name'

    name = fields.Char(string='Brand', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    product_count = fields.Integer(compute='_compute_product_count', string='Products')

    # "RAK" and "Rak" would split one brand over two rows in the reports.
    _name_uniq = models.UniqueIndex('(lower(name))', 'This brand already exists.')

    def _compute_product_count(self):
        _compute_count(self, 'tile_brand_id')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name'):
                vals['name'] = ' '.join(vals['name'].split())
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('name'):
            vals['name'] = ' '.join(vals['name'].split())
        return super().write(vals)

    def action_open_products(self):
        return _open_products(self, 'tile_brand_id')


def _compute_count(records, field_name):
    counts = dict(records.env['product.template'].with_context(active_test=True)._read_group(
        [(field_name, 'in', records.ids)], [field_name], ['__count']))
    for rec in records:
        rec.product_count = counts.get(rec, 0)


def _open_products(record, field_name):
    record.ensure_one()
    action = record.env['ir.actions.act_window']._for_xml_id('sale.product_template_action')
    action.update({
        'domain': [(field_name, '=', record.id)],
        'context': {'default_%s' % field_name: record.id},
        'display_name': record.display_name,
    })
    return action
