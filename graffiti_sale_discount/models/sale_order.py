from odoo import _, api, Command, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare

# Order fields whose change can alter the discount line.
SYNC_FIELDS = {'fixed_discount', 'fixed_discount_basis', 'order_line',
               'pricelist_id', 'fiscal_position_id', 'is_sample'}


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    fixed_discount = fields.Monetary(
        string='Discount (Fixed Amount)', currency_field='currency_id', copy=True, tracking=True,
        help='Discount given on the whole order as a figure (not %, not per line). '
             'The totals follow when the order is saved.')
    fixed_discount_basis = fields.Selection(
        [('total', 'Off the Total (incl. VAT)'),
         ('untaxed', 'Before VAT')],
        string='Discount Basis', default='total', required=True, copy=True,
        help='Off the Total: the grand total drops by exactly the figure you type '
             '(VAT is reduced automatically). Before VAT: the figure is taken off the '
             'untaxed amount and VAT is then added on what is left.')
    fixed_discount_net = fields.Monetary(
        string='Discount (Net)', compute='_compute_fixed_discount_net')
    amount_before_discount = fields.Monetary(
        string='Sub Total', compute='_compute_fixed_discount_net')

    @api.depends('amount_untaxed', 'order_line.price_subtotal', 'order_line.is_fixed_discount_line')
    def _compute_fixed_discount_net(self):
        for order in self:
            net = -sum(order.order_line.filtered('is_fixed_discount_line').mapped('price_subtotal'))
            order.fixed_discount_net = net
            order.amount_before_discount = order.amount_untaxed + net

    # ------------------------------------------------------------------
    # Fixed discount -> ONE negative "Discount" line, kept in sync
    # ------------------------------------------------------------------
    def _fixed_discount_product(self):
        """Odoo's own discount product of the company (created once)."""
        self.ensure_one()
        product = self.company_id.sudo().sale_discount_product_id
        if not product:
            # Each database makes its own: never sent through the connector.
            wizard = self.env['sale.order.discount'].sudo().with_context(
                oc_connector_sync=True).with_company(self.company_id).create(
                {'sale_order_id': self.id})
            product = wizard._get_discount_product()
        return self.env['product.product'].browse(product.id)

    def _sync_fixed_discount_line(self):
        """Create / update / remove the discount line. Server-side only (on
        save), like on the invoice."""
        for order in self.with_context(skip_fixed_discount_sync=True):
            if order.state == 'cancel' or order.locked:
                continue
            discount_lines = order.order_line.filtered('is_fixed_discount_line')
            goods = (order.order_line - discount_lines).filtered(
                lambda l: not l.display_type and not l.is_downpayment)
            currency = order.currency_id or order.company_id.currency_id
            amount = currency.round(order.fixed_discount or 0.0)

            if amount <= 0 or not goods:
                if discount_lines and order.state == 'sale':
                    # Lines of a confirmed order cannot be deleted.
                    discount_lines.write({'price_unit': 0.0})
                elif discount_lines:
                    discount_lines.unlink()
                continue

            base = sum(goods.mapped(
                'price_total' if order.fixed_discount_basis == 'total' else 'price_subtotal'))
            if currency.compare_amounts(amount, base) > 0:
                raise ValidationError(_(
                    'The fixed discount (%(discount)s) cannot exceed the order amount (%(base)s).',
                    discount=amount, base=currency.round(base)))

            # Taxes follow the biggest line, as on the invoice.
            taxes = max(goods, key=lambda l: l.price_subtotal).tax_ids
            price = amount
            if order.fixed_discount_basis == 'total' and order.document_tax_mode != 'tax_included':
                rate = sum(t.amount for t in taxes
                           if t.amount_type == 'percent' and not t.price_include) / 100.0
                price = amount / (1.0 + rate)
            vals = {
                'price_unit': -price,
                'discount': 0.0,
                'product_uom_qty': 1.0,
                'tax_ids': [Command.set(taxes.ids)],
                'sequence': max(order.order_line.filtered(
                    lambda l: not l.is_fixed_discount_line and not l.is_downpayment
                ).mapped('sequence')) + 1,
            }
            line, extra = discount_lines[:1], discount_lines[1:]
            extra.unlink()
            if not line:
                self.env['sale.order.line'].with_context(skip_fixed_discount_sync=True).create({
                    'order_id': order.id,
                    'product_id': order._fixed_discount_product().id,
                    'name': _('Discount'),
                    'is_fixed_discount_line': True,
                    **vals,
                })
            elif (float_compare(line.price_unit, vals['price_unit'], precision_digits=4)
                    or line.discount or line.product_uom_qty != 1.0
                    or line.tax_ids != taxes or line.sequence < vals['sequence']):
                line.write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        orders = super(SaleOrder, self.with_context(skip_fixed_discount_sync=True)).create(vals_list)
        orders = orders.with_env(self.env)
        if not self.env.context.get('skip_fixed_discount_sync'):
            orders.filtered('fixed_discount')._sync_fixed_discount_line()
        return orders

    def write(self, vals):
        if self.env.context.get('skip_fixed_discount_sync') or not SYNC_FIELDS & set(vals):
            return super().write(vals)
        # One sync at the end, not one per changed line.
        res = super(SaleOrder, self.with_context(skip_fixed_discount_sync=True)).write(vals)
        self._sync_fixed_discount_line()
        return res

    def _recompute_prices(self):
        super()._recompute_prices()
        self.filtered('fixed_discount')._sync_fixed_discount_line()

    def _get_update_prices_lines(self):
        return super()._get_update_prices_lines().filtered(lambda l: not l.is_fixed_discount_line)

    def _recompute_taxes(self):
        super()._recompute_taxes()
        self.filtered('fixed_discount')._sync_fixed_discount_line()

    def _get_order_lines_to_report(self):
        # PDF and portal show the discount in the totals instead.
        return super()._get_order_lines_to_report().filtered(lambda l: not l.is_fixed_discount_line)

    # ------------------------------------------------------------------
    # Invoice
    # ------------------------------------------------------------------
    def _create_invoices(self, final=False, grouped=False):
        moves = super()._create_invoices(final=final, grouped=grouped)
        if 'fixed_discount' not in self.env['account.move']._fields:
            return moves
        # Fill in the invoice's own discount field, so it prints and can be
        # changed there as usual. The line itself came from the order.
        for move in moves.sudo():
            lines = move.invoice_line_ids.filtered('is_fixed_discount_line')
            if not lines:
                continue
            bases = set(lines.sale_line_ids.order_id.mapped('fixed_discount_basis'))
            basis = 'untaxed' if bases == {'untaxed'} else 'total'
            amount = -sum(lines.mapped('price_total' if basis == 'total' else 'price_subtotal'))
            if amount > 0:
                move.with_context(skip_fixed_discount_sync=True).write({
                    'fixed_discount': move.currency_id.round(amount),
                    'fixed_discount_basis': basis,
                })
        return moves
