# -*- coding: utf-8 -*-
from odoo import api, fields, models


class UomUom(models.Model):
    _inherit = 'uom.uom'

    # Set on the "Pcs" / "Box" units that this module creates, one per piece
    # or box size, e.g. Pcs = 0.36 m2. Odoo's own unit conversion then keeps
    # price, invoice and stock right.
    box_kind = fields.Selection(
        [('pcs', 'Piece'), ('box', 'Box')], string='Tile Unit', index=True)

    @api.model
    def _box_get(self, kind, base_uom, factor, create=True):
        """The 'pcs' / 'box' unit holding `factor` x `base_uom`."""
        Uom = self.env['uom.uom'].sudo()
        factor = round(factor, 6)
        for uom in Uom.search([('box_kind', '=', kind), ('relative_uom_id', '=', base_uom.id)]):
            if round(uom.relative_factor, 6) == factor:
                return uom
        if not create:
            return Uom
        return Uom.create({
            'name': 'Pcs' if kind == 'pcs' else 'Box', 'box_kind': kind,
            'relative_uom_id': base_uom.id, 'relative_factor': factor,
        })
