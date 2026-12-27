// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { registry } from "@web/core/registry";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";

/** The dialog of an activity. A new one has Save & New: an empty one in the same place. */
class ActivityFormController extends FormController {
    async save(params) {
        const saved = await super.save(params);
        if (saved && params?.saveAndNew) {
            await this.model.load({ resId: false, resIds: [], context: this.props.context });
        }
        return saved;
    }
}

registry.category("views").add("pan_activity_form", {
    ...formView,
    Controller: ActivityFormController,
    buttonTemplate: "pan_marketing_automation.ActivityFormButtons",
});
