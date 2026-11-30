from odoo import api, models
from odoo.fields import Domain


class ProductProduct(models.Model):
    _inherit = "product.product"

    @api.model
    def _search_display_name(self, operator, value):
        domain = super()._search_display_name(operator, value)
        if value and operator in ("ilike", "like", "=", "=ilike", "=like"):
            alt = Domain(
                "product_tmpl_id.alternate_name_ids.name", operator, value
            ) | Domain("product_tmpl_id.alternate_name_ids.code", operator, value)
            return Domain(domain) | alt
        return domain

    @api.model
    def name_search(self, name="", domain=None, operator="ilike", limit=100):
        """Odoo 20's product.product.name_search does not go through
        _search_display_name, so add products matching an alternate name/code."""
        res = super().name_search(name, domain, operator, limit)
        if not name or operator not in ("ilike", "like", "=", "=ilike", "=like"):
            return res
        if limit and len(res) >= limit:
            return res
        found = [r[0] for r in res]
        alt_domain = Domain(domain or Domain.TRUE) & Domain("id", "not in", found) & (
            Domain("product_tmpl_id.alternate_name_ids.name", operator, name)
            | Domain("product_tmpl_id.alternate_name_ids.code", operator, name)
        )
        extra = self.search_fetch(
            alt_domain, ["display_name"], limit=(limit - len(res)) if limit else None
        )
        return res + [(p.id, p.display_name) for p in extra.sudo()]
