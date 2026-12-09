# -*- coding: utf-8 -*-
from odoo import models, api


class PurchaseOrder(models.Model):
    _name = 'purchase.order'
    _inherit = ['purchase.order', 'oc.connector.mixin']

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._oc_maybe_push('create')
        return records

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get('oc_connector_sync'):
            self._oc_maybe_push('write')
        return res

    def _oc_maybe_push(self, operation):
        if self._oc_role() != 'community':
            return  # Community is the source of purchase orders
        self._oc_push(operation, 'purchase.order', self._oc_purchase_payload)

    def _oc_purchase_payload(self, rec):
        line_model = self.env['purchase.order.line']
        # Odoo renamed this field between versions; use whichever exists.
        uom_field = next((f for f in ('product_uom_id', 'uom_id', 'product_uom') if f in line_model._fields), None)
        lines = []
        for line in rec.order_line.sorted('sequence'):
            if line.display_type:
                lines.append({'display_type': line.display_type, 'name': line.name})
                continue
            lines.append({
                'default_code': line.product_id.default_code,
                'product_name': line.product_id.name,
                'name': line.name,
                'product_qty': line.product_qty,
                'price_unit': line.price_unit,
                'uom_name': line[uom_field].name if uom_field and line[uom_field] else False,
                'date_planned': line.date_planned and line.date_planned.isoformat(),
            })
        return {
            'source_reference': rec.name,  # e.g. "P00005" from Community
            'date_order': rec.date_order and rec.date_order.isoformat(),
            'payment_term_name': rec.payment_term_id.name or False,
            'user_login': rec.user_id.login or False,
            'partner_match': {
                'vat': rec.partner_id.vat or rec.partner_id.commercial_partner_id.vat,
                'email': rec.partner_id.email,
                'name': rec.partner_id.name,
            },
            'partner_ref': rec.partner_ref,
            'notes': rec.notes if 'notes' in rec._fields else False,
            'currency_name': rec.currency_id.name,
            'state': rec.state,
            'lines': lines,
            '_match_key': {'source_reference': rec.name},
        }
