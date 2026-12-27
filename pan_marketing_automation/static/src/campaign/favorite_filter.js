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

    /** Odoo's looks at fields of a mailing. */
    _updateFilterIcons() {}
}

registry.category("fields").add("pan_favorite_filter", {
    ...registry.category("fields").get("mailing_filter"),
    component: FavoriteFilter,
});
