// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { Component, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

/** The filter of an activity: in words, with who fits. Asked for when it is opened. */
export class FlowFilter extends Component {
    static template = "pan_marketing_automation.FlowFilter";
    static props = { stepId: Number, open: Function };

    setup() {
        this.orm = useService("orm");
        this.trees = useService("tree_processor");
        this.state = useState({ shown: false, conditions: [], count: false, ready: false });
    }

    async toggle() {
        this.state.shown = !this.state.shown;
        if (!this.state.shown) {
            return;
        }
        this.state.ready = false;
        const { model, filters, count } = await this.orm.call(
            "automation.configuration.step",
            "pan_get_flow_filter",
            [[this.props.stepId]]
        );
        const conditions = await Promise.all(filters.map((domain) => this.describe(model, domain)));
        Object.assign(this.state, { conditions, count, ready: true });
    }

    async describe(model, domain) {
        try {
            const tree = await this.trees.treeFromDomain(model, domain);
            return await this.trees.getDomainTreeDescription(model, tree);
        } catch {
            return domain; // it does not work, or its app is gone
        }
    }
}
