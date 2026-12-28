// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { KanbanRenderer } from "@web/views/kanban/kanban_renderer";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { ListController } from "@web/views/list/list_controller";
import { ListRenderer } from "@web/views/list/list_renderer";
import { listView } from "@web/views/list/list_view";

/** The starter campaigns, to choose one from. */
export class Starters extends Component {
    static template = "pan_marketing_automation.Starters";
    static props = { close: { type: Function, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ starters: [], busy: false });
        onWillStart(async () => {
            this.state.starters = await this.orm.call(
                "automation.configuration",
                "pan_get_starters",
                []
            );
        });
    }

    /** In the order they came: [{name, starters}]. */
    get groups() {
        const groups = new Map();
        for (const starter of this.state.starters) {
            groups.set(starter.group, [...(groups.get(starter.group) || []), starter]);
        }
        return [...groups].map(([name, starters]) => ({ name, starters }));
    }

    async choose(starter) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const action = await this.orm.call("automation.configuration", "pan_create_starter", [
                starter.key,
            ]);
            this.props.close?.();
            await this.action.doAction(action);
        } finally {
            this.state.busy = false;
        }
    }
}

export class StartersDialog extends Component {
    static template = "pan_marketing_automation.StartersDialog";
    static components = { Dialog, Starters };
    static props = { close: Function };
}

/** In the place of "No data": the starter campaigns. */
export class CampaignHelper extends Component {
    static template = "pan_marketing_automation.CampaignHelper";
    static components = { Starters };
    static props = {
        noContentHelp: { type: String, optional: true },
        showRibbon: { type: Boolean, optional: true },
    };
}

const withStarters = (Controller) =>
    class extends Controller {
        setup() {
            super.setup();
            this.dialogs = useService("dialog");
        }
        openStarters() {
            this.dialogs.add(StartersDialog);
        }
    };

class CampaignKanbanRenderer extends KanbanRenderer {
    static components = { ...KanbanRenderer.components, ActionHelper: CampaignHelper };
}
class CampaignListRenderer extends ListRenderer {
    static components = { ...ListRenderer.components, ActionHelper: CampaignHelper };
}

const buttonTemplate = "pan_marketing_automation.CampaignButtons";
registry.category("views").add("pan_campaign_kanban", {
    ...kanbanView,
    Controller: withStarters(KanbanController),
    Renderer: CampaignKanbanRenderer,
    buttonTemplate,
});
registry.category("views").add("pan_campaign_list", {
    ...listView,
    Controller: withStarters(ListController),
    Renderer: CampaignListRenderer,
    buttonTemplate,
});
