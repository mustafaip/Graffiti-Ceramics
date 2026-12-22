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

    # ------------------------------------------------------------------
    # Initial sync of data that already exists
    # ------------------------------------------------------------------
    def _oc_queue_existing(self, dry_run):
        """Queues every record that already exists, in link-only mode.

        The connector only queues a record when it is created/edited AFTER the
        module is configured, so data that pre-dates the install never syncs by
        itself. Link-only means: if the other side already has the record
        (matched by VAT / email / name for contacts, internal reference / name
        for products, the Community order number for orders) it is LINKED and
        left exactly as it is - never duplicated, never overwritten. Only what
        is missing on the other side gets created.

        dry_run=True sends the same jobs as a PREVIEW: the other side only
        answers "would create" / "already exists"; nothing is changed anywhere.

        Enterprise : UoM, Products, Pricelists, Contacts   (in that order), and
                     the employees when oc_bridge_connector_salesman is installed
        Community  : Contacts, Products, Sales Orders, Purchase Orders
                     (orders last, so their customers / products exist first;
                     cancelled orders are skipped; Purchase Orders only when the
                     oc_bridge_connector_purchase add-on is installed)
        Orders always land as DRAFT on Enterprise during this initial sync.
        """
        self.ensure_one()
        if not (self.remote_url and self.api_key):
            raise UserError("Set the Remote Odoo URL and Shared API Key first, and "
                            "save - nothing can be queued until they are configured.")
        env = self.env
        # Contacts: skip internal users' partners and the companies' own
        # partners - they are not customers/vendors and name-matching them
        # across two databases could merge unrelated records.
        company_partners = env['res.company'].sudo().search([]).partner_id.ids
        partners = env['res.partner'].sudo().search([
            ('user_ids', '=', False),
            ('id', 'not in', company_partners),
        ])
        products = env['product.template'].sudo().search([])

        steps = []  # (label, recordset) in the order they must be sent
        if self.role == 'enterprise':
            steps = [
                ('UoM', env['uom.uom'].sudo().search(
                    [('box_kind', '=', False)] if 'box_kind' in env['uom.uom']._fields else [])),
                ('Products', products),
                ('Pricelists', env['product.pricelist'].sudo().search([])),
                ('Contacts', partners),
            ]
            if 'hr.employee' in env and hasattr(env['hr.employee'], '_oc_maybe_push'):
                steps.append(('Salesmen', env['hr.employee'].sudo().search([])))
        else:
            steps = [
                ('Contacts', partners),
                ('Products', products),
                ('Sales Orders', env['sale.order'].sudo().search([('state', '!=', 'cancel')])),
            ]
            if 'purchase.order' in env and hasattr(env['purchase.order'], '_oc_maybe_push'):
                steps.append(('Purchase Orders',
                              env['purchase.order'].sudo().search([('state', '!=', 'cancel')])))

        counts = []
        for label, recs in steps:
            recs.with_context(oc_link_only=True, oc_dry_run=dry_run)._oc_maybe_push('create')
            counts.append(f"{len(recs)} {label}")
        return counts

    def _oc_notify(self, title, message):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': title, 'message': message, 'type': 'success', 'sticky': True},
        }

    def action_queue_existing_records(self):
        counts = self._oc_queue_existing(dry_run=False)
        return self._oc_notify(
            "Connector Bridge - Sync Existing Records",
            "Queued: " + ", ".join(counts) + ". Records the other side already has "
            "are linked and left unchanged; only missing ones are created. Watch "
            "Connector Bridge > Sync Queue (Result column).")

    def action_preview_existing_records(self):
        counts = self._oc_queue_existing(dry_run=True)
        return self._oc_notify(
            "Connector Bridge - Preview (no changes)",
            "Preview queued for: " + ", ".join(counts) + ". NOTHING is created, "
            "changed or linked on either side. Open Connector Bridge > Sync Queue, "
            "filter 'Previews' and group by Result to see what would happen.")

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
