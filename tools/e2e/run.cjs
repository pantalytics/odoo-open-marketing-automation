// Copyright 2026 Pantalytics
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// Logs in as admin/admin, opens the app and each of its screens, and a new campaign, without
// saving anything. Then campaign.cjs: a marketer builds, tests, starts and reads one, and
// audience.cjs: who a campaign is for. Those write to the database, so use a copy or a lab; mail cannot leave a server without a mail server.
// Any error in the browser's console or a page that fails is a FAIL.
//   BASE=http://127.0.0.1:8069 DB=marketing node tools/e2e/run.cjs
const audience = require("./audience.cjs");
const campaign = require("./campaign.cjs");
const {Session, check, done, open, quit} = require("./lib.cjs");
const MODULES = ["automation_oca", "pan_marketing_automation", "pan_marketing_automation_sms"];

// The menus at the top that our modules made, by the name of their icon on the home screen.
async function apps(admin) {
    const domain = [["model", "=", "ir.ui.menu"], ["module", "in", MODULES]];
    const ours = await admin.call("ir.model.data", "search_read", [domain, ["res_id"]]);
    const menus = await (await admin.fetch("/web/webclient/load_menus")).json();
    return menus.root.children
        .filter((id) => ours.some((record) => record.res_id === id))
        .map((id) => ({...menus[id], screens: screens(menus, id)}));
}

// The menus under one that open something.
function screens(menus, id) {
    const below = menus[id].children.flatMap((child) => screens(menus, child));
    return menus[id].children.length ? below : [menus[id]];
}

(async () => {
    let u = null;
    let found = [];
    // What the browser complained about since the last check.
    const clean = () => u.errors.splice(0).join(" | ") || true;
    const shown = (selector) => u.page.waitForSelector(selector, {state: "visible"});

    await check("E01", "admin logs in", async () => {
        u = await open("admin");
        await shown(".o_main_navbar");
        await u.settle();
        return clean();
    });
    if (!u) {
        await quit();
        return done();
    }
    await check("E02", "the app is there", async () => {
        found = await apps(await new Session().login("admin"));
        return found.length > 0 || "no menu at the top is from one of our modules";
    });
    for (const app of found) {
        await check("E03", `${app.name} opens from its icon`, async () => {
            await u.page.click(".o_navbar_apps_menu button");
            await u.page.click(`.o_app[data-menu-xmlid="${app.xmlid}"]`);
            await shown(".o_action_manager .o_view_controller");
            await u.settle();
            return clean();
        });
        await check("E04", `${app.name}: a new record opens`, async () => {
            await u.page.click(".o_control_panel .o_list_button_add, .o_control_panel .o-kanban-button-new");
            await shown(".o_action_manager .o_form_view");
            await u.settle();
            return clean();
        });
        for (const screen of app.screens) {
            await check("E05", `${app.name}: ${screen.name}`, async () => {
                await u.go(`odoo/action-${screen.actionID}`);
                await shown(".o_action_manager .o_view_controller");
                return clean();
            });
        }
    }
    if (found.some((app) => app.xmlid === "pan_marketing_automation.menu_root")) {
        await campaign();
        await audience();
    }
    await quit();
    done();
})().catch(async (error) => {
    console.log(`FAIL ${error.message}`);
    process.exitCode = 1;
    await quit();
});
