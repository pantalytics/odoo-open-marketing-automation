// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { registry } from "@web/core/registry";
import { ListController } from "@web/views/list/list_controller";
import { listView } from "@web/views/list/list_view";

/** The mails of a campaign: an archived one would leave its activity without a mail. */
class TemplateListController extends ListController {
    setup() {
        super.setup();
        this.archiveEnabled = false;
    }
}

registry.category("views").add("pan_template_list", {
    ...listView,
    Controller: TemplateListController,
});
