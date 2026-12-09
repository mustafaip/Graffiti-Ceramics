# -*- coding: utf-8 -*-
from odoo import models
from odoo.exceptions import UserError

from odoo.addons.oc_bridge_connector.models.connector_receivers import _oc_parse_date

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
        Line = self.env['purchase.order.line']
        uom_field = next((f for f in ('product_uom_id', 'uom_id', 'product_uom') if f in Line._fields), None)
        line_vals = []
        for line in data.get('lines', []):
            if line.get('display_type'):
                line_vals.append({'display_type': line['display_type'],
                                  'name': line.get('name') or ''})
                continue
            # Internal reference first, then the product name (a product
            # without a reference whose code lookup failed used to block it).
            product = self._oc_find_product(line)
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
            uom = self._oc_find_uom(line.get('uom_name'))
            if uom_field and uom:
                vals[uom_field] = uom.id
            planned = _oc_parse_date(line.get('date_planned'))
            if planned:
                vals['date_planned'] = planned
            line_vals.append(vals)

        partner = self._oc_partner_from_match(data.get('partner_match', {}))
        vals = {
            'partner_id': partner.id,
            'origin': origin,
            'partner_ref': data.get('partner_ref'),
        }
        if data.get('notes') and 'notes' in self.env['purchase.order']._fields:
            vals['notes'] = data['notes']
        vals.update(self._oc_order_header_vals('purchase.order', data))
        date_order = _oc_parse_date(data.get('date_order'))
        if date_order:
            vals['date_order'] = date_order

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
