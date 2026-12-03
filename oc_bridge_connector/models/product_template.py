# -*- coding: utf-8 -*-
from odoo import models, api

# Fields that _oc_product_payload() sends. A write touching none of these does
# not need a push (products are now synced both ways).
OC_PRODUCT_SYNC_FIELDS = {
    'name', 'default_code', 'barcode', 'type', 'list_price', 'standard_price',
    'uom_id', 'sale_ok', 'purchase_ok', 'active',
}


class ProductTemplate(models.Model):
    _name = 'product.template'
    _inherit = ['product.template', 'oc.connector.mixin']

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._oc_maybe_push('create')
        return records

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get('oc_connector_sync') and OC_PRODUCT_SYNC_FIELDS & set(vals):
            self._oc_maybe_push('write')
        return res

    def _oc_maybe_push(self, operation):
        # Products sync in BOTH directions, so no role check. Loops are
        # prevented by the receiving side writing with oc_connector_sync=True.
        self._oc_push(operation, 'product.template', self._oc_product_payload)

    def _oc_product_payload(self, rec):
        payload = {
            'name': rec.name,
            'default_code': rec.default_code,
            'barcode': rec.barcode,
            'type': rec.type,
            'list_price': rec.list_price,
            'standard_price': rec.standard_price,
            'uom_name': rec.uom_id.name,
            'sale_ok': rec.sale_ok,
            'active': rec.active,
            '_match_key': {'default_code': rec.default_code, 'name': rec.name},
        }
        if 'purchase_ok' in rec._fields:
            payload['purchase_ok'] = rec.purchase_ok
        return payload
