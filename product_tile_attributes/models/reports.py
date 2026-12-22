# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo.tools import SQL


class SaleReport(models.Model):
    _inherit = 'sale.report'

    tile_size_id = fields.Many2one('product.tile.size', string='Size', readonly=True)
    tile_thickness_id = fields.Many2one('product.tile.thickness', string='Thickness', readonly=True)
    tile_origin_id = fields.Many2one('product.tile.origin', string='Origin', readonly=True)
    tile_brand_id = fields.Many2one('product.tile.brand', string='Brand', readonly=True)
    tile_design = fields.Char(string='Design', readonly=True)

    def _select_dict(self, table):
        res = super()._select_dict(table)
        tmpl = table.product_id.product_tmpl_id
        res.update({
            'tile_size_id': tmpl.tile_size_id,
            'tile_thickness_id': tmpl.tile_thickness_id,
            'tile_origin_id': tmpl.tile_origin_id,
            'tile_brand_id': tmpl.tile_brand_id,
            'tile_design': SQL('%s', tmpl.tile_design),
        })
        return res


class AccountInvoiceReport(models.Model):
    _inherit = 'account.invoice.report'

    tile_size_id = fields.Many2one('product.tile.size', string='Size', readonly=True)
    tile_thickness_id = fields.Many2one('product.tile.thickness', string='Thickness', readonly=True)
    tile_origin_id = fields.Many2one('product.tile.origin', string='Origin', readonly=True)
    tile_brand_id = fields.Many2one('product.tile.brand', string='Brand', readonly=True)
    tile_design = fields.Char(string='Design', readonly=True)

    def _select_list(self, table):
        res = super()._select_list(table)
        tmpl = table.product_id.product_tmpl_id
        return res + [
            SQL('%s AS tile_size_id', tmpl.tile_size_id),
            SQL('%s AS tile_thickness_id', tmpl.tile_thickness_id),
            SQL('%s AS tile_origin_id', tmpl.tile_origin_id),
            SQL('%s AS tile_brand_id', tmpl.tile_brand_id),
            SQL('%s AS tile_design', tmpl.tile_design),
        ]
