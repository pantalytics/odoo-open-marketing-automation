// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { Component, status, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { deserializeDateTime, toLocaleDateTimeString } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { FlowFilter } from "./flow_filter";
import { FlowGraph, useFlowGraphs } from "./flow_graph";

/** The activities of a campaign or a participant, each under the one it follows. */
class Flow extends Component {
    static props = { ...standardFieldProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.state = useState({ busy: false });
    }

    get rows() {
        return this.props.record.data[this.props.name] || [];
    }

    /** One thing at a time: a second click while the first is on its way does nothing. */
    async once(work) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            return await work();
        } finally {
            this.state.busy = false;
        }
    }

    async reload() {
        if (status(this) === "mounted") {
            await this.props.record.load();
        }
    }
}

export class CampaignFlow extends Flow {
    static template = "pan_marketing_automation.CampaignFlow";
    static components = { Dropdown, DropdownItem, FlowFilter, FlowGraph };

    setup() {
        super.setup();
        this.graphs = useFlowGraphs(() => this.props.record.resId, () => this.rows);
    }

    showsGraph(row) {
        return this.graphs.shows(row);
    }

    /** The dialog writes by itself, so what is on the screen goes first. */
    async saved() {
        const record = this.props.record;
        return record.isNew || (await record.isDirty()) ? record.save() : true;
    }

    openActivity(resId, context = {}) {
        return this.once(async () => {
            if (!(await this.saved())) {
                return;
            }
            await this.action.doAction(
                {
                    type: "ir.actions.act_window",
                    name: resId ? _t("Activity") : _t("Add Activity"),
                    res_model: "automation.configuration.step",
                    res_id: resId,
                    views: [[false, "form"]],
                    target: "new",
                    context: { default_configuration_id: this.props.record.resId, ...context },
                },
                { onClose: () => this.reload() }
            );
        });
    }

    addActivity() {
        return this.openActivity(false, { default_trigger_type: "start" });
    }

    addNext(row, trigger) {
        // Not two mails at once, and time to open the first.
        const days = trigger.includes("_not_") ? 3 : trigger === "after_step" && row.sends ? 1 : 0;
        return this.openActivity(false, {
            default_parent_id: row.id,
            default_trigger_type: trigger,
            default_trigger_interval: days,
            default_trigger_interval_type: days ? "days" : "hours",
        });
    }

    async call(row, method, context = {}) {
        return this.once(async () => {
            if (await this.saved()) {
                await this.action.doActionButton({
                    type: "object",
                    name: method,
                    resModel: "automation.configuration.step",
                    resId: row.id,
                    resIds: [row.id],
                    context: this.props.record.context,
                    buttonContext: context,
                });
            }
        });
    }

    openResults(row, result) {
        return this.call(row, "action_pan_view_results", { pan_result: result });
    }

    /** How many activities come after this one, at any depth. */
    countAfter(row) {
        const rows = this.rows.slice(this.rows.indexOf(row) + 1);
        const end = rows.findIndex((other) => other.depth <= row.depth);
        return end === -1 ? rows.length : end;
    }

    deleteActivity(row) {
        const after = this.countAfter(row);
        const at = this.rows.indexOf(row);
        const total = (result) =>
            this.rows
                .slice(at, at + after + 1)
                .flatMap((one) => one.results)
                .filter((figure) => figure.result === result)
                .reduce((sum, figure) => sum + figure.count, 0);
        const [done, scheduled] = [total("sent"), total("scheduled")];
        const body = [
            after
                ? _t("Delete %(name)s and the activities after it (%(count)s)?", {
                      name: row.name,
                      count: after,
                  })
                : _t("Delete %s?", row.name),
            done ? _t("Already done: %s", done) : "",
            scheduled ? _t("Scheduled, will be cancelled: %s", scheduled) : "",
        ];
        this.dialog.add(ConfirmationDialog, {
            title: _t("Delete"),
            body: body.filter(Boolean).join("\n"),
            confirmLabel: _t("Delete"),
            confirmClass: "btn-danger",
            confirm: () =>
                this.once(async () => {
                    if (await this.saved()) {
                        await this.orm.unlink("automation.configuration.step", [row.id]);
                        await this.reload();
                    }
                }),
            cancel: () => {},
        });
    }
}

export class ParticipantFlow extends Flow {
    static template = "pan_marketing_automation.ParticipantFlow";

    formatDate(value) {
        return toLocaleDateTimeString(deserializeDateTime(value));
    }

    async call(row, method) {
        return this.once(async () => {
            await this.orm.call("automation.record.step", method, [[row.id]]);
            await this.reload();
        });
    }

    run(row) {
        if (!row.for_real) {
            return this.call(row, "run");
        }
        this.dialog.add(ConfirmationDialog, {
            title: _t("Run"),
            body: _t("%s runs on the real record, also in a test.", row.name),
            confirmLabel: _t("Run"),
            confirm: () => this.call(row, "run"),
            cancel: () => {},
        });
    }
}

for (const [name, component] of [
    ["pan_campaign_flow", CampaignFlow],
    ["pan_participant_flow", ParticipantFlow],
]) {
    registry.category("fields").add(name, { component, supportedTypes: ["json"] });
}
