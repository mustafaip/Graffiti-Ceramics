from odoo import api, fields, models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    alternate_name_id = fields.Many2one(
        "product.alternate.name",
        string="Sold As",
        compute="_compute_alternate_name_id",
        store=True,
        readonly=False,
        copy=True,
        index="btree_not_null",
        ondelete="set null",
        help="Alternate name carried over from the sales order line, so the "
        "invoice prints the same name the customer ordered.",
    )

    @api.depends("product_id")
    def _compute_alternate_name_id(self):
        """Drop a picked name that doesn't belong to the line's product."""
        for line in self:
            alt = line.alternate_name_id
            if alt and alt.product_tmpl_id != line.product_id.product_tmpl_id:
                line.alternate_name_id = False

    @api.onchange("alternate_name_id")
    def _onchange_alternate_name_id(self):
        """Direct invoices: choosing a name fills in the original product."""
        for line in self:
            alt = line.alternate_name_id
            if alt and line.product_id.product_tmpl_id != alt.product_tmpl_id:
                line.product_id = alt.product_tmpl_id.product_variant_id

    def _get_alternate_name(self):
        """Return the alias record to print, or an empty recordset."""
        self.ensure_one()
        alt = self.alternate_name_id
        if (
            alt
            and not alt.is_primary
            and alt.product_tmpl_id == self.product_id.product_tmpl_id
        ):
            return alt
        return self.env["product.alternate.name"]

    def _get_alternate_display_name(self, alt):
        """Same format as the sale order line: [code] Alias (variant)."""
        self.ensure_one()
        product = self.product_id.with_context(
            lang=self.move_id._get_lang(), display_default_code=False
        )
        base = product.display_name
        tmpl_name = product.product_tmpl_id.name
        if tmpl_name and base.startswith(tmpl_name):
            base = alt.name + base[len(tmpl_name):]
        else:
            base = alt.name
        code = alt.code or product.default_code
        return "[%s] %s" % (code, base) if code else base

    @api.depends("alternate_name_id")
    def _compute_label(self):
        super()._compute_label()
        for line in self:
            alt = line._get_alternate_name()
            if not alt or not line.product_id or not line.label:
                continue
            # Standard label = product display name (+ "\n" + description).
            # Swap the leading product display name for the alias.
            std_name = line.product_id.with_context(
                lang=line.move_id._get_lang(),
                display_default_code=self.env.context.get("display_default_code", True),
            ).display_name
            alias_name = line._get_alternate_display_name(alt)
            label = line.label
            if label.startswith(std_name):
                line.label = alias_name + label[len(std_name):]
            elif not line.name:
                line.label = alias_name
            else:
                line.label = alias_name + "\n" + line.name

    def _inverse_label(self):
        # When an alias is printed, strip the alias header (not the regular
        # product name) before storing the remaining text as description.
        alias_lines = self.filtered(
            lambda l: l.product_id and l.label and l._get_alternate_name()
        )
        for line in alias_lines:
            header = line._get_alternate_display_name(line._get_alternate_name())
            label = line.label
            if label.startswith(header):
                line.name = label[len(header):].removeprefix("\n")
            else:
                line.name = label
        super(AccountMoveLine, self - alias_lines)._inverse_label()
