from odoo import api, fields, models


class ProductAlternateName(models.Model):
    _name = "product.alternate.name"
    _description = "Product Alternate Name"
    _order = "sequence, id"
    _rec_names_search = ["name", "code", "product_tmpl_id"]

    _name_uniq = models.Constraint(
        "UNIQUE(product_tmpl_id, name)",
        "This alternate name already exists for this product.",
    )

    sequence = fields.Integer(default=10)
    name = fields.Char(string="Alternate Name", required=True, translate=True)
    code = fields.Char(
        string="Alternate Code",
        help="Optional alternate reference / customer code for this name.",
    )
    description_sale = fields.Text(
        string="Sales Description",
        translate=True,
        help="Optional. If set, replaces the product's sales description "
        "on quotations when this alternate name is used.",
    )
    product_tmpl_id = fields.Many2one(
        "product.template",
        string="Product",
        required=True,
        index=True,
        ondelete="cascade",
    )
    active = fields.Boolean(default=True)
    is_primary = fields.Boolean(
        string="Regular Name",
        default=False,
        help="Technical entry carrying the product's regular name so regular "
        "products and aliases can be picked from the same list.",
    )

    @api.model
    def _ensure_primary_names(self):
        """Every product must have its regular-name entry, or it can't be
        picked on a sales line. Products created outside the ORM (SQL
        imports, other modules' data, a failed earlier install...) would be
        missing from the list: add the entry for them on the fly."""
        self.env.cr.execute(
            """
            SELECT pt.id FROM product_template pt
             WHERE NOT EXISTS (
                   SELECT 1 FROM product_alternate_name a
                    WHERE a.product_tmpl_id = pt.id AND a.is_primary)
            """
        )
        missing = [row[0] for row in self.env.cr.fetchall()]
        if missing:
            self.env["product.template"].sudo().with_context(
                active_test=False
            ).browse(missing)._sync_primary_alternate_name()

    @api.model
    def get_regular_name(self, product_tmpl_id):
        """The regular-name entry of a product just created from an order or
        invoice line, as the web client expects a many2one value."""
        template = self.env["product.template"].browse(product_tmpl_id)
        template.check_access("read")
        domain = [("product_tmpl_id", "=", template.id), ("is_primary", "=", True)]
        entry = self.search(domain, limit=1)
        if not entry:
            template._sync_primary_alternate_name()
            entry = self.search(domain, limit=1)
        return {"id": entry.id, "display_name": entry.name}

    @api.model
    def name_search(self, name="", domain=None, operator="ilike", limit=100):
        # Dropdown searches can run on a read-only cursor: never write there
        # (the upgrade migration repairs existing data in that case).
        if not getattr(self.env.cr, "readonly", False):
            self._ensure_primary_names()
        return super().name_search(name, domain, operator, limit)

    @api.depends("name", "product_tmpl_id.display_name")
    def _compute_display_name(self):
        for rec in self:
            name = rec.name or rec.product_tmpl_id.name or ""
            if (
                name
                and rec.product_tmpl_id
                and not rec.is_primary
                and not self.env.context.get("alt_name_only")
            ):
                rec.display_name = "%s (%s)" % (name, rec.product_tmpl_id.display_name)
            else:
                rec.display_name = name
