// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";

const RUNNING = ["periodic", "ondemand"];

/** Asks before a running campaign lets more people in. */
class CampaignFormController extends FormController {
    async onWillSaveRecord(record, changes) {
        if (!record.resId || !RUNNING.includes(record.data.state)) {
            return;
        }
        const count = await this.orm.call(record.resModel, "pan_count_extra", [
            [record.resId],
            changes,
        ]);
        if (!count) {
            return;
        }
        return new Promise((resolve) => {
            this.dialogService.add(
                ConfirmationDialog,
                {
                    title: _t("Participants"),
                    body: _t("%s more records get in.", count),
                    confirmLabel: _t("Save"),
                    confirm: () => resolve(true),
                    cancel: () => resolve(false),
                },
                { onClose: () => resolve(false) }
            );
        });
    }

    /** Closing the page saves without a question: then the browser asks. */
    async beforeUnload(ev) {
        const { root } = this.model;
        if (root.dirty && root.resId && RUNNING.includes(root.data.state)) {
            ev.preventDefault();
            ev.returnValue = "Unsaved changes";
            return;
        }
        return super.beforeUnload(ev);
    }
}

registry.category("views").add("pan_campaign_form", {
    ...formView,
    Controller: CampaignFormController,
});
