# -*- coding: utf-8 -*-
from odoo import models, api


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
        self._oc_push(operation, 'sale.order', self._oc_order_payload)

    def _oc_order_payload(self, rec):
        lines = []
        for line in rec.order_line.sorted('sequence'):
            if line.display_type:
                # Sections / notes travel too, in place, so the order reads the same.
                lines.append({'display_type': line.display_type, 'name': line.name})
                continue
            alt = line.alternate_name_id if 'alternate_name_id' in line._fields else False
            lines.append({
                'default_code': line.product_id.default_code,
                'product_name': line.product_id.name,
                'name': line.name,
                'product_uom_qty': line.product_uom_qty,
                'uom_name': line.product_uom_id.name,
                'price_unit': line.price_unit,
                'discount': line.discount,
                'alternate_name': alt.name if alt and not alt.is_primary else False,
            })
        commercial = rec.partner_id.commercial_partner_id
        return {
            'source_reference': rec.name,  # e.g. "S00001" from Community
            'partner_match': {
                # The VAT lives on the company, not on its contact persons.
                'vat': rec.partner_id.vat or commercial.vat,
                'email': rec.partner_id.email,
                'name': rec.partner_id.name,
            },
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
            '_match_key': {'source_reference': rec.name},
        }
