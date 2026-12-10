# -*- coding: utf-8 -*-
import json
import logging
import time
from datetime import timedelta

from odoo import models, fields
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

MAX_RETRIES = 8
RETRY_DELAY_MINUTES = 5      # a failed job is retried after this long
BATCH_LIMIT = 200            # max jobs per cron run
TIME_BUDGET_SECONDS = 45     # stop early and re-trigger rather than hit the cron time limit
CRON_XMLID = 'oc_bridge_connector.ir_cron_oc_connector_retry'

# What the receiving side reports back, shown in the "Result" column.
OUTCOME_LABELS = {
    'created': 'Created on remote',
    'updated': 'Updated on remote',
    'existing': 'Already existed - linked, NOT changed',
    'unchanged': 'Already confirmed on remote - no line changes to apply',
    'would_create': 'PREVIEW: would create',
    'would_match': 'PREVIEW: already exists (would link, not change)',
}


class OcConnectorQueue(models.Model):
    """Outbound sync queue. Every create/write on a synced record adds (or
    refreshes) one row here inside the user's own transaction; a background
    cron sends them to the remote Odoo. The user's save therefore never waits
    on the network. Failed jobs are retried automatically (see constants above),
    or immediately with the "Retry Now" button.
    """
    _name = 'oc.connector.queue'
    _description = 'OC Connector: outbound sync queue'
    _order = 'id'

    model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    operation = fields.Selection([
        ('create', 'Create'),
        ('write', 'Update'),
        ('unlink', 'Delete'),
    ], required=True)
    payload_builder = fields.Char(
        help="Name of the method that builds the payload at send time. Empty for "
             "jobs that carry a ready-made payload (older jobs and deletions).")
    payload = fields.Text(help="Ready-made JSON payload. When empty it is built from the live "
                               "record when the job is sent.")
    state = fields.Selection([
        ('pending', 'Pending'),
        ('failed', 'Failed'),
        ('done', 'Done'),
    ], default='pending', required=True, index=True)
    retries = fields.Integer(default=0)
    last_error = fields.Text()
    link_only = fields.Boolean(
        help="Initial-sync job: if the remote already has this record, just link the two "
             "and change nothing on the remote. Only create what is missing.")
    dry_run = fields.Boolean(
        help="Preview job: the remote only reports what it WOULD do. Nothing is "
             "created, changed or linked on either side.")
    result = fields.Char(readonly=True, help="What the remote did with this record.")

    # ------------------------------------------------------------------
    def _oc_wake_cron(self):
        """Ask the cron to run as soon as possible (does not block)."""
        cron = self.env.ref(CRON_XMLID, raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def _oc_job_payload(self, job):
        """Returns the JSON string to send, or None if the record no longer exists."""
        if job.payload:
            return job.payload
        rec = self.env[job.model].sudo().browse(job.res_id)
        if not rec.exists():
            return None
        payload = self.env['oc.connector.mixin']._oc_build_payload(rec, job.payload_builder)
        if job.link_only or job.dry_run:
            payload['_link_only'] = True
        if job.dry_run:
            payload['_dry_run'] = True
        return json.dumps(payload)

    def _oc_send_dependencies(self, job):
        """Before an order goes out, send its customer and products if the
        other side has never received them. Otherwise an order made with a
        brand-new product arrived with no lines: its update was refused
        ("product does not exist") until the retries ran out."""
        if job.dry_run or job.payload:
            return
        rec = self.env[job.model].sudo().browse(job.res_id)
        if not rec.exists() or not hasattr(rec, '_oc_sync_dependencies'):
            return
        Mapping = self.env['oc.connector.mapping'].sudo()
        for model_name, records, builder in rec._oc_sync_dependencies():
            for dep in records:
                if Mapping.get_remote_id(model_name, dep.id):
                    continue  # already known on the other side
                dep_job = self.search([
                    ('model', '=', model_name), ('res_id', '=', dep.id),
                    ('operation', '!=', 'unlink'), ('dry_run', '=', False),
                    ('state', 'in', ['pending', 'failed']),
                ], limit=1) or self.create({
                    'model': model_name, 'res_id': dep.id, 'operation': 'create',
                    'payload_builder': builder, 'state': 'pending',
                    'link_only': job.link_only,
                })
                if not self._retry_one(dep_job):
                    raise UserError(
                        f"{dep.display_name} ({model_name}) could not be sent first: "
                        f"{dep_job.last_error}")

    def _retry_one(self, job):
        """Shared by the cron and the manual button. Returns True on success."""
        Mixin = self.env['oc.connector.mixin']
        try:
            self._oc_send_dependencies(job)
            payload = self._oc_job_payload(job)
            if payload is None:
                job.write({'state': 'done', 'last_error': 'Record no longer exists - nothing to send.'})
                return True
            result = Mixin._oc_send_raw(job.model, job.operation, payload, job.res_id)
            if result.get('local_id') and not job.dry_run:
                self.env['oc.connector.mapping'].sudo().set_mapping(
                    job.model, job.res_id, result['local_id'], direction='push')
            job.write({
                'state': 'done',
                'last_error': False,
                'result': OUTCOME_LABELS.get(result.get('outcome')) or False,
            })
            return True
        except Exception as e:  # noqa: BLE001
            job.write({
                'state': 'failed',
                'retries': job.retries + 1,
                'last_error': str(e)[:2000],
            })
            _logger.warning("OC Connector send failed for %s#%s: %s", job.model, job.res_id, e)
            return False

    def _cron_retry_failed(self):
        """Background worker (name kept for upgrade compatibility). Sends all
        pending jobs, plus failed ones that are due for a retry. Commits after
        every job so progress survives a crash, and stops after a time budget,
        re-triggering itself if work remains."""
        started = time.monotonic()
        due = fields.Datetime.now() - timedelta(minutes=RETRY_DELAY_MINUTES)
        jobs = self.search([
            '|', ('state', '=', 'pending'),
            '&', '&', ('state', '=', 'failed'), ('retries', '<', MAX_RETRIES), ('write_date', '<=', due),
        ], limit=BATCH_LIMIT, order='id')
        for job in jobs:
            if time.monotonic() - started > TIME_BUDGET_SECONDS:
                self._oc_wake_cron()
                break
            self._retry_one(job)
            self._oc_commit()

    def _oc_commit(self):
        if not getattr(self.env.registry, 'in_test_mode', lambda: False)():
            self.env.cr.commit()

    def action_retry_now(self):
        """Manual "Retry Now" button - sends immediately and raises the exact
        error in the UI if it still fails."""
        for job in self:
            ok = self._retry_one(job)
            if not ok:
                raise UserError(f"Retry failed: {job.last_error}")
