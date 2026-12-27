// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { Component, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { cookie } from "@web/core/browser/cookie";
import { getCustomColor } from "@web/core/colors/colors";
import { deserializeDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

const FIGURES = ["sent", "failed", "left_out"]; // what the lines are made of
const LINES = {
    success: { label: _t("Success"), color: "#00A78D", dash: [] },
    rejected: { label: _t("Failed or Left Out"), color: "#CE4257", dash: [5, 3] },
};

/** The graphs of all activities, in one request once the flow is on the screen, and
 *  again when a figure changed. */
export function useFlowGraphs(getCampaign, getRows) {
    const orm = useService("orm");
    const graphs = useState({
        data: null,
        shows(row) {
            const counts = row.results.filter(
                (figure) => FIGURES.includes(figure.result) && figure.count
            );
            return counts.length > 0 && (!graphs.data || row.id in graphs.data.steps);
        },
    });
    let last = 0;
    useEffect(
        (campaign, figures) => {
            const request = ++last;
            if (campaign && figures) {
                orm.call("automation.configuration", "pan_get_flow_graph", [[campaign]]).then(
                    (data) => {
                        if (request === last) {
                            graphs.data = data;
                        }
                    }
                );
            }
        },
        () => [
            getCampaign(),
            getRows()
                .flatMap((row) =>
                    row.results.map((figure) => `${row.id} ${figure.result} ${figure.count}`)
                )
                .join(),
        ]
    );
    return graphs;
}

/** Success against failed or left out, per day. */
export class FlowGraph extends Component {
    static template = "pan_marketing_automation.FlowGraph";
    static props = {
        name: String,
        stepId: Number,
        data: { type: [Object, { value: null }], optional: true },
    };

    setup() {
        this.canvas = useRef("canvas");
        onWillStart(() => loadBundle("web.chartjs_lib"));
        useEffect(
            () => {
                const chart = this.canvas.el && this.draw();
                return () => chart?.destroy();
            },
            () => [this.props.data, this.canvas.el]
        );
    }

    get lines() {
        const graph = this.props.data?.steps[this.props.stepId];
        return graph
            ? Object.entries(LINES).map(([key, line]) => ({
                  ...line,
                  key,
                  label: line.label.toString(),
                  points: graph[key],
                  total: graph[key].reduce((sum, count) => sum + count, 0),
              }))
            : [];
    }

    formatDay(day, options) {
        return deserializeDate(day).toLocaleString(options);
    }

    get since() {
        const { since } = this.props.data;
        return since && _t("Since %s", this.formatDay(since, luxon.DateTime.DATE_MED));
    }

    get description() {
        const { days } = this.props.data;
        const [success, rejected] = this.lines;
        return _t("%(name)s, %(from)s to %(to)s: %(success)s success, %(rejected)s failed or left out", {
            name: this.props.name,
            from: this.formatDay(days[0], luxon.DateTime.DATE_MED),
            to: this.formatDay(days.at(-1), luxon.DateTime.DATE_MED),
            success: success.total,
            rejected: rejected.total,
        });
    }

    draw() {
        const scheme = cookie.get("color_scheme");
        const text = getCustomColor(scheme, "#111827", "#E4E4E4");
        const grid = getCustomColor(scheme, "rgba(0,0,0,.1)", "rgba(255,255,255,.15)");
        const { days } = this.props.data;
        return new Chart(this.canvas.el, {
            type: "line",
            data: {
                labels: days.map((day) => this.formatDay(day, { day: "numeric", month: "short" })),
                datasets: this.lines.map((line) => ({
                    label: line.label,
                    data: line.points,
                    borderColor: line.color,
                    backgroundColor: line.color,
                    borderDash: line.dash,
                    borderWidth: 2,
                    pointRadius: days.length > 14 ? 0 : 3,
                    pointHoverRadius: 4,
                })),
            },
            options: {
                animation: false,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            title: ([item]) =>
                                this.formatDay(days[item.dataIndex], luxon.DateTime.DATE_MED),
                        },
                    },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        border: { color: grid },
                        ticks: { color: text, maxRotation: 0, autoSkipPadding: 24 },
                    },
                    y: {
                        beginAtZero: true,
                        border: { display: false },
                        grid: { color: grid },
                        ticks: { color: text, precision: 0, maxTicksLimit: 4 },
                    },
                },
            },
        });
    }
}
