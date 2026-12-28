// Copyright 2026 Pantalytics B.V.
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import { registry } from "@web/core/registry";
import { GraphRenderer } from "@web/views/graph/graph_renderer";
import { graphView } from "@web/views/graph/graph_view";

const LENGTH = 30;

/** Links as people know them: without https://www. and, when that is enough to tell them
 *  apart, without what comes after the page. The end says most, so a long one loses its
 *  middle. */
export function shortenUrls(urls) {
    const plain = urls.map((url) => String(url).replace(/^https?:\/\/(www\.)?/, ""));
    const pages = plain.map((url) => url.replace(/(.)\/?([?#].*)?$/, "$1"));
    return plain.map((url, index) => {
        const page = pages[index];
        const same = pages.some((other, i) => other === page && plain[i] !== url);
        const short = same ? url : page;
        if (short.length <= LENGTH) {
            return short;
        }
        const end = Math.ceil(LENGTH * 0.6);
        return `${short.slice(0, LENGTH - end - 1)}…${short.slice(-end)}`;
    });
}

class LinkGraphRenderer extends GraphRenderer {
    getScaleOptions() {
        const scales = super.getScaleOptions();
        if (scales.x) {
            const labels = shortenUrls(this.model.data.labels);
            scales.x.ticks.callback = (_value, index) => labels[index];
        }
        return scales;
    }
}

registry.category("views").add("pan_link_graph", { ...graphView, Renderer: LinkGraphRenderer });
