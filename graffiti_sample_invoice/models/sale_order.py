from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    is_sample = fields.Boolean(
        string='Sample (Free of Cost)', copy=True, tracking=True,
        help='All prices are 0. The invoice made from this order is a sample invoice '
             'with its own number: SAM-001, SAM-002...')

    @api.onchange('is_sample')
    def _onchange_is_sample(self):
        if self.is_sample and 'fixed_discount' in self._fields:
            self.fixed_discount = 0.0

    def _free_sample_lines(self):
        """Whatever was typed or imported: a sample is free of cost."""
        for order in self.filtered('is_sample'):
            paid = order.order_line.filtered(lambda l: l.price_unit and not l.is_downpayment)
            if paid:
                paid.with_context(skip_free_sample=True).write(
                    {'price_unit': 0.0, 'technical_price_unit': 0.0})

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('is_sample') and vals.get('fixed_discount'):
                vals['fixed_discount'] = 0.0
        orders = super().create(vals_list)
        orders._free_sample_lines()
        return orders

    def write(self, vals):
        if vals.get('is_sample') and 'fixed_discount' in self._fields:
            vals = dict(vals, fixed_discount=0.0)
        res = super().write(vals)
        if {'is_sample', 'order_line'} & set(vals):
            self._free_sample_lines()
        return res

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        vals['is_sample'] = self.is_sample
        if self.is_sample:
            vals['journal_id'] = self.env['account.journal']._get_sample_journal(self.company_id).id
        return vals

    def _get_invoice_grouping_keys(self):
        # A sample and a normal order never share an invoice.
        return [*super()._get_invoice_grouping_keys(), 'is_sample']


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    @api.depends('order_id.is_sample')
    def _compute_price_unit(self):
        sample = self.filtered(
            lambda l: l.order_id.is_sample and not l.display_type and not l.is_downpayment)
        for line in sample:
            line.price_unit = 0.0
            line.technical_price_unit = 0.0
        super(SaleOrderLine, self - sample)._compute_price_unit()

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.order_id._free_sample_lines()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if vals.get('price_unit') and not self.env.context.get('skip_free_sample'):
            self.order_id._free_sample_lines()
        return res
