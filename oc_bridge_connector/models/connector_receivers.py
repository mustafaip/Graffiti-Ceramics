# -*- coding: utf-8 -*-
from odoo import models
from odoo.exceptions import UserError


class OcConnectorReceivers(models.AbstractModel):
    """One handler per synced model. Called by the /oc_connector/receive
    controller. Method naming convention: _oc_receive_<model_with_underscores>.

    Every handler returns {'local_id': <id>, 'outcome': <...>} (or, for deletes,
    False). Two safety modes are honoured at the top of each handler, see
    _oc_preflight() in connector_mixin.py:
      - `_dry_run`  : report only, change nothing
      - `_link_only`: if it already exists here, link it and leave it untouched
    """
    _inherit = 'oc.connector.mixin'

    # ---- ping (used by the Test Connection button - touches no real data) --
    def _oc_receive_ping(self, operation, data, remote_id):
        return 0

    # ---- shared: find / create the partner an order belongs to -------------
    def _oc_partner_from_match(self, match):
        """Partner for an incoming order, matched exactly like the contact sync
        matches (VAT, else email, else name) so the two can never disagree.
        If none exists yet, a minimal one is created CARRYING the same VAT /
        email, so the real contact that arrives later finds and completes it
        instead of creating a duplicate next to it."""
        match = match or {}
        if match.get('vat'):
            domain = [('vat', '=', match['vat'])]
        elif match.get('email'):
            domain = [('email', '=', match['email'])]
        else:
            domain = [('name', '=', match.get('name'))]
        partner = self.env['res.partner'].sudo().with_context(active_test=False).search(domain, limit=1)
        if partner:
            return partner

        Create = self.env['res.partner'].sudo().with_context(oc_connector_sync=True)
        vals = {'name': match.get('name') or 'Unknown (from remote)'}
        if match.get('email'):
            vals['email'] = match['email']
        if match.get('vat'):
            try:
                with self.env.cr.savepoint():
                    return Create.create(dict(vals, vat=match['vat']))
            except Exception:  # noqa: BLE001 - VAT validation can reject it
                pass
        return Create.create(vals)

    # ---- res.partner (two-way: Enterprise <-> Community) ------------------
    def _oc_receive_res_partner(self, operation, data, remote_id):
        if operation == 'unlink':
            return self._oc_unlink_by_remote('res.partner', remote_id)

        match = data.get('_match_key', {})
        if match.get('vat'):
            domain = [('vat', '=', match['vat'])]
        elif match.get('email'):
            domain = [('email', '=', match['email'])]
        else:
            domain = [('name', '=', match.get('name'))]

        # The sender tells us which of OUR records it believes this is
        # (`_remote_id`). That is the most reliable match when the contact
        # originated here and was later edited on the other side, e.g. a rename
        # on a contact with no VAT/email, which business-key matching would
        # turn into a duplicate. Only used when no mapping exists yet
        # (_oc_find_or_create checks mappings first) and the record still exists.
        hinted_id = data.get('_remote_id')
        if hinted_id and self.env['res.partner'].sudo().browse(hinted_id).exists():
            domain = [('id', '=', hinted_id)]

        early = self._oc_preflight('res.partner', domain, remote_id, data)
        if early:
            return early

        country = self.env['res.country'].sudo().search([('code', '=', data.get('country_code'))], limit=1)
        state = self.env['res.country.state'].sudo().search([('name', '=', data.get('state_name'))], limit=1)

        vals = {
            'name': data.get('name'),
            'is_company': data.get('is_company', False),
            'email': data.get('email'),
            'phone': data.get('phone'),
            'street': data.get('street'),
            'street2': data.get('street2'),
            'city': data.get('city'),
            'zip': data.get('zip'),
            'country_id': country.id if country else False,
            'state_id': state.id if state else False,
            'vat': data.get('vat'),
            'ref': data.get('ref'),
        }
        local_id, outcome = self.with_context(oc_connector_sync=True)._oc_find_or_create(
            'res.partner', domain, vals, remote_id, with_outcome=True)
        return {'local_id': local_id, 'outcome': outcome}

    # ---- uom.uom (Enterprise -> Community) -------------------------------
    def _oc_receive_uom_uom(self, operation, data, remote_id):
        if operation == 'unlink':
            return self._oc_unlink_by_remote('uom.uom', remote_id)

        domain = [('name', '=', data.get('name'))]
        early = self._oc_preflight('uom.uom', domain, remote_id, data)
        if early:
            return early

        Uom = self.env['uom.uom'].sudo().with_context(active_test=False)
        relative = Uom.browse()
        if data.get('relative_uom_name'):
            relative = Uom.search([('name', '=', data['relative_uom_name'])], limit=1)
            if not relative:
                # The reference unit has not been synced yet: create it as a
                # plain reference unit; its own push will update it later.
                relative = self.with_context(oc_connector_sync=True).env['uom.uom'].sudo().create(
                    {'name': data['relative_uom_name']})

        vals = {
            'name': data.get('name'),
            'relative_uom_id': relative.id or False,
            'relative_factor': (data.get('relative_factor') or 1.0) if relative else 1.0,
            'active': data.get('active', True),
        }
        local_id, outcome = self.with_context(oc_connector_sync=True)._oc_find_or_create(
            'uom.uom', domain, vals, remote_id, with_outcome=True)
        return {'local_id': local_id, 'outcome': outcome}

    # ---- product.template (two-way: Enterprise <-> Community) -------------
    def _oc_receive_product_template(self, operation, data, remote_id):
        if operation == 'unlink':
            return self._oc_unlink_by_remote('product.template', remote_id)

        domain = [('default_code', '=', data.get('default_code'))] if data.get('default_code') \
            else [('name', '=', data.get('name'))]
        early = self._oc_preflight('product.template', domain, remote_id, data)
        if early:
            return early

        uom = self.env['uom.uom'].sudo().search([('name', '=', data.get('uom_name'))], limit=1)
        vals = {
            'name': data.get('name'),
            'default_code': data.get('default_code'),
            'barcode': data.get('barcode'),
            'type': data.get('type') or 'consu',
            'list_price': data.get('list_price') or 0.0,
            'standard_price': data.get('standard_price') or 0.0,
            'sale_ok': data.get('sale_ok', True),
            'active': data.get('active', True),
        }
        if 'purchase_ok' in data and 'purchase_ok' in self.env['product.template']._fields:
            vals['purchase_ok'] = data['purchase_ok']
        if uom:
            vals['uom_id'] = uom.id

        local_id, outcome = self.with_context(oc_connector_sync=True)._oc_find_or_create(
            'product.template', domain, vals, remote_id, with_outcome=True)
        return {'local_id': local_id, 'outcome': outcome}

    # ---- product.pricelist (Enterprise -> Community) ----------------------
    def _oc_receive_product_pricelist(self, operation, data, remote_id):
        if operation == 'unlink':
            return self._oc_unlink_by_remote('product.pricelist', remote_id)

        domain = [('name', '=', data.get('name'))]
        early = self._oc_preflight('product.pricelist', domain, remote_id, data)
        if early:
            return early

        currency = self.env['res.currency'].sudo().search([('name', '=', data.get('currency_name'))], limit=1)
        vals = {'name': data.get('name'), 'active': data.get('active', True)}
        if currency:
            vals['currency_id'] = currency.id

        local_id, outcome = self.with_context(oc_connector_sync=True)._oc_find_or_create(
            'product.pricelist', domain, vals, remote_id, with_outcome=True)

        pricelist = self.env['product.pricelist'].sudo().browse(local_id)
        pricelist.item_ids.unlink()
        Item = self.env['product.pricelist.item'].sudo()
        for item in data.get('items', []):
            product_tmpl = False
            if item.get('default_code'):
                product_tmpl = self.env['product.template'].sudo().search(
                    [('default_code', '=', item['default_code'])], limit=1)
            # applied_on is computed from product_tmpl_id in Odoo 20
            Item.create({
                'pricelist_id': pricelist.id,
                'product_tmpl_id': product_tmpl.id if product_tmpl else False,
                'compute_price': item.get('compute_price') or 'fixed',
                'fixed_price': item.get('fixed_price') or 0.0,
                'price_discount': item.get('price_discount') or 0.0,
                'price_surcharge': item.get('price_surcharge') or 0.0,
                'price_round': item.get('price_round') or 0.0,
                'min_quantity': item.get('min_quantity') or 0,
            })
        return {'local_id': local_id, 'outcome': outcome}

    # ---- sale.order (Community -> Enterprise) -----------------------------
    def _oc_receive_sale_order(self, operation, data, remote_id):
        ref = data.get('source_reference')
        domain = [('client_order_ref', '=', ref)] if ref else []

        early = self._oc_preflight('sale.order', domain, remote_id, data)
        if early:
            return early

        # Resolve every product FIRST, so a missing one fails the job cleanly
        # (and it is retried once the product has synced) instead of leaving a
        # half-built order or silently creating a line with no product.
        Product = self.env['product.product'].sudo()
        line_vals = []
        for line in data.get('lines', []):
            product = False
            if line.get('default_code'):
                product = Product.search([('default_code', '=', line['default_code'])], limit=1)
                if not product:
                    raise UserError(
                        f"Product with internal reference '{line['default_code']}' does not "
                        f"exist here yet. It will be retried; make sure products have synced.")
            line_vals.append({
                'product_id': product.id if product else False,
                'name': line.get('name'),
                'product_uom_qty': line.get('product_uom_qty') or 0.0,
                'price_unit': line.get('price_unit') or 0.0,
                'discount': line.get('discount') or 0.0,
            })

        partner = self._oc_partner_from_match(data.get('partner_match', {}))
        vals = {
            'partner_id': partner.id,
            'client_order_ref': ref,  # keeps Community's SO number visible
            'note': data.get('note'),
        }

        Order = self.env['sale.order'].sudo()
        order = self._oc_existing_record('sale.order', domain, remote_id)
        order_ctx = Order.with_context(oc_connector_sync=True)
        if order:
            order = order_ctx.browse(order.id)
            order.write(vals)
            order.order_line.unlink()
            outcome = 'updated'
        else:
            order = order_ctx.create(vals)
            outcome = 'created'

        Line = self.env['sale.order.line'].sudo().with_context(oc_connector_sync=True)
        for lv in line_vals:
            Line.create(dict(lv, order_id=order.id))

        # Auto-confirm, only if the toggle is on AND Community's order is itself
        # confirmed. NEVER during the initial sync (link-only): replaying old
        # history must not fire stock moves / invoicing / inter-company rules.
        settings = self.env['oc.connector.settings'].sudo().get_singleton()
        if settings.auto_confirm_sales_orders and not data.get('_link_only') \
                and data.get('state') in ('sale', 'done') \
                and order.state not in ('sale', 'done', 'cancel'):
            order_ctx.browse(order.id).action_confirm()

        self.env['oc.connector.mapping'].sudo().set_mapping(
            'sale.order', order.id, remote_id, direction='pull')
        return {'local_id': order.id, 'outcome': outcome}

    # ---- shared helper ----------------------------------------------------
    def _oc_unlink_by_remote(self, model_name, remote_id):
        local_id = self.env['oc.connector.mapping'].sudo().get_local_id(model_name, remote_id)
        if local_id:
            self.env[model_name].sudo().browse(local_id).unlink()
        return False
