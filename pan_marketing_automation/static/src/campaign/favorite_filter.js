// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { FieldMany2OneMailingFilter } from "@mass_mailing/js/mailing_m2o_filter";
import { registry } from "@web/core/registry";

/** Odoo's favorite filters on a campaign. The field holds the favorite that is the same as
 *  the filter, so without one the filter can be saved. */
export class FavoriteFilter extends FieldMany2OneMailingFilter {
    static template = "pan_marketing_automation.FavoriteFilter";

    get canSave() {
        const { data } = this.props.record;
        const filter = data[this.props.domain_field] || "[]";
        return !data[this.props.name] && filter.replace(/\s/g, "") !== "[]";
    }

    /** Once, also with a double click. The server refuses a name this user has already and
     *  a filter with a value that is not filled in. */
    async onSaveFilter(ev) {
        const input = document.querySelector("input.o_mass_mailing_filter_name");
        const name = input?.value.trim();
        if (!name) {
            return super.onSaveFilter(ev);
        }
        if (this.saving) {
            return;
        }
        this.saving = true;
        try {
            const { data } = this.props.record;
            const id = await this.orm.call("automation.configuration", "pan_save_favorite", [
                name,
                data[this.props.model_field].id,
                data[this.props.domain_field],
            ]);
            await this.props.record.update({
                [this.props.name]: { id, display_name: name },
            });
        } finally {
            this.saving = false;
        }
    }

    /** Odoo's looks at fields of a mailing. */
    _updateFilterIcons() {}
}

registry.category("fields").add("pan_favorite_filter", {
    ...registry.category("fields").get("mailing_filter"),
    component: FavoriteFilter,
});
