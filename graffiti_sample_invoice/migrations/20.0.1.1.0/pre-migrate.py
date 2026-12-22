def migrate(cr, version):
    """The tick left the quotation. Remove its views first: they name a field
    that no longer exists, which would block other modules' views."""
    cr.execute("""
        DELETE FROM ir_ui_view WHERE id IN (
            SELECT res_id FROM ir_model_data
             WHERE module = 'graffiti_sample_invoice' AND model = 'ir.ui.view'
               AND name IN ('view_order_form_sample', 'view_sales_order_filter_sample',
                            'report_saleorder_document_sample'))""")
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'graffiti_sample_invoice' AND model = 'ir.ui.view'
           AND name IN ('view_order_form_sample', 'view_sales_order_filter_sample',
                        'report_saleorder_document_sample')""")
