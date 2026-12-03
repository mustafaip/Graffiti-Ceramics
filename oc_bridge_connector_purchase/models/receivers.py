# -*- coding: utf-8 -*-
from odoo import models
from odoo.exceptions import UserError

ORIGIN_PREFIX = 'Community: '


class OcConnectorReceiversPurchase(models.AbstractModel):
    """Receiving side for purchase orders. Picked up by the controller through
    the _oc_receive_<model> naming convention."""
    _inherit = 'oc.connector.mixin'

    def _oc_receive_purchase_order(self, operation, data, remote_id):
        ref = data.get('source_reference')
        origin = f"{ORIGIN_PREFIX}{ref}" if ref else False
        domain = [('origin', '=', origin)] if origin else []

        early = self._oc_preflight('purchase.order', domain, remote_id, data)
        if early:
            return early

        existing = self._oc_existing_record('purchase.order', domain, remote_id)
        if existing and existing.state not in ('draft', 'sent'):
            raise UserError(
                f"Purchase order {existing.name} is already confirmed/closed here, so the "
                f"change from Community ({ref}) was NOT applied. Update it here manually.")

        # Resolve every product first: a PO line cannot exist without one, and
        # a missing product must fail the job cleanly (it retries once the
        # product has synced) rather than leave a half-built order.
        Product = self.env['product.product'].sudo()
        Line = self.env['purchase.order.line']
        uom_field = next((f for f in ('product_uom_id', 'product_uom') if f in Line._fields), None)
        line_vals = []
        for line in data.get('lines', []):
            product = Product.browse()
            if line.get('default_code'):
                product = Product.search([('default_code', '=', line['default_code'])], limit=1)
            elif line.get('product_name'):
                product = Product.search([('display_name', '=', line['product_name'])], limit=1)
            if not product:
                raise UserError(
                    f"Product '{line.get('default_code') or line.get('product_name')}' does not "
                    f"exist here yet. It will be retried; make sure products have synced.")
            vals = {
                'product_id': product.id,
                'name': line.get('name') or product.display_name,
                'product_qty': line.get('product_qty') or 0.0,
                'price_unit': line.get('price_unit') or 0.0,
            }
            if uom_field and line.get('uom_name'):
                uom = self.env['uom.uom'].sudo().search([('name', '=', line['uom_name'])], limit=1)
                if uom:
                    vals[uom_field] = uom.id
            line_vals.append(vals)

        partner = self._oc_partner_from_match(data.get('partner_match', {}))
        vals = {
            'partner_id': partner.id,
            'origin': origin,
            'partner_ref': data.get('partner_ref'),
        }
        if data.get('notes') and 'notes' in self.env['purchase.order']._fields:
            vals['notes'] = data['notes']
        currency = self.env['res.currency'].sudo().search([('name', '=', data.get('currency_name'))], limit=1)
        if currency:
            vals['currency_id'] = currency.id

        Order = self.env['purchase.order'].sudo().with_context(oc_connector_sync=True)
        if existing:
            order = Order.browse(existing.id)
            order.write(vals)
            order.order_line.unlink()
            outcome = 'updated'
        else:
            order = Order.create(vals)  # always lands as a draft RFQ
            outcome = 'created'

        LineRec = self.env['purchase.order.line'].sudo().with_context(oc_connector_sync=True)
        for lv in line_vals:
            LineRec.create(dict(lv, order_id=order.id))

        self.env['oc.connector.mapping'].sudo().set_mapping(
            'purchase.order', order.id, remote_id, direction='pull')
        return {'local_id': order.id, 'outcome': outcome}
