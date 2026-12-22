# -*- coding: utf-8 -*-
from odoo import models, api

from .connector_receivers import OC_PRODUCT_NAMED_FIELDS, OC_PRODUCT_SIMPLE_FIELDS

# Fields that _oc_product_payload() sends. A write touching none of these does
# not need a push (products are now synced both ways).
OC_PRODUCT_SYNC_FIELDS = {
    'name', 'default_code', 'barcode', 'type', 'list_price', 'standard_price',
    'uom_id', 'sale_ok', 'purchase_ok', 'active', 'categ_id', 'taxes_id',
    'supplier_taxes_id', 'alternate_name_ids',
} | set(OC_PRODUCT_SIMPLE_FIELDS) | set(OC_PRODUCT_NAMED_FIELDS)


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

    @staticmethod
    def _oc_taxes_payload(taxes):
        return [{'name': t.name, 'amount': t.amount, 'amount_type': t.amount_type}
                for t in taxes]

    def _oc_product_payload(self, rec):
        payload = {
            'name': rec.name,
            'default_code': rec.default_code,
            'barcode': rec.barcode,
            'type': rec.type,
            'list_price': rec.list_price,
            'standard_price': rec.standard_price,
            'uom_name': rec.uom_id.name,
            **self._oc_uom_definition(rec.uom_id),
            'sale_ok': rec.sale_ok,
            'active': rec.active,
            'categ_name': rec.categ_id.complete_name or False,
            'sale_taxes': self._oc_taxes_payload(rec.sudo().taxes_id),
            '_match_key': {'default_code': rec.default_code, 'name': rec.name},
        }
        if 'purchase_ok' in rec._fields:
            payload['purchase_ok'] = rec.purchase_ok
        if 'supplier_taxes_id' in rec._fields:
            payload['purchase_taxes'] = self._oc_taxes_payload(rec.sudo().supplier_taxes_id)
        # Optional fields: only sent when the module that adds them is
        # installed here (stock, sale_box_rounding...); the receiver applies
        # them only if it has them too.
        for key in OC_PRODUCT_SIMPLE_FIELDS:
            if key in rec._fields:
                payload[key] = rec[key]
        for field_name, key in OC_PRODUCT_NAMED_FIELDS.items():
            if field_name in rec._fields:
                payload[key] = rec[field_name].name or False
        if 'alternate_name_ids' in rec._fields:
            payload['alternate_names'] = [{
                'name': alt.name,
                'code': alt.code,
                'description_sale': alt.description_sale,
                'sequence': alt.sequence,
            } for alt in rec.alternate_name_ids]
        return payload


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def write(self, vals):
        """Some synced values are stored on the variant (box factors,
        barcode, internal reference): edits made on the variant form must
        push the product too."""
        res = super().write(vals)
        if not self.env.context.get('oc_connector_sync') and OC_PRODUCT_SYNC_FIELDS & set(vals):
            self.product_tmpl_id._oc_maybe_push('write')
        return res
