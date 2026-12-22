# -*- coding: utf-8 -*-
import json
import logging
import requests
from odoo import models, api
from odoo.exceptions import UserError
from .connector_queue import MAX_RETRIES

_logger = logging.getLogger(__name__)

# Order options of other modules, sent when installed: free-of-cost sample
# (graffiti_sample_invoice), fixed discount (graffiti_sale_discount).
OC_SALE_OPTION_FIELDS = ('is_sample', 'fixed_discount', 'fixed_discount_basis')


class OcConnectorMixin(models.AbstractModel):
    """Shared helpers for pushing records to the remote Odoo instance and
    receiving records pushed from it. Inherited by every model that needs
    to sync: res.partner, product.template, uom.uom, product.pricelist,
    sale.order.
    """
    _name = 'oc.connector.mixin'
    _description = 'OC Connector: shared push/receive helpers'

    # ------------------------------------------------------------------
    # Config helpers
    # ------------------------------------------------------------------
    @api.model
    def _oc_settings(self):
        return self.env['oc.connector.settings'].sudo().get_singleton()

    @api.model
    def _oc_role(self):
        return self._oc_settings().role

    @api.model
    def _oc_remote_url(self):
        return (self._oc_settings().remote_url or '').rstrip('/')

    @api.model
    def _oc_api_key(self):
        return self._oc_settings().api_key

    # ------------------------------------------------------------------
    # Outbound: push a record to the remote instance
    # ------------------------------------------------------------------
    @api.model
    def _oc_send_raw(self, model, operation, payload_json, local_id):
        """Low level HTTP call, used by the queue worker and Test Connection.

        Timeouts are (connect, read): an unreachable server fails in 3s instead
        of hanging a worker for the whole read timeout.
        """
        url = self._oc_remote_url()
        api_key = self._oc_api_key()
        if not url or not api_key:
            raise UserError("OC Connector: remote URL / API key is not configured "
                             "(Settings > Connector Bridge).")
        resp = requests.post(
            f"{url}/oc_connector/receive",
            json={
                'api_key': api_key,
                'model': model,
                'operation': operation,
                'local_id': local_id,
                'data': json.loads(payload_json) if isinstance(payload_json, str) else payload_json,
            },
            timeout=(3, 30),
        )
        resp.raise_for_status()
        try:
            result = resp.json()
        except ValueError:
            raise UserError(
                f"Remote returned a non-JSON response (HTTP {resp.status_code}): {resp.text[:300]}")
        if not result.get('success'):
            raise UserError(f"Remote rejected the record: {result.get('error')}")
        return result

    @api.model
    def _oc_partner_match(self, partner):
        """How an order names its customer / vendor: the sync link (our id,
        which the other side has stored), plus VAT / email / name, plus the
        company for a contact person, as fallbacks."""
        match = {
            'remote_id': partner.id,
            'vat': partner.commercial_partner_id.vat,
            'email': partner.email,
            'name': partner.name,
        }
        if partner.parent_id:
            match['parent_match'] = self._oc_partner_match(partner.parent_id)
        return match

    @api.model
    def _oc_line_uom_payload(self, uom):
        """An order line's unit. The Pcs / Box units of sale_box_rounding
        differ per product, so their kind and size travel too."""
        payload = {'uom_name': uom.name}
        if 'box_kind' in uom._fields and uom.box_kind:
            payload.update(uom_kind=uom.box_kind, uom_factor=uom.relative_factor)
        else:
            payload.update(self._oc_uom_definition(uom))
        return payload

    @api.model
    def _oc_uom_definition(self, uom):
        """What the other side needs to create this unit if it lacks it: a
        product sold by "Running Mtr" must never arrive as "Units"."""
        return {'uom_relative': {'name': uom.relative_uom_id.name or False,
                                 'factor': uom.relative_factor}}

    @api.model
    def _oc_build_payload(self, rec, builder_name):
        """Builds the JSON payload for `rec` at SEND time (so the remote always
        gets the latest values, and several quick edits collapse into one push)."""
        payload = getattr(rec, builder_name)(rec)
        payload['_remote_id'] = self.env['oc.connector.mapping'].sudo().get_remote_id(rec._name, rec.id) or False
        return payload

    def _oc_push(self, operation, model_name, build_payload):
        """Call from create()/write() overrides.

        Does NO network I/O. It only records "this record needs pushing" in the
        queue table, inside the caller's own transaction (so a rollback also
        discards the job), and wakes the queue cron. The HTTP call happens in
        the background job, never inside the user's request - that is what
        previously caused gateway timeouts whenever the remote was slow or
        unreachable, or when many records were written at once.
        """
        ctx = self.env.context
        if ctx.get('install_mode') or ctx.get('oc_connector_sync'):
            return  # module install/update data loading, or applying inbound sync
        if not (self._oc_remote_url() and self._oc_api_key()):
            return  # not configured yet: nothing to push to
        Queue = self.env['oc.connector.queue'].sudo()
        builder_name = build_payload.__name__
        queued = False
        # Set by the "Sync Existing Records" / "Preview" buttons only.
        dry_run = bool(ctx.get('oc_dry_run'))
        link_only = bool(ctx.get('oc_link_only')) or dry_run
        for rec in self:
            # One open job per record is enough: payload is built at send time.
            # Preview jobs are kept apart from real ones so they never swallow each other.
            job = Queue.search([
                ('model', '=', model_name), ('res_id', '=', rec.id),
                ('operation', '!=', 'unlink'), ('dry_run', '=', dry_run),
                ('state', 'in', ['pending', 'failed']), ('retries', '<', MAX_RETRIES),
            ], limit=1)
            if job:
                if job.state == 'failed':
                    job.state = 'pending'
                if job.link_only and not link_only:
                    job.link_only = False  # a real edit arrived: it must be applied
            else:
                Queue.create({
                    'model': model_name,
                    'res_id': rec.id,
                    'operation': operation,
                    'payload_builder': builder_name,
                    'state': 'pending',
                    'link_only': link_only,
                    'dry_run': dry_run,
                })
            queued = True
        if queued:
            Queue._oc_wake_cron()

    # ------------------------------------------------------------------
    # Inbound: find-or-create a local record from a remote payload
    # ------------------------------------------------------------------
    @api.model
    def _oc_existing_record(self, model_name, domain, remote_id):
        """The local record that corresponds to `remote_id`, or an empty
        recordset. Mapping first, then the business-key `domain`. Archived
        records are searched too, so an archived twin is found instead of
        being duplicated next to it."""
        Mapping = self.env['oc.connector.mapping'].sudo()
        Model = self.env[model_name].sudo().with_context(active_test=False)
        local_id = Mapping.get_local_id(model_name, remote_id)
        record = Model.browse(local_id).exists() if local_id else Model.browse()
        if not record and domain:
            record = Model.search(domain, limit=1)
        return record

    @api.model
    def _oc_preflight(self, model_name, domain, remote_id, data, fill_blanks=False):
        """Handles the two safe modes, at the very top of every receiver.

        * Preview (`_dry_run`): look up only. Reports "would create" /
          "would match". Writes nothing at all.
        * Link only (`_link_only`, initial sync): if the record already exists
          here, link it and return WITHOUT touching it - this is the
          "if it is a duplicate, skip it" rule. If it does not exist, returns
          None and the receiver carries on and creates it normally.
          With `fill_blanks` (master data: contacts, products) the receiver
          carries on instead, and _oc_find_or_create(only_blanks=True) fills
          in the fields that are EMPTY here (VAT, category...) without
          overwriting anything that has a value. Otherwise a contact or
          product that existed on both sides before the connector was set up
          never received the data it was missing.

        Returns a result dict to hand straight back, or None to carry on.
        """
        if not (data.get('_dry_run') or data.get('_link_only')):
            return None
        record = self._oc_existing_record(model_name, domain, remote_id)
        if data.get('_dry_run'):
            return {'local_id': record.id or False,
                    'outcome': 'would_match' if record else 'would_create'}
        if record and not fill_blanks:
            self.env['oc.connector.mapping'].sudo().set_mapping(
                model_name, record.id, remote_id, direction='pull')
            return {'local_id': record.id, 'outcome': 'existing'}
        return None

    @api.model
    def _oc_write_tolerant(self, record, values, optional=()):
        """record.write(values), except that the keys in `optional` (fields
        that may legitimately be refused here, e.g. a barcode already used
        by another product) are written one by one and dropped on failure
        instead of failing the whole record."""
        values = dict(values)
        risky = {k: values.pop(k) for k in optional if k in values}
        if values:
            record.write(values)
        for key, value in risky.items():
            try:
                with self.env.cr.savepoint():
                    record.write({key: value})
            except Exception as exc:  # noqa: BLE001
                _logger.warning("OC Connector: %s,%s: field %s=%r not applied: %s",
                                record._name, record.id, key, value, exc)

    @staticmethod
    def _oc_is_blank(value):
        return value in (False, None, '', 0, 0.0) or (hasattr(value, 'ids') and not value)

    @api.model
    def _oc_find_or_create(self, model_name, domain, values, remote_id, with_outcome=False,
                           only_blanks=False, optional=()):
        """Generic find-or-create used by the receiving handlers.

        1. Look up an existing mapping for this remote_id.
        2. Otherwise, look up by business-key `domain`.
        3. Otherwise create a new record.
        Always (re)writes `values` so updates flow through too; with
        `only_blanks`, only the fields that are empty on the existing record.
        `optional`: see _oc_write_tolerant.
        Returns the local id, or (id, 'created' | 'updated') if with_outcome.
        """
        Model = self.env[model_name].sudo()
        record = self._oc_existing_record(model_name, domain, remote_id)
        if record:
            if only_blanks:
                # Booleans are never "blank" (False is a real answer).
                values = {k: v for k, v in values.items()
                          if k in record._fields and record._fields[k].type != 'boolean'
                          and self._oc_is_blank(record[k])}
            self._oc_write_tolerant(record, values, optional)
            outcome = 'existing' if only_blanks else 'updated'
        else:
            create_vals = {k: v for k, v in values.items() if k not in optional}
            record = Model.create(create_vals)
            self._oc_write_tolerant(
                record, {k: v for k, v in values.items() if k in optional}, optional)
            outcome = 'created'

        self.env['oc.connector.mapping'].sudo().set_mapping(
            model_name, record.id, remote_id, direction='pull')
        return (record.id, outcome) if with_outcome else record.id
