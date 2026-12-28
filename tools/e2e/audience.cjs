// Copyright 2026 Pantalytics
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// The audience on the screen: favorite filters, archived records, the records behind a
// number, Applied Filter, Save & New, and a new record in the test dialog. Makes its own
// records, all named after RUN, and archives its campaigns at the end.
const {RUN, Session, check, open} = require("./lib.cjs");

const CAMPAIGN = "automation.configuration";

module.exports = async function audience() {
    const admin = await new Session().login("admin");
    const [contact] = await admin.call("ir.model", "search", [[["model", "=", "res.partner"]]]);
    const tag = await admin.create("res.partner.category", {name: `Audience ${RUN}`});
    for (const [name, active] of [["Daan", true], ["Eva", true], ["Finn", false]]) {
        await admin.create("res.partner", {
            name: `${name} ${RUN}`,
            email: `${name.toLowerCase()}@test.example.com`,
            active,
            category_id: [[4, tag]],
        });
    }
    const filter = `[("category_id", "in", [${tag}])]`;
    const id = await admin.create(CAMPAIGN, {
        name: `Audience ${RUN}`,
        model_id: contact,
        editable_domain: filter,
    });
    const u = await open("admin");
    const {page} = u;
    const clean = () => u.errors.splice(0).join(" | ") || true;
    const modal = page.locator(".modal:not(.o_inactive_modal)");
    const field = (name, scope = page) => scope.locator(`.o_field_widget[name="${name}"]`);
    const number = async (name, scope) => (await field(name, scope).innerText()).trim();
    const openCampaign = async (which = id) => {
        await u.go(`odoo/marketing-campaigns/${which}`);
        await page.waitForSelector(".o_pan_flow");
    };
    const save = async () => {
        await page.locator(".o_form_button_save").click();
        await u.settle();
    };

    await check("E47", "the filter: its operators are read in full, and there is one switch for archived", async () => {
        const said = [];
        for (const phone of [false, true]) {
            const own = await open("admin", {phone});
            await own.go(`odoo/marketing-campaigns/${id}`);
            const editor = own.page.locator(".o_field_widget[name=editable_domain]");
            await editor.locator(".fa-caret-right").click();
            await editor.locator(".o_tree_editor_condition").first().waitFor();
            const operator = editor.locator(".o_tree_editor_condition > .o_tree_editor_editor").nth(1);
            const width = (await operator.boundingBox()).width;
            const switches = await editor.locator("input[type=checkbox]").count();
            (width < 150 || switches) && said.push(`${width} wide, ${switches} switches`);
            await own.close();
        }
        return said.join() || true;
    });
    await check("E40", "a double click saves the filter once as a favorite; it is in the menu", async () => {
        await openCampaign();
        await page.click(".o_pan_save_favorite");
        await page.fill(".o_mass_mailing_filter_name", `VIP ${RUN}`);
        await page.locator(".o_mass_mailing_btn_save_filter").evaluate((button) => {
            button.click();
            button.click();
        });
        await u.settle();
        const saved = await admin.count("mailing.filter", [["name", "=", `VIP ${RUN}`]]);
        if (saved !== 1) {
            return `saved ${saved} times`;
        }
        const shown = await field("pan_favorite_id").locator("input").inputValue();
        const again = await page.locator(".o_pan_save_favorite").count();
        await save();
        await page.locator(".o_menu_sections button", {hasText: "Configuration"}).click();
        await page.locator(".o-dropdown--menu a", {hasText: "Favorite Filters"}).click();
        await page.locator(".o_data_row", {hasText: `VIP ${RUN}`}).waitFor();
        return (shown === `VIP ${RUN}` && !again && clean()) || `${shown}, saved again: ${again}`;
    });
    await check("E41", "a favorite on a running campaign: asked first, then copied", async () => {
        const [one] = await admin.call("res.partner", "search", [[["name", "=", `Daan ${RUN}`]]]);
        const running = await admin.create(CAMPAIGN, {
            name: `Running ${RUN}`,
            model_id: contact,
            editable_domain: `[("id", "=", ${one})]`,
        });
        await admin.create(`${CAMPAIGN}.step`, {
            name: "Tag",
            configuration_id: running,
            step_type: "tag",
            trigger_type: "start",
            trigger_interval: 0,
            pan_tag_ref: `res.partner.category,${tag}`,
        });
        await admin.call(CAMPAIGN, "start_automation", [[running]]);
        await openCampaign(running);
        await field("pan_favorite_id").locator("input").fill(`VIP ${RUN}`);
        await page.locator(`.o-autocomplete--dropdown-item:has-text("VIP ${RUN}")`).click();
        await u.settle();
        await page.locator(".o_form_button_save").click();
        const text = await modal.innerText();
        await modal.locator("button.btn-primary").click();
        await modal.waitFor({state: "detached"});
        await u.settle();
        const now = await admin.get(CAMPAIGN, running, "editable_domain");
        // Daan is not in yet: the job did not run. So one more, Eva.
        return (text.includes("1 more") && now === filter && clean()) || `${text} ${now}`;
    });
    await check("E42", "Include Archived counts one more, and the number opens them all", async () => {
        await openCampaign();
        const without = await number("pan_audience_count");
        await field("pan_include_archived").locator("input").check();
        await u.settle();
        const included = await number("pan_audience_count");
        await page.click("button[name=action_pan_view_audience]");
        await page.waitForSelector(".o_list_view .o_data_row");
        const rows = await page.locator(".o_data_row").count();
        const words = `${without}, ${included}, ${rows}`;
        return (words === "2, 3, 3" && clean()) || words;
    });
    await check("E43", "an activity: Applied Filter with its number, which opens the records", async () => {
        await openCampaign();
        await page.click(".o_pan_flow_add");
        await modal.waitFor();
        await field("name", modal).locator("input").fill("Counted");
        const facet = await field("pan_applied_domain", modal).locator(".o_facet_value").innerText();
        const count = await number("pan_matching_count", modal);
        await modal.locator("button[name=action_pan_view_matching]").click();
        await page.waitForSelector(".o_list_view .o_data_row");
        const rows = await page.locator(".o_data_row").count();
        const right = facet.includes(`Audience ${RUN}`) && count === "3" && rows === 3;
        return (right && clean()) || `${facet}, ${count}, ${rows}`;
    });
    await check("E44", "Save & New: an empty one in the same place; not for one that exists", async () => {
        await openCampaign();
        await page.locator(".o_pan_flow_next").first().click();
        await page.click("[data-trigger=mail_open]");
        await modal.waitFor();
        for (const name of ["Second", "Third"]) {
            await field("name", modal).locator("input").fill(name);
            await modal.locator(".o_form_button_save_new").click();
            await page.waitForFunction(
                () => !document.querySelector(".modal .o_field_widget[name=name] input").value
            );
        }
        await page.keyboard.press("Escape");
        await modal.waitFor({state: "detached"});
        await u.settle();
        const names = await page.locator(".o_pan_flow_child .o_pan_flow_name").allInnerTexts();
        await page.locator(".o_pan_flow_name").first().click();
        await modal.waitFor();
        const there = await modal.locator(".o_form_button_save_new").count();
        await page.keyboard.press("Escape");
        await modal.waitFor({state: "detached"});
        return (names.join() === "Second,Third" && !there && clean()) || `${names}, ${there}`;
    });
    await check("E45", "the test dialog: an archived one is found, a new contact is made", async () => {
        await page.click("button[name=action_pan_test]");
        await modal.waitFor();
        const input = field("resource_ref", modal).locator("input").first();
        await input.fill(`Finn ${RUN}`);
        await page.locator(`.o-autocomplete--dropdown-item >> text="Finn ${RUN}"`).waitFor();
        await input.fill("");
        await page.keyboard.press("Tab");
        await u.settle();
        await input.fill(`Gijs ${RUN}`);
        await page.locator(".o-autocomplete--dropdown-item", {hasText: `Create "Gijs`}).click();
        await u.settle();
        await modal.locator("button[name=test_record]").click();
        await page.waitForSelector(".o_pan_flow_run");
        const made = await admin.count("res.partner", [["name", "=", `Gijs ${RUN}`]]);
        const title = await page.locator(".o_form_view").innerText();
        return (made === 1 && title.includes(`Gijs ${RUN}`) && clean()) || `${made} made`;
    });
    await check("E46", "on a phone nothing sticks out", async () => {
        const phone = await open("admin", {phone: true});
        const wide = [];
        const measure = async (what) => {
            await phone.settle();
            const over = await phone.page.evaluate(() =>
                [...document.querySelectorAll(".modal, .o_content, body")].some(
                    (el) => el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== "hidden"
                )
            );
            over && wide.push(what);
        };
        await phone.go(`odoo/marketing-campaigns/${id}`);
        await measure("campaign");
        await phone.page.click(".o_pan_flow_add");
        await phone.page.waitForSelector(".modal .o_form_button_save_new");
        await measure("activity");
        const errors = phone.errors.join(" | ");
        await phone.close();
        return errors || wide.join(", ") || true;
    });

    const made = await admin.call(CAMPAIGN, "search", [[["name", "like", RUN]]]);
    await admin.call(CAMPAIGN, "write", [made, {active: false}]);
    await u.close();
};
