# -*- coding: utf-8 -*-
from odoo import models, api

from .connector_mixin import OC_SALE_OPTION_FIELDS

# Line fields whose change must reach the other side.
OC_SALE_LINE_SYNC_FIELDS = {
    'product_id', 'product_uom_qty', 'product_uom_id', 'price_unit', 'discount',
    'name', 'display_type', 'sequence', 'alternate_name_id', 'piece_qty', 'box_qty',
    'sell_by',
}


class SaleOrder(models.Model):
    _name = 'sale.order'
    _inherit = ['sale.order', 'oc.connector.mixin']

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
            return  # Community is the source of quotations/orders
        # A quotation with no product yet (e.g. just saved to open the
        # Catalog) is not sent: it would arrive as an empty order. It goes
        # out as soon as its first product line exists.
        orders = self.filtered(lambda o: o._oc_product_lines())
        orders._oc_push(operation, 'sale.order', self._oc_order_payload)

    def _oc_product_lines(self):
        """Lines with a product, without the one that carries the order's fixed
        discount (graffiti_sale_discount): the other side makes its own."""
        return self.order_line.filtered(lambda l: not l.display_type and not (
            'is_fixed_discount_line' in l._fields and l.is_fixed_discount_line))

    def _oc_sync_dependencies(self):
        """Records the other side must know before this order (see queue)."""
        self.ensure_one()
        partner = self.partner_id
        lines = self._oc_product_lines().filtered('product_id')
        return [
            ('res.partner', partner.commercial_partner_id | partner, '_oc_partner_payload'),
            ('product.template', lines.product_id.product_tmpl_id, '_oc_product_payload'),
        ]

    def _oc_order_payload(self, rec):
        lines = []
        product_lines = rec._oc_product_lines()
        for line in rec.order_line.sorted('sequence'):
            if not line.display_type and line not in product_lines:
                continue  # the fixed discount, sent as a figure below
            if line.display_type:
                # Sections / notes travel too, in place, so the order reads the same.
                lines.append({'display_type': line.display_type, 'name': line.name})
                continue
            alt = line.alternate_name_id if 'alternate_name_id' in line._fields else False
            line_data = {
                'default_code': line.product_id.default_code,
                'product_name': line.product_id.name,
                'product_tmpl_remote_id': line.product_id.product_tmpl_id.id,
                'name': line.name,
                'product_uom_qty': line.product_uom_qty,
                'price_unit': line.price_unit,
                'discount': line.discount,
                'alternate_name': alt.name if alt and not alt.is_primary else False,
                **self._oc_line_uom_payload(line.product_uom_id),
            }
            if 'piece_qty' in line._fields and line.box_conversion_active:
                line_data.update(piece_qty=line.piece_qty, box_qty=line.box_qty)
            lines.append(line_data)
        return {
            'source_reference': rec.name,  # e.g. "S00001" from Community
            'partner_match': self._oc_partner_match(rec.partner_id),
            'date_order': rec.date_order and rec.date_order.isoformat(),
            'validity_date': rec.validity_date and rec.validity_date.isoformat(),
            'commitment_date': rec.commitment_date and rec.commitment_date.isoformat(),
            'pricelist_name': rec.pricelist_id.name or False,
            'payment_term_name': rec.payment_term_id.name or False,
            'user_login': rec.user_id.login or False,
            'client_order_ref': rec.client_order_ref,
            'note': rec.note,
            'state': rec.state,
            'lines': lines,
            **{f: rec[f] for f in OC_SALE_OPTION_FIELDS if f in rec._fields},
            '_match_key': {'source_reference': rec.name},
        }


class SaleOrderLine(models.Model):
    """Lines added or changed WITHOUT saving the order form (the Catalog,
    imports, scripts) never touched sale.order.write, so the other side
    never heard about them. Push the order on every line change."""
    _inherit = 'sale.order.line'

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
        if OC_SALE_LINE_SYNC_FIELDS & set(vals):
            self._oc_push_orders(self.order_id)
        return res

    def unlink(self):
        orders = self.order_id
        res = super().unlink()
        self._oc_push_orders(orders)
        return res
