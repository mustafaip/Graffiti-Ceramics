# -*- coding: utf-8 -*-
from odoo import models, fields, api
from odoo.exceptions import UserError


class OcConnectorSettings(models.Model):
    """Plain settings record - deliberately NOT built on res.config.settings.
    That wizard needs specific JS wiring to behave (js_class="base_settings")
    and falls back to a confusing generic record UI without it. A normal
    model with a normal Save button is far more predictable.
    """
    _name = 'oc.connector.settings'
    _description = 'OC Connector: bridge settings (singleton)'

    name = fields.Char(default='Connector Bridge Settings', readonly=True)
    singleton_key = fields.Char(default='singleton', readonly=True)
    role = fields.Selection([
        ('enterprise', 'Enterprise (master data source)'),
        ('community', 'Community (sales source)'),
    ], required=True, default='community', string='This instance is')
    remote_url = fields.Char(
        string='Remote Odoo URL',
        help="Base URL of the OTHER instance, e.g. https://enterprise.mycompany.com (no trailing slash).")
    api_key = fields.Char(
        string='Shared API Key',
        help="Any long random string. Must be identical on both instances.")
    auto_confirm_sales_orders = fields.Boolean(
        string='Auto-confirm replicated Sales Orders',
        default=False,
        help="Only matters on the Enterprise (receiving) side. When ON: if a Sales "
             "Order arrives already confirmed on Community, it is automatically "
             "confirmed here too (action_confirm) - which also means anything else "
             "that normally triggers on confirmation, such as Inter-Company "
             "Transactions, stock reservation, or invoicing policies, will fire "
             "immediately and unattended. When OFF (default): every replicated "
             "order always lands as a Draft/Quotation here, regardless of its "
             "state on Community, so a human reviews and confirms it manually.")

    _uniq_singleton = models.Constraint(
        'unique(singleton_key)',
        'Only one Connector Bridge settings record may exist.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._oc_clean_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._oc_clean_vals(vals)
        return super().write(vals)

    @staticmethod
    def _oc_clean_vals(vals):
        """Guards against the #1 cause of "same key, still rejected": invisible
        whitespace/newlines picked up from copy-pasting."""
        if vals.get('api_key') is not None:
            vals['api_key'] = (vals['api_key'] or '').strip()
        if vals.get('remote_url') is not None:
            vals['remote_url'] = (vals['remote_url'] or '').strip().rstrip('/')

    @api.model
    def get_singleton(self):
        """Always returns the same one settings record, creating it on first use.
        Guarded against a race where two records get created concurrently on
        first-ever use - the unique constraint above makes the loser of that
        race fall back to re-reading the winner instead of ending up orphaned.
        """
        rec = self.search([], limit=1)
        if rec:
            return rec
        try:
            with self.env.cr.savepoint():
                return self.create({})
        except Exception:
            return self.search([], limit=1)

    def action_queue_existing_records(self):
        """One-off "initial sync": queues every record that already exists.

        The connector only queues a record when it is created/edited AFTER the
        module is configured, so data that pre-dates the install (the normal
        situation on a production database) never syncs by itself. This button
        queues it all; the background job then sends it in batches and the
        mapping table fills up. Safe to press more than once: jobs are
        de-duplicated per record and the remote matches by business key, so
        nothing is duplicated.

        Enterprise : UoM, Products, Pricelists, Contacts   (in that order)
        Community  : Contacts
        (Sales Orders are deliberately not included: old quotations should not
        be bulk-replayed into Enterprise. Edit/re-save the ones you want.)
        """
        self.ensure_one()
        if not (self.remote_url and self.api_key):
            raise UserError("Set the Remote Odoo URL and Shared API Key first, and "
                            "save - nothing can be queued until they are configured.")
        # Contacts: skip internal users' partners and the companies' own
        # partners - they are not customers/vendors and name-matching them
        # across two databases could merge unrelated records.
        company_partners = self.env['res.company'].sudo().search([]).partner_id.ids
        partners = self.env['res.partner'].sudo().search([
            ('user_ids', '=', False),
            ('id', 'not in', company_partners),
        ])
        counts = []
        if self.role == 'enterprise':
            # order matters: pricelist rules reference products by internal reference
            for label, recs in (
                ('UoM', self.env['uom.uom'].sudo().search([])),
                ('Products', self.env['product.template'].sudo().search([])),
                ('Pricelists', self.env['product.pricelist'].sudo().search([])),
            ):
                recs._oc_maybe_push('create')
                counts.append(f"{len(recs)} {label}")
        partners._oc_maybe_push('create')
        counts.append(f"{len(partners)} Contacts")
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Connector Bridge - Initial Sync',
                'message': "Queued: " + ", ".join(counts) + ". They are sent in the "
                           "background - watch Connector Bridge > Sync Queue.",
                'type': 'success',
                'sticky': False,
            },
        }

    def action_test_connection(self):
        """Pings the OTHER instance right now, using the current saved values,
        and reports back exactly what happened - no waiting for the retry cron,
        no touching real data.
        """
        self.ensure_one()
        Mixin = self.env['oc.connector.mixin']
        try:
            Mixin._oc_send_raw('ping', 'write', '{}', 0)
            message = "Success - the remote instance accepted the request and the API key matches."
            notif_type = 'success'
            sticky = False
        except Exception as e:  # noqa: BLE001
            message = f"Failed: {e}"
            notif_type = 'danger'
            sticky = True
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Connector Bridge - Test Connection',
                'message': message,
                'type': notif_type,
                'sticky': sticky,
            },
        }
