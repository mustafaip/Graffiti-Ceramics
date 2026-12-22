from odoo import api, fields, models

# Line fields that change the order value.
SYNC_FIELDS = {'product_id', 'product_uom_qty', 'product_uom_id', 'price_unit', 'discount',
               'tax_ids', 'sequence', 'sell_by', 'piece_qty', 'box_qty'}


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    is_fixed_discount_line = fields.Boolean(
        string='Fixed Discount Line', copy=True,
        help="Technical: line maintained from the order's 'Discount (Fixed Amount)'.")

    # The discount line's price and taxes come from _sync_fixed_discount_line.
    def _compute_price_unit(self):
        super(SaleOrderLine, self.filtered(lambda l: not l.is_fixed_discount_line))._compute_price_unit()

    def _compute_discount(self):
        super(SaleOrderLine, self.filtered(lambda l: not l.is_fixed_discount_line))._compute_discount()

    def _compute_parent_id(self):
        """Never part of the last section: its subtotal shows the goods only."""
        super()._compute_parent_id()
        self.filtered('is_fixed_discount_line').parent_id = False

    @api.depends('order_id.order_line.qty_invoiced', 'order_id.order_line.qty_delivered',
                 'order_id.order_line.product_uom_qty', 'order_id.order_line.price_unit')
    def _compute_qty_to_invoice(self):
        """The discount is invoiced in proportion to the goods, not in full on
        the first (partial) invoice; the last invoice takes what is left."""
        super()._compute_qty_to_invoice()
        for line in self.filtered(lambda l: l.is_fixed_discount_line and l.state == 'sale'):
            goods = line.order_id.order_line.filtered(
                lambda l: not l.display_type and not l.is_downpayment
                and not l.is_fixed_discount_line and l.product_uom_qty)
            left = line.product_uom_qty - line.qty_invoiced
            if not line.price_unit or not goods:
                line.qty_to_invoice = 0.0
                continue
            if all(g.product_uom_id.compare(g.qty_invoiced + g.qty_to_invoice, g.product_uom_qty) >= 0
                   for g in goods):
                line.qty_to_invoice = left
                continue
            total = sum(goods.mapped('price_subtotal'))
            part = sum(g.price_subtotal * g.qty_to_invoice / g.product_uom_qty for g in goods)
            share = round(part / total, 2) if total else 0.0
            line.qty_to_invoice = max(min(share, left), -line.qty_invoiced)

    def _prepare_invoice_line(self, **optional_values):
        res = super()._prepare_invoice_line(**optional_values)
        if self.is_fixed_discount_line and 'is_fixed_discount_line' in self.env['account.move.line']._fields:
            res['is_fixed_discount_line'] = True
        return res

    # ------------------------------------------------------------------
    # Lines changed without saving the order form (catalog, imports)
    # ------------------------------------------------------------------
    def _fixed_discount_sync_orders(self, orders):
        if not self.env.context.get('skip_fixed_discount_sync'):
            orders.exists().filtered('fixed_discount')._sync_fixed_discount_line()

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._fixed_discount_sync_orders(lines.order_id)
        return lines

    def write(self, vals):
        res = super().write(vals)
        if SYNC_FIELDS & set(vals):
            self._fixed_discount_sync_orders(self.order_id)
        return res

    def unlink(self):
        orders = self.order_id
        res = super().unlink()
        self._fixed_discount_sync_orders(orders)
        return res
