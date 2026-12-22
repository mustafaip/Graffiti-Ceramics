import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import {
    buildM2OFieldDescription,
    Many2OneField,
} from "@web/views/fields/many2one/many2one_field";
import { useOpenMany2XRecord } from "@web/views/fields/relational_utils";
import { _t } from "@web/core/l10n/translation";
import {
    SaleOrderLineProductField,
    saleOrderLineProductField,
} from "@sale/js/sale_product_field/sale_product_field";

/**
 * "Create and edit..." in an alternate-name list must create a PRODUCT (its
 * regular name joins the list by itself), not an alternate name. Opens the
 * product form in a popup and puts the new product on the line.
 */
const createsProduct = (Base) =>
    class extends Base {
        setup() {
            super.setup();
            this.alternateNameOrm = useService("orm");
            this.openNewProduct = useOpenMany2XRecord({
                resModel: "product.template",
                activeActions: { create: true, createEdit: true, write: true },
                isToMany: false,
                fieldString: _t("Product"),
                onRecordSaved: (record) => this.setNewProduct(record.resId),
                onRecordDiscarded: () => {},
            });
        }

        async setNewProduct(productTmplId) {
            const value = await this.alternateNameOrm.call(
                "product.alternate.name",
                "get_regular_name",
                [productTmplId]
            );
            await this.m2oProps.update(value);
        }

        get m2oProps() {
            return {
                ...super.m2oProps,
                createAction: ({ context }) =>
                    this.openNewProduct({
                        context: { ...context, default_sale_ok: true, default_is_storable: true },
                    }),
            };
        }
    };

/**
 * The "Product" column of the order lines picks an alternate name, and the
 * server fills in the product. Odoo's own product column also opens the
 * combo, variant and optional-product dialogs after a pick; a plain field
 * did not, so a combo product arrived without its items and at 0.
 *
 * This field behaves exactly like Odoo's product column (same dialogs, same
 * "Edit configuration" button), just with an alternate name as its value.
 */
export class AlternateNameProductField extends createsProduct(SaleOrderLineProductField) {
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

/** Same, for the invoice lines ("Sold As"). */
export class AlternateNameField extends createsProduct(Many2OneField) {}

registry.category("fields").add("alternate_name_many2one", {
    ...buildM2OFieldDescription(AlternateNameField),
});
