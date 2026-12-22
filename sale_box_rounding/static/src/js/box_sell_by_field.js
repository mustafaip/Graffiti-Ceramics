import { registry } from "@web/core/registry";
import { SelectionField, selectionField } from "@web/views/fields/selection/selection_field";

/**
 * "Sell by" on order lines: SQM / Pcs / Box. The first choice is the product's
 * own unit, so show that unit's name (e.g. "Running Mtr") when it is not SQM.
 */
export class BoxSellByField extends SelectionField {
    get options() {
        const unit = this.props.record.data.box_unit_name;
        return super.options.map(([value, label]) => [
            value,
            value === "sqm" && unit ? unit : label,
        ]);
    }
}

registry.category("fields").add("box_sell_by", {
    ...selectionField,
    component: BoxSellByField,
    fieldDependencies: [{ name: "box_unit_name", type: "char" }],
});
