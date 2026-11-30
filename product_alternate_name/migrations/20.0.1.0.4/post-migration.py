def migrate(cr, version):
    """Backfill the alternate name on invoice lines already created from
    sales order lines, so existing invoices print the alias too."""
    cr.execute(
        """
        UPDATE account_move_line aml
           SET alternate_name_id = sol.alternate_name_id
          FROM sale_order_line_invoice_rel rel
          JOIN sale_order_line sol ON sol.id = rel.order_line_id
         WHERE rel.invoice_line_id = aml.id
           AND aml.alternate_name_id IS NULL
           AND sol.alternate_name_id IS NOT NULL
        """
    )
