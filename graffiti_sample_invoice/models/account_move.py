from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    is_sample = fields.Boolean(
        string='Sample (Free of Cost)', compute='_compute_is_sample', store=True, readonly=False,
        help='All prices are 0 and the invoice is numbered SAM-001, SAM-002...')

    # The journal decides: it holds the SAM numbering.
    @api.depends('journal_id')
    def _compute_is_sample(self):
        for move in self:
            move.is_sample = move.journal_id.is_sample

    def _search_default_journal(self):
        if self.env.context.get('sample_invoice') and self._get_valid_journal_types() == ['sale']:
            return self.env['account.journal']._get_sample_journal(self.company_id or self.env.company)
        journal = super()._search_default_journal()
        if journal.is_sample:
            # Never the default of a normal invoice, even when moved first.
            journal = self.env['account.journal'].search([
                *self.env['account.journal']._check_company_domain(self.company_id or self.env.company),
                ('type', '=', 'sale'), ('is_sample', '=', False)], limit=1) or journal
        return journal

    @api.onchange('is_sample')
    def _onchange_is_sample(self):
        for move in self:
            if move.is_sample == move.journal_id.is_sample:
                continue
            sample = move.is_sample
            if sample:
                move.journal_id = self.env['account.journal']._get_sample_journal(
                    move.company_id or self.env.company)
            else:
                move.journal_id = move._search_default_journal()
            for line in move.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
                if sample:
                    line.price_unit = 0.0
                else:
                    line._compute_price_unit()

    @api.onchange('journal_id')
    def _onchange_journal_sample(self):
        """Picking the sample journal by hand is the same as the tick."""
        for move in self.filtered('is_sample'):
            move.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and l.price_unit).price_unit = 0.0

    def _free_sample_lines(self):
        """Whatever was typed or imported: a sample is free of cost."""
        for move in self:
            if move.is_sample and move.state == 'draft' and move.is_sale_document(include_receipts=True):
                paid = move.invoice_line_ids.filtered(
                    lambda l: l.display_type == 'product' and l.price_unit)
                if paid:
                    paid.with_context(skip_free_sample=True).price_unit = 0.0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('is_sample'):
                company = self.env['res.company'].browse(vals.get('company_id')) or self.env.company
                vals['journal_id'] = self.env['account.journal']._get_sample_journal(company).id
        moves = super().create(vals_list)
        moves._free_sample_lines()
        return moves

    def write(self, vals):
        if 'is_sample' in vals and 'journal_id' not in vals:
            for company, moves in self.grouped('company_id').items():
                moves = moves.filtered(lambda m: m.is_sample != bool(vals['is_sample']))
                if not moves:
                    continue
                journal = (self.env['account.journal']._get_sample_journal(company) if vals['is_sample']
                           else moves[0]._search_default_journal())
                super(AccountMove, moves).write({'journal_id': journal.id})
        res = super().write(vals)
        if {'is_sample', 'journal_id', 'invoice_line_ids', 'line_ids'} & set(vals) \
                and not self.env.context.get('skip_free_sample'):
            self._free_sample_lines()
        return res

    def _post(self, soft=True):
        self._free_sample_lines()
        return super()._post(soft=soft)

    def _get_starting_sequence(self):
        """SAM-001, SAM-002... never restarting. RSAM-001 for credit notes."""
        if self.journal_id.is_sample:
            refund = self.journal_id.refund_sequence and self.is_refund()
            return 'RSAM-000' if refund else 'SAM-000'
        return super()._get_starting_sequence()


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def _compute_price_unit(self):
        sample = self.filtered(lambda l: l.move_id.is_sample and l.display_type == 'product')
        sample.price_unit = 0.0
        super(AccountMoveLine, self - sample)._compute_price_unit()
