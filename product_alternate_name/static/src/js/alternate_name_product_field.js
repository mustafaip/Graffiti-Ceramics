import { registry } from "@web/core/registry";
import {
    SaleOrderLineProductField,
    saleOrderLineProductField,
} from "@sale/js/sale_product_field/sale_product_field";

/**
 * The "Product" column of the order lines picks an alternate name, and the
 * server fills in the product. Odoo's own product column also opens the
 * combo, variant and optional-product dialogs after a pick; a plain field
 * did not, so a combo product arrived without its items and at 0.
 *
 * This field behaves exactly like Odoo's product column (same dialogs, same
 * "Edit configuration" button), just with an alternate name as its value.
 */
export class AlternateNameProductField extends SaleOrderLineProductField {
    // After a pick, always go through Odoo's "product template chosen" flow:
    // it opens the combo / variant / optional products dialog when needed,
    // and only sets the product otherwise.
    get relation() {
        return "product.template";
    }
}

registry.category("fields").add("alternate_name_product_many2one", {
    ...saleOrderLineProductField,
    component: AlternateNameProductField,
    fieldDependencies: [
        ...saleOrderLineProductField.fieldDependencies,
        { name: "product_template_id", type: "many2one", relation: "product.template" },
        { name: "product_id", type: "many2one", relation: "product.product" },
    ],
});
