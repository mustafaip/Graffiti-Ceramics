# -*- coding: utf-8 -*-
from odoo import models, api

# Fields that _oc_partner_payload() sends. A write touching none of these
# does not need a push.
OC_PARTNER_SYNC_FIELDS = {
    'name', 'is_company', 'email', 'phone', 'street', 'street2', 'city',
    'zip', 'country_id', 'state_id', 'vat', 'ref', 'website', 'function',
    'mobile', 'company_registry', 'parent_id', 'lang', 'company_type',
}
# Sent only when the field exists here (some were removed in recent versions).
OC_PARTNER_OPTIONAL_FIELDS = ('website', 'function', 'mobile', 'company_registry')


class ResPartner(models.Model):
    _name = 'res.partner'
    _inherit = ['res.partner', 'oc.connector.mixin']

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._oc_maybe_push('create')
        return records

    def write(self, vals):
        res = super().write(vals)
        # Only queue a push if a synced field was touched. Contacts are now
        # synced both ways, and Odoo writes to partners for unrelated reasons
        # (e.g. customer_rank on every sale confirmation), which would
        # otherwise flood the queue with no-op pushes.
        if not self.env.context.get('oc_connector_sync') and OC_PARTNER_SYNC_FIELDS & set(vals):
            self._oc_maybe_push('write')
        return res

    def _oc_maybe_push(self, operation):
        # Contacts sync in BOTH directions (Enterprise <-> Community), so there
        # is deliberately no role check here. Loops are prevented because the
        # receiving side applies changes with context oc_connector_sync=True,
        # which _oc_push() ignores.
        self._oc_push(operation, 'res.partner', self._oc_partner_payload)

    def _oc_partner_payload(self, rec):
        payload = {
            'name': rec.name,
            'is_company': rec.is_company,
            'email': rec.email,
            'phone': rec.phone,
            'street': rec.street,
            'street2': rec.street2,
            'city': rec.city,
            'zip': rec.zip,
            'country_code': rec.country_id.code or False,
            'state_name': rec.state_id.name or False,
            'vat': rec.vat,
            'ref': rec.ref,
            'lang': rec.lang or False,
            '_match_key': {'vat': rec.vat, 'email': rec.email, 'name': rec.name},
        }
        for key in OC_PARTNER_OPTIONAL_FIELDS:
            if key in rec._fields:
                payload[key] = rec[key]
        if rec.parent_id:
            payload['parent_match'] = {
                'vat': rec.parent_id.vat, 'email': rec.parent_id.email,
                'name': rec.parent_id.name}
        return payload
