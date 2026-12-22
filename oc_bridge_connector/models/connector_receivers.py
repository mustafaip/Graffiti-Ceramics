# -*- coding: utf-8 -*-
import logging
import re
from datetime import datetime

from odoo import Command, models
from odoo.exceptions import UserError

from .connector_mixin import OC_SALE_OPTION_FIELDS

_logger = logging.getLogger(__name__)

# Plain product fields copied as-is when the field exists on BOTH sides
# (modules differ between Community and Enterprise, e.g. stock / box rounding).
OC_PRODUCT_SIMPLE_FIELDS = (
    'description', 'description_sale', 'description_purchase',
    'weight', 'volume', 'is_storable', 'invoice_policy', 'purchase_method',
    'tracking', 'sale_delay', 'hs_code', 'sqm_per_piece', 'pieces_per_box',
    'sell_by', 'full_boxes_only',
)

# Product many2one fields synced by the NAME of the value (module
# product_tile_attributes): field -> payload key. A value missing on the
# receiving side is created there.
OC_PRODUCT_NAMED_FIELDS = {
    'tile_size_id': 'tile_size',
    'tile_thickness_id': 'tile_thickness',
    'tile_origin_id': 'tile_origin',
}


def _oc_parse_date(value, date_only=False):
    """ISO string from the other side -> naive datetime / date, or False."""
    if not value:
        return False
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', ''))
    except ValueError:
        return False
    parsed = parsed.replace(tzinfo=None)
    return parsed.date() if date_only else parsed


def _oc_norm_vat(vat):
    """'AE 100-123 456' -> '100123456' : no separators, no country prefix,
    so the same VAT typed (or formatted by base_vat) differently matches."""
    vat = re.sub(r'[^A-Za-z0-9]', '', vat or '').upper()
    if len(vat) > 2 and vat[:2].isalpha():
        vat = vat[2:]
    return vat


class OcConnectorReceivers(models.AbstractModel):
    """One handler per synced model. Called by the /oc_connector/receive
    controller. Method naming convention: _oc_receive_<model_with_underscores>.

    Every handler returns {'local_id': <id>, 'outcome': <...>} (or, for deletes,
    False). Two safety modes are honoured at the top of each handler, see
    _oc_preflight() in connector_mixin.py:
      - `_dry_run`  : report only, change nothing
      - `_link_only`: if it already exists here, link it; master data
                      (contacts, products) only gets its EMPTY fields filled
    """
    _inherit = 'oc.connector.mixin'

    # ---- ping (used by the Test Connection button - touches no real data) --
    def _oc_receive_ping(self, operation, data, remote_id):
        return 0

    # ---- shared: find a partner -------------------------------------------
    def _oc_find_partner(self, match, parent=None):
        """The local partner for a remote one, or an empty recordset.

        0. The link stored by an earlier sync (`remote_id`), when known.
        1. A contact PERSON (`parent` given): only among that company's
           contacts, by email then name. Never by VAT: Odoo copies the
           company's VAT onto all its contacts, so VAT matching would land
           on the company itself.
        2. A company / standalone contact: VAT first (compared without spaces,
           dashes or country prefix), then email, then exact name. Email and
           name only match a partner whose VAT is empty or the same, so two
           companies sharing a name are never merged, while a partner created
           earlier WITHOUT a VAT (e.g. from an order) is found and completed.
        """
        match = match or {}
        Partner = self.env['res.partner'].sudo().with_context(active_test=False)
        if match.get('remote_id'):
            local_id = self.env['oc.connector.mapping'].sudo().get_local_id(
                'res.partner', match['remote_id'])
            linked = Partner.browse(local_id).exists() if local_id else Partner.browse()
            if linked:
                return linked
        email = (match.get('email') or '').strip()
        name = (match.get('name') or '').strip()

        if parent:
            scope = [('parent_id', '=', parent.id)]
            if email:
                found = Partner.search(scope + [('email', '=ilike', email)], order='id', limit=1)
                if found:
                    return found
            if name:
                found = Partner.search(scope + [('name', '=ilike', name)], order='id')
                found = found.filtered(lambda p: not p.email or not email
                                       or p.email.strip().lower() == email.lower())
                return found[:1]
            return Partner.browse()

        vat = _oc_norm_vat(match.get('vat'))
        if vat:
            candidates = Partner.search(
                [('vat', 'ilike', vat[-6:]), ('parent_id', '=', False)], order='id')
            found = candidates.filtered(lambda p: _oc_norm_vat(p.vat) == vat)
            if found:
                return found.filtered('is_company')[:1] or found[:1]

        def vat_ok(p):
            return not p.vat or not vat or _oc_norm_vat(p.vat) == vat

        def top_level_first(partners):
            return partners.sorted(lambda p: (bool(p.parent_id), p.id))

        if email:
            found = Partner.search([('email', '=ilike', email)], order='id').filtered(vat_ok)
            if found:
                return top_level_first(found)[:1]
        if name:
            found = Partner.search([('name', '=ilike', name)], order='id')
            found = found.filtered(lambda p: vat_ok(p) and (
                not p.email or not email or p.email.strip().lower() == email.lower()))
            if found:
                return top_level_first(found)[:1]
        return Partner.browse()

    def _oc_partner_from_match(self, match):
        """Partner for an incoming order, matched exactly like the contact sync
        matches, so the two can never disagree. If none exists yet, a minimal
        one is created CARRYING the same VAT / email (or under its company),
        so the real contact that arrives later finds and completes it instead
        of creating a duplicate next to it."""
        match = match or {}
        Create = self.env['res.partner'].sudo().with_context(
            oc_connector_sync=True, no_vat_validation=True)
        parent = None
        if match.get('parent_match'):
            parent = self._oc_partner_from_match(match['parent_match'])
            match = dict(match, vat=False)  # the company's VAT, not this person's
        partner = self._oc_find_partner(match, parent=parent)
        if partner:
            if not parent and match.get('vat') and not partner.vat:
                partner.with_context(oc_connector_sync=True, no_vat_validation=True).write(
                    {'vat': match['vat']})
            return partner
        vals = {'name': match.get('name') or 'Unknown (from remote)'}
        if match.get('email'):
            vals['email'] = match['email']
        if parent:
            vals['parent_id'] = parent.id
        elif match.get('vat'):
            vals['vat'] = match['vat']
        return Create.create(vals)

    # ---- res.partner (two-way: Enterprise <-> Community) ------------------
    def _oc_receive_res_partner(self, operation, data, remote_id):
        if operation == 'unlink':
            return self._oc_unlink_by_remote('res.partner', remote_id)

        # The sender tells us which of OUR records it believes this is
        # (`_remote_id`). That is the most reliable match when the contact
        # originated here and was later edited on the other side, e.g. a rename
        # on a contact with no VAT/email, which business-key matching would
        # turn into a duplicate. Only used when no mapping exists yet
        # (_oc_find_or_create checks mappings first) and the record still exists.
        # A contact person is matched inside its company (see _oc_find_partner).
        parent = self._oc_find_partner(data['parent_match']) if data.get('parent_match') else None
        hinted_id = data.get('_remote_id')
        if hinted_id and self.env['res.partner'].sudo().browse(hinted_id).exists():
            domain = [('id', '=', hinted_id)]
        else:
            match = dict(data.get('_match_key') or data)
            if data.get('parent_match'):
                match.pop('vat', None)  # the company's VAT, not this person's
            found = self._oc_find_partner(match, parent=parent)
            domain = [('id', '=', found.id)] if found else []

        early = self._oc_preflight('res.partner', domain, remote_id, data, fill_blanks=True)
        if early:
            return early

        Partner = self.env['res.partner']
        country = self.env['res.country'].sudo().search([('code', '=', data.get('country_code'))], limit=1) \
            if data.get('country_code') else self.env['res.country']
        state = self.env['res.country.state']
        if data.get('state_name'):
            state_domain = [('name', '=', data['state_name'])]
            if country:
                state_domain.append(('country_id', '=', country.id))
            state = state.sudo().search(state_domain, limit=1)

        vals = {
            'name': data.get('name'),
            'is_company': data.get('is_company', False),
            'email': data.get('email'),
            'phone': data.get('phone'),
            'street': data.get('street'),
            'street2': data.get('street2'),
            'city': data.get('city'),
            'zip': data.get('zip'),
            'country_id': country.id or False,
            'state_id': state.id or False,
            'vat': data.get('vat'),
            'ref': data.get('ref'),
        }
        for key in ('website', 'function', 'mobile', 'company_registry'):
            if key in data and key in Partner._fields:
                vals[key] = data[key]
        if parent:
            vals['parent_id'] = parent.id
        if data.get('lang') and self.env['res.lang']._lang_get(data['lang']):
            vals['lang'] = data['lang']
        if not vals['vat'] or parent:
            # Never wipe a VAT known here; a contact person's VAT is its
            # company's and is kept in step by Odoo itself.
            vals.pop('vat')

        # no_vat_validation: the VAT was accepted on the other side; refusing
        # it here (format rules differ per country / module) used to fail the
        # whole contact, so the customer arrived without VAT or not at all.
        local_id, outcome = self.with_context(
            oc_connector_sync=True, no_vat_validation=True)._oc_find_or_create(
            'res.partner', domain, vals, remote_id, with_outcome=True,
            only_blanks=bool(data.get('_link_only')))
        return {'local_id': local_id, 'outcome': outcome}

    # ---- uom.uom (Enterprise -> Community) -------------------------------
    def _oc_receive_uom_uom(self, operation, data, remote_id):
        if operation == 'unlink':
            return self._oc_unlink_by_remote('uom.uom', remote_id)

        domain = [('name', '=', data.get('name'))]
        if 'box_kind' in self.env['uom.uom']._fields:
            domain.append(('box_kind', '=', False))  # never a product's own Pcs / Box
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

    # ---- product helpers ----------------------------------------------------
    def _oc_find_uom(self, name, definition=None):
        """Unit by name. When it does not exist here and the sender told how it
        is defined, it is created; older senders do not tell (-> not found)."""
        uom = self._oc_search_uom(name)
        if uom or not name or not definition:
            return uom
        Uom = self.with_context(oc_connector_sync=True).env['uom.uom'].sudo()
        vals = {'name': name}
        if definition.get('name'):
            relative = self._oc_search_uom(definition['name']) or Uom.create({'name': definition['name']})
            vals.update(relative_uom_id=relative.id, relative_factor=definition.get('factor') or 1.0)
        return Uom.create(vals)

    def _oc_search_uom(self, name):
        if not name:
            return self.env['uom.uom']
        domain = [('name', '=ilike', name)]
        if 'box_kind' in self.env['uom.uom']._fields:
            domain.append(('box_kind', '=', False))
        return self.env['uom.uom'].sudo().with_context(active_test=False).search(domain, limit=1)

    def _oc_find_line_uom(self, line, product):
        """Unit of an incoming order line. "Pcs" / "Box" have another size for
        every product, so they are found by size, never by name."""
        kind, factor = line.get('uom_kind'), line.get('uom_factor')
        if not kind or not factor:
            return self._oc_find_uom(line.get('uom_name'), line.get('uom_relative'))
        if 'box_kind' not in self.env['uom.uom']._fields:
            raise UserError(
                f"'{product.display_name}' is sold by {line.get('uom_name')}: install / upgrade "
                f"'Sale Box Rounding' here first. It will be retried.")
        return self.env['uom.uom']._box_get(kind, product.uom_id, factor)

    def _oc_find_or_create_category(self, complete_name):
        """'All / Tiles / Porcelain' -> that category, creating missing levels."""
        Categ = self.env['product.category'].sudo()
        if not complete_name:
            return Categ
        categ = Categ.search([('complete_name', '=', complete_name)], limit=1)
        if categ:
            return categ
        parent = Categ
        for part in [p.strip() for p in complete_name.split('/') if p.strip()]:
            categ = Categ.search([('name', '=', part), ('parent_id', '=', parent.id or False)], limit=1)
            if not categ:
                categ = Categ.create({'name': part, 'parent_id': parent.id or False})
            parent = categ
        return parent

    def _oc_find_or_create_named(self, model_name, name):
        """A simple list value (size, thickness, origin) by name, archived
        ones included; created when missing. Empty name -> empty record."""
        Model = self.env[model_name].sudo().with_context(active_test=False)
        if not name:
            return Model
        rec = Model.search([('name', '=ilike', name.strip())], limit=1)
        return rec or Model.create({'name': name})

    def _oc_tax_commands(self, template, taxes_data, field_name, tax_use):
        """Link matching taxes (same use, type and rate; same name preferred)
        in EVERY company that has no tax of that kind on the product yet.
        Never removes taxes: each company keeps what it set itself."""
        if not taxes_data or field_name not in template._fields:
            return []
        Tax = self.env['account.tax'].sudo().with_context(active_test=False)
        current = template[field_name]
        commands = []
        for company in self.env['res.company'].sudo().search([]):
            if current.filtered(lambda t: t.company_id == company):
                continue
            for tax_data in taxes_data:
                candidates = Tax.search([
                    ('company_id', '=', company.id),
                    ('type_tax_use', '=', tax_use),
                    ('amount_type', '=', tax_data.get('amount_type') or 'percent'),
                    ('amount', '=', tax_data.get('amount') or 0.0),
                    ('active', '=', True),
                ])
                tax = candidates.filtered(lambda t: t.name == tax_data.get('name'))[:1] or candidates[:1]
                if tax:
                    commands.append(Command.link(tax.id))
        return commands

    def _oc_sync_alternate_names(self, template, names):
        """Mirror the alternate names (product_alternate_name) when that
        module is installed here. Names no longer sent are archived, not
        deleted: old order lines may still point to them."""
        if names is None or 'product.alternate.name' not in self.env:
            return
        Alt = self.env['product.alternate.name'].sudo().with_context(active_test=False)
        existing = Alt.search([('product_tmpl_id', '=', template.id), ('is_primary', '=', False)])
        seen = Alt.browse()
        for item in names:
            if not item.get('name'):
                continue
            alt = existing.filtered(lambda a: a.name == item['name'])[:1]
            vals = {
                'name': item['name'],
                'code': item.get('code') or False,
                'description_sale': item.get('description_sale') or False,
                'sequence': item.get('sequence') or 10,
                'active': True,
            }
            if alt:
                alt.write(vals)
            else:
                alt = Alt.create(dict(vals, product_tmpl_id=template.id))
            seen |= alt
        (existing - seen).filtered('active').write({'active': False})

    def _oc_find_template(self, default_code, name):
        """Internal reference first. If no product has it, the same exact
        name, but only a product WITHOUT a reference: the same product
        coded on one side only (it receives the code) must not be duplicated,
        while two different coded products sharing a name stay apart."""
        Template = self.env['product.template'].sudo().with_context(active_test=False)
        if default_code:
            found = Template.search([('default_code', '=', default_code)], limit=1)
            if found:
                return found
        if not name:
            return Template.browse()
        domain = [('name', '=', name)]
        if default_code:
            domain.append(('default_code', '=', False))
        return Template.search(domain, order='active desc, id', limit=1)

    def _oc_find_product(self, line):
        """product.product for an incoming order line: the variant's internal
        reference first, then the same rules as the product sync (exact name,
        only among products without a reference when a code was sent), so an
        order line always lands on the product the product sync linked."""
        Product = self.env['product.product'].sudo()
        if line.get('product_tmpl_remote_id'):
            # The product sync already linked it: use that link.
            local_id = self.env['oc.connector.mapping'].sudo().get_local_id(
                'product.template', line['product_tmpl_remote_id'])
            template = self.env['product.template'].sudo().browse(local_id).exists() \
                if local_id else None
            if template and len(template.product_variant_ids) == 1:
                return template.product_variant_id
        if line.get('default_code'):
            product = Product.search([('default_code', '=', line['default_code'])], limit=1)
            if product:
                return product
        template = self._oc_find_template(line.get('default_code'), line.get('product_name'))
        return template.product_variant_id if template else Product.browse()

    # ---- product.template (two-way: Enterprise <-> Community) -------------
    def _oc_receive_product_template(self, operation, data, remote_id):
        if operation == 'unlink':
            return self._oc_unlink_by_remote('product.template', remote_id)

        found = self._oc_find_template(data.get('default_code'), data.get('name'))
        domain = [('id', '=', found.id)] if found else []
        early = self._oc_preflight('product.template', domain, remote_id, data, fill_blanks=True)
        if early:
            return early

        Template = self.env['product.template']
        vals = {
            'name': data.get('name'),
            'default_code': data.get('default_code'),
            'barcode': data.get('barcode') or False,
            'type': data.get('type') or 'consu',
            'list_price': data.get('list_price') or 0.0,
            'standard_price': data.get('standard_price') or 0.0,
            'sale_ok': data.get('sale_ok', True),
            'active': data.get('active', True),
        }
        if 'purchase_ok' in data and 'purchase_ok' in Template._fields:
            vals['purchase_ok'] = data['purchase_ok']
        uom = self._oc_find_uom(data.get('uom_name'), data.get('uom_relative'))
        if uom:
            vals['uom_id'] = uom.id
        elif data.get('uom_name'):
            _logger.warning("OC Connector: unit '%s' of product '%s' does not exist here; "
                            "sync the units first.", data['uom_name'], data.get('name'))
        categ = self._oc_find_or_create_category(data.get('categ_name'))
        if categ:
            vals['categ_id'] = categ.id
        for key in OC_PRODUCT_SIMPLE_FIELDS:
            if key not in data or key not in Template._fields:
                continue
            field = Template._fields[key]
            if field.type == 'selection':
                allowed = [v for v, _l in field._description_selection(self.env)]
                if data[key] not in allowed:
                    continue
            vals[key] = data[key]
        for field_name, key in OC_PRODUCT_NAMED_FIELDS.items():
            if key in data and field_name in Template._fields:
                vals[field_name] = self._oc_find_or_create_named(
                    Template._fields[field_name].comodel_name, data[key]).id

        link_only = bool(data.get('_link_only'))
        Rec = self.with_context(oc_connector_sync=True)
        # A barcode already used by another product, or a selection value this
        # database refuses, must not lose the whole product: write those apart.
        optional = ('barcode', 'tracking', 'invoice_policy', 'purchase_method',
                    'is_storable', 'hs_code')
        local_id, outcome = Rec._oc_find_or_create(
            'product.template', domain, vals, remote_id, with_outcome=True,
            only_blanks=link_only, optional=optional)

        template = self.env['product.template'].sudo().with_context(oc_connector_sync=True).browse(local_id)
        extra = {}
        for field_name, key, use in (('taxes_id', 'sale_taxes', 'sale'),
                                     ('supplier_taxes_id', 'purchase_taxes', 'purchase')):
            commands = self._oc_tax_commands(template, data.get(key), field_name, use)
            if commands:
                extra[field_name] = commands
        if extra:
            self._oc_write_tolerant(template, extra, optional=tuple(extra))
        if not link_only or ('alternate_name_ids' in template._fields
                             and not template.alternate_name_ids):
            self._oc_sync_alternate_names(template, data.get('alternate_names'))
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

    # ---- shared: order header fields matched by name -----------------------
    def _oc_order_header_vals(self, model_name, data):
        """Optional header fields both order types share, matched by name /
        login; anything not found here is simply left to Odoo's default."""
        Model = self.env[model_name]
        vals = {}
        if data.get('payment_term_name') and 'payment_term_id' in Model._fields:
            term = self.env['account.payment.term'].sudo().search(
                [('name', '=', data['payment_term_name'])], limit=1)
            if term:
                vals['payment_term_id'] = term.id
        if data.get('user_login') and 'user_id' in Model._fields:
            user = self.env['res.users'].sudo().search([('login', '=', data['user_login'])], limit=1)
            if user:
                vals['user_id'] = user.id
        if data.get('currency_name') and 'currency_id' in Model._fields \
                and not Model._fields['currency_id'].related:
            currency = self.env['res.currency'].sudo().search(
                [('name', '=', data['currency_name'])], limit=1)
            if currency:
                vals['currency_id'] = currency.id
        return vals

    # ---- sale.order (Community -> Enterprise) -----------------------------
    def _oc_receive_sale_order(self, operation, data, remote_id):
        ref = data.get('source_reference')
        domain = [('client_order_ref', '=', ref)] if ref else []

        early = self._oc_preflight('sale.order', domain, remote_id, data)
        if early:
            return early

        # Losing a discount or a free sample would change what the customer pays:
        # hold the order instead (it is retried).
        for key, module in (('is_sample', 'Sample Invoices (Free of Cost)'),
                            ('fixed_discount', 'Quotation Fixed Discount')):
            if data.get(key) and key not in self.env['sale.order']._fields:
                raise UserError(
                    f"Order {ref} uses '{module}', which is not installed here. "
                    f"Install it; the order will be retried.")

        # Resolve every product FIRST, so a missing one fails the job cleanly
        # (and it is retried once the product has synced) instead of leaving a
        # half-built order or silently creating a line with no product.
        SaleLine = self.env['sale.order.line']
        line_vals = []
        for line in data.get('lines', []):
            # Section / note lines keep the order readable exactly as quoted.
            if line.get('display_type'):
                if line['display_type'] in SaleLine._fields['display_type'].get_values(self.env):
                    line_vals.append({'display_type': line['display_type'],
                                      'name': line.get('name') or ''})
                continue
            product = self._oc_find_product(line)
            if not product:
                raise UserError(
                    f"Product '{line.get('default_code') or line.get('product_name')}' does not "
                    f"exist here yet. It will be retried; make sure products have synced.")
            lv = {
                'product_id': product.id,
                'name': line.get('name'),
                'product_uom_qty': line.get('product_uom_qty') or 0.0,
                'price_unit': line.get('price_unit') or 0.0,
                'discount': line.get('discount') or 0.0,
            }
            uom = self._oc_find_line_uom(line, product)
            if uom and 'product_uom_id' in SaleLine._fields:
                lv['product_uom_id'] = uom.id
            if 'piece_qty' in line and 'piece_qty' in SaleLine._fields \
                    and SaleLine._box_is_active(product, uom):
                # Already rounded by Community's rules: keep it exactly.
                lv.update(piece_qty=line['piece_qty'], box_qty=line.get('box_qty') or 0)
            if line.get('alternate_name') and 'alternate_name_id' in SaleLine._fields:
                alt = self.env['product.alternate.name'].sudo().search([
                    ('product_tmpl_id', '=', product.product_tmpl_id.id),
                    ('name', '=', line['alternate_name'])], limit=1)
                if alt:
                    lv['alternate_name_id'] = alt.id
            line_vals.append(lv)
        for seq, lv in enumerate(line_vals, start=1):
            lv['sequence'] = seq * 10

        partner = self._oc_partner_from_match(data.get('partner_match', {}))
        vals = {
            'partner_id': partner.id,
            'client_order_ref': ref,  # keeps Community's SO number visible
            'note': data.get('note'),
        }
        options = {k: data[k] for k in OC_SALE_OPTION_FIELDS
                   if k in data and k in self.env['sale.order']._fields}
        vals.update(options)
        for key in ('validity_date', 'commitment_date', 'date_order'):
            value = _oc_parse_date(data.get(key), date_only=key == 'validity_date')
            if value and key in self.env['sale.order']._fields:
                vals[key] = value
        if data.get('pricelist_name'):
            pricelist = self.env['product.pricelist'].sudo().search(
                [('name', '=', data['pricelist_name'])], limit=1)
            if pricelist:
                vals['pricelist_id'] = pricelist.id
        vals.update(self._oc_order_header_vals('sale.order', data))
        vals.pop('currency_id', None)  # comes from the pricelist on a sale order

        Order = self.env['sale.order'].sudo()
        order = self._oc_existing_record('sale.order', domain, remote_id)
        # The discount is applied once, when all lines are there.
        order_ctx = Order.with_context(oc_connector_sync=True, skip_fixed_discount_sync=True)
        if order and order.state in ('sale', 'done', 'cancel'):
            # Confirmed here (e.g. auto-confirmed): its lines can't be rebuilt.
            # Re-sends without a real change (Community writes the order on
            # confirmation, invoicing...) are fine; a real change is reported.
            if self._oc_sale_lines_signature(order._oc_product_lines()) != \
                    self._oc_sale_lines_signature(line_vals) \
                    or any(order[k] != v for k, v in options.items()):
                raise UserError(
                    f"Sales order {order.name} is already confirmed/cancelled here, so the "
                    f"line changes from Community ({ref}) were NOT applied. Update it here manually.")
            self.env['oc.connector.mapping'].sudo().set_mapping(
                'sale.order', order.id, remote_id, direction='pull')
            return {'local_id': order.id, 'outcome': 'unchanged'}
        if order:
            order = order_ctx.browse(order.id)
            order.write(vals)
            order.order_line.unlink()
            outcome = 'updated'
        else:
            order = order_ctx.create(vals)
            outcome = 'created'

        Line = self.env['sale.order.line'].sudo().with_context(
            oc_connector_sync=True, skip_fixed_discount_sync=True)
        for lv in line_vals:
            Line.with_context(skip_box_rounding='piece_qty' in lv).create(
                dict(lv, order_id=order.id))

        order_ctx = Order.with_context(oc_connector_sync=True)
        if 'fixed_discount' in options:
            order_ctx.browse(order.id)._sync_fixed_discount_line()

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
    @staticmethod
    def _oc_sale_lines_signature(lines):
        """Comparable view of product lines, from records or create vals."""
        def get(line, key):
            value = line[key] if key in line else False
            return value.id if hasattr(value, 'id') else value
        return sorted(
            (get(l, 'product_id'), round(get(l, 'product_uom_qty') or 0.0, 2),
             round(get(l, 'price_unit') or 0.0, 2), round(get(l, 'discount') or 0.0, 2))
            for l in lines if not get(l, 'display_type'))

    def _oc_unlink_by_remote(self, model_name, remote_id):
        local_id = self.env['oc.connector.mapping'].sudo().get_local_id(model_name, remote_id)
        if local_id:
            self.env[model_name].sudo().browse(local_id).unlink()
        return False
