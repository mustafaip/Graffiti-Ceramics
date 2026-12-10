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
        # An RFQ without any product line yet is not sent (it would arrive
        # empty); it goes out with its first product line.
        orders = self.filtered(lambda o: o.order_line.filtered(lambda l: not l.display_type))
        orders._oc_push(operation, 'purchase.order', self._oc_purchase_payload)

    def _oc_sync_dependencies(self):
        """Records the other side must know before this order (see queue)."""
        self.ensure_one()
        partner = self.partner_id
        lines = self.order_line.filtered(lambda l: not l.display_type and l.product_id)
        return [
            ('res.partner', partner.commercial_partner_id | partner, '_oc_partner_payload'),
            ('product.template', lines.product_id.product_tmpl_id, '_oc_product_payload'),
        ]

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
                'product_tmpl_remote_id': line.product_id.product_tmpl_id.id,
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
            'partner_match': self._oc_partner_match(rec.partner_id),
            'partner_ref': rec.partner_ref,
            'notes': rec.notes if 'notes' in rec._fields else False,
            'currency_name': rec.currency_id.name,
            'state': rec.state,
            'lines': lines,
            '_match_key': {'source_reference': rec.name},
        }


# Line fields whose change must reach the other side.
OC_PURCHASE_LINE_SYNC_FIELDS = {
    'product_id', 'product_qty', 'product_uom_id', 'uom_id', 'product_uom',
    'price_unit', 'name', 'display_type', 'sequence', 'date_planned',
}


class PurchaseOrderLine(models.Model):
    """Lines added without saving the order form (Catalog, imports) never
    touched purchase.order.write: push the order on every line change."""
    _inherit = 'purchase.order.line'

    def _oc_push_orders(self, orders):
        if not self.env.context.get('oc_connector_sync'):
            orders.exists()._oc_maybe_push('write')

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        self._oc_push_orders(lines.order_id)
        return lines

    def write(self, vals):
        res = super().write(vals)
        if OC_PURCHASE_LINE_SYNC_FIELDS & set(vals):
            self._oc_push_orders(self.order_id)
        return res

    def unlink(self):
        orders = self.order_id
        res = super().unlink()
        self._oc_push_orders(orders)
        return res