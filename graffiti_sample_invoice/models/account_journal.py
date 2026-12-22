from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    is_sample = fields.Boolean(
        string='Sample Invoices', copy=False,
        help='Invoices in this journal are free-of-cost samples, numbered SAM-001, SAM-002...')

    @api.model
    def _get_sample_journal(self, company):
        """The company's sample journal, created when missing."""
        Journal = self.sudo().with_company(company)
        journal = Journal.search([('company_id', '=', company.id), ('is_sample', '=', True)], limit=1)
        if journal:
            return self.browse(journal.id)
        sales = Journal.search([('company_id', '=', company.id), ('type', '=', 'sale')], limit=1)
        if not sales:
            raise UserError(_('%s has no sales journal yet: set up its accounting first.',
                              company.display_name))
        taken = set(Journal.with_context(active_test=False).search(
            [('company_id', '=', company.id)]).mapped('code'))
        code = next(c for c in ('SAM', *('SAM%s' % i for i in range(1, 100))) if c not in taken)
        return self.browse(Journal.create({
            'name': _('Sample Invoices'),
            'code': code,
            'type': 'sale',
            'company_id': company.id,
            'default_account_id': sales.default_account_id.id,
            'is_sample': True,
            'sequence': 90,  # after the normal sales journals: never the default
            'show_on_dashboard': False,
        }).id)

    @api.model
    def _create_sample_journals(self):
        for company in self.env['res.company'].sudo().search([]):
            if self.sudo().search_count(
                    [('company_id', '=', company.id), ('type', '=', 'sale')], limit=1):
                self._get_sample_journal(company)
