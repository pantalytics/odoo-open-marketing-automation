// Copyright 2026 Pantalytics
// License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
// A marketer's day with pan_marketing_automation: a user of Email Marketing who may change
// contacts, no administrator, without developer mode. Makes its own records, all named after RUN, and archives them at the end.
//   BIG: how many participants the check of a large campaign takes, 10,000 when not given.
const {RUN, Session, check, open} = require("./lib.cjs");
const smtp = require("./smtp.cjs");

const PASSWORD = `e2e-${RUN}`;
const LOGIN = `marketer-${RUN}`;
const CAMPAIGN = "automation.configuration";
const STEP = "automation.configuration.step";
const PARTICIPANT = "automation.record";

module.exports = async function campaign() {
    const admin = await new Session().login("admin");
    const job = async (name) =>
        admin.call("ir.cron", "method_direct_trigger", [[await admin.ref(`automation_oca.${name}`)]]);
    const intake = () => job("cron_configuration_run");
    const work = () => job("cron_step_execute");
    const model = async (name) =>
        (await admin.call("ir.model", "search", [[["model", "=", name]]]))[0];
    const byName = (name) => admin.call(CAMPAIGN, "search", [[["name", "=", name]]]);
    const steps = (id) =>
        admin.call(STEP, "search_read", [
            [["configuration_id", "=", id]],
            ["name", "parent_id", "trigger_type", "trigger_interval", "trigger_interval_type"],
        ]);

    await admin.create("res.users", {
        name: "Mia Marketer",
        login: LOGIN,
        password: PASSWORD,
        email: "mia@test.example.com",
        group_ids: [
            [4, await admin.ref("base.group_user")],
            [4, await admin.ref("mass_mailing.group_mass_mailing_user")],
            [4, await admin.ref("base.group_partner_manager")],
        ],
    });
    const tag = await admin.create("res.partner.category", {name: `Customers ${RUN}`});
    const contacts = [];
    for (const name of ["Anna", "Bram", "Chris"]) {
        contacts.push(
            await admin.create("res.partner", {
                name: `${name} ${RUN}`,
                email: `${name.toLowerCase()}@test.example.com`,
                category_id: [[4, tag]],
            })
        );
    }
    const mailbox = await smtp();
    const mailServer = await admin.create("ir.mail_server", mailbox.vals);
    const before = await admin.call(CAMPAIGN, "search", [[]]);

    const u = await open(LOGIN, {password: PASSWORD});
    const {page} = u;
    const clean = () => u.errors.splice(0).join(" | ") || true;
    const shown = (selector, options) => page.waitForSelector(selector, {state: "visible", ...options});
    const modal = page.locator(".modal:not(.o_inactive_modal)");
    const row = (name) =>
        page.locator(".o_pan_flow_row").filter({has: page.locator(`.o_pan_flow_name:text-is("${name}")`)});
    const field = (name, scope = page) => scope.locator(`.o_field_widget[name="${name}"]`);
    const choose = async (name, text, scope = page) => {
        await field(name, scope).locator("input").first().fill(text);
        await page.locator(`.o-autocomplete--dropdown-item:has-text("${text}")`).first().click();
    };
    const select = async (name, text, scope) => {
        await field(name, scope).locator("input, .o_select_menu_toggler").first().click();
        await page.locator(".o_select_menu_item", {hasText: new RegExp(`^${text}$`)}).click();
    };
    const save = async () => {
        await modal.locator(".o_form_button_save").click();
        await modal.waitFor({state: "detached"});
        await u.settle();
    };
    const openCampaign = async (id) => {
        await u.go(`odoo/marketing-campaigns/${id}`);
        await shown(".o_pan_flow");
    };
    let id = null;

    // ---------------------------------------------------------- building

    await check("E10", "a starter campaign, chosen with a double click, is made once", async () => {
        await u.go("odoo/marketing-campaigns");
        await page.click(".o_pan_templates");
        await shown(".modal [data-starter]");
        await page.locator(".modal [data-starter=welcome]").dblclick();
        await shown(".o_pan_flow_row");
        await u.settle();
        const made = await admin.call(CAMPAIGN, "search_read", [
            [["id", "not in", before]],
            ["state", "record_count"],
        ]);
        if (made.length !== 1 || made[0].state !== "draft" || made[0].record_count) {
            return JSON.stringify(made);
        }
        // The mail, the reminder, and what takes a bounced address off the list.
        const rows = await page.locator(".o_pan_flow_row").count();
        return rows === 3 ? clean() : `${rows} activities`;
    });
    const name = `Hand made ${RUN}`;
    await check("E11", "Add Activity on an empty form asks for what is missing", async () => {
        await u.go("odoo/marketing-campaigns/new");
        await page.click(".o_pan_flow_add");
        await shown(".o_notification");
        if (await modal.count()) {
            return "a dialog on a campaign that is not there";
        }
        return u.errors.splice(0).join(" | ") || true;
    });
    await check("E12", "by hand: name, target, and a mail to create", async () => {
        await field("name").locator("input, textarea").fill(name);
        await field("model_id").locator("input").fill("Contact");
        await page.locator(".o-autocomplete--dropdown-item", {hasText: /^Contact$/}).click();
        await shown(".o_field_widget[name=editable_domain]");
        await page.click(".o_pan_flow_add");
        await modal.waitFor();
        await field("name", modal).locator("input").fill("Invitation");
        const [contacts] = await admin.call("ir.model", "search", [[["model", "=", "res.partner"]]]);
        const body = "<div><p>Our own template</p></div>";
        await admin.create("mailing.mailing", {
            subject: `Favorite ${RUN}`,
            mailing_model_id: contacts,
            body_arch: body,
            body_html: body,
            favorite: true,
        });
        await modal.locator("button[name=action_pan_edit_mailing]:visible").click();
        await shown(".o_field_widget[name=subject]");
        await u.settle(1500);
        [id] = await byName(name);
        // Only the three of this run get in.
        await admin.call(CAMPAIGN, "write", [[id], {editable_domain: `[('category_id', 'in', [${tag}])]`}]);
        return clean();
    });
    await check("E13", "the mail is made in Odoo's own editor, and Send is not there", async () => {
        await field("subject").locator("input, textarea").first().fill("Come and see");
        // A mail that was made a template in Email Marketing, for the same target.
        await page.locator(".o_mail_template_preview", {hasText: `Favorite ${RUN}`}).waitFor({timeout: 20000});
        const themes = page.locator(".o_mail_theme_selector [role=menuitem]");
        await themes.first().waitFor({timeout: 20000});
        const offered = await themes.count();
        await themes.filter({hasText: "Welcome Message"}).click();
        await shown(".o-snippets-menu", {timeout: 20000});
        const mobile = await page.locator("button[data-action=mobile]").count();
        const send = await page.locator("button[name=action_launch]:visible").count();
        if (offered < 3 || !mobile || send) {
            return `templates ${offered}, mobile preview ${mobile}, Send ${send}`;
        }
        return clean();
    });
    await check("E14", "back to the campaign through the breadcrumb, with the mail in it", async () => {
        await page.locator(".o_control_panel .breadcrumb a", {hasText: name}).click();
        await shown(".o_pan_flow_row");
        await u.settle();
        const detail = await row("Invitation").innerText();
        if (await page.locator(".o_pan_flow_add.btn-primary").count()) {
            return "Add Activity is still the main button";
        }
        return (detail.includes("Come and see") && detail.includes("Edit Content")) || detail;
    });
    await check("E15", "a reminder when not opened, a to-do when clicked, where they belong", async () => {
        const next = async (trigger) => {
            await row("Invitation").locator(".o_pan_flow_next").click();
            await page.click(`[data-trigger=${trigger}]`);
            await modal.waitFor();
        };
        await next("mail_not_open");
        await field("name", modal).locator("input").fill("Reminder");
        await save();
        await next("mail_click");
        await field("name", modal).locator("input").fill("Call");
        await select("step_type", "Create Activity", modal);
        await choose("activity_type_id", "To-Do", modal);
        await save();
        await row("Invitation").locator(".o_pan_flow_next").click();
        await page.click("[data-trigger=after_step]");
        await modal.waitFor();
        const delay = await field("pan_delay", modal).locator("input").inputValue();
        const unit = await field("trigger_interval_type", modal).locator("input").inputValue();
        await page.keyboard.press("Escape");
        await modal.waitFor({state: "detached"});
        if (`${delay} ${unit}` !== "1 Days") {
            return `after a mail: ${delay} ${unit}`;
        }
        const made = await steps(id);
        const words = made
            .map((s) => [s.name, s.parent_id?.[1] || "", s.trigger_type, s.trigger_interval].join())
            .sort()
            .join(" ");
        const expected =
            "Call,Invitation,mail_click,0 Invitation,,start,0 Reminder,Invitation,mail_not_open,3";
        if (words !== expected) {
            return words;
        }
        const text = await row("Reminder").innerText();
        return (text.includes("Not opened") && text.includes("After 3 days") && clean()) || text;
    });
    await check("E16", "Start says which activity has no mail", async () => {
        await page.click("button[name=action_pan_start]");
        const text = await shown(".modal .modal-body, .o_notification").then((el) => el.innerText());
        await page.keyboard.press("Escape");
        await modal.waitFor({state: "detached"});
        u.errors.splice(0);
        return (text.includes("Reminder") && (await admin.get(CAMPAIGN, id, "state")) === "draft") || text;
    });
    await check("E17", "delete an activity: asked first, with how many go along", async () => {
        await row("Invitation").locator(".o_pan_flow_delete").click();
        const text = await modal.innerText();
        await modal.locator("button:has-text('Cancel')").click();
        if (!text.includes("(2)") || (await steps(id)).length !== 3) {
            return text;
        }
        await row("Reminder").locator(".o_pan_flow_delete").click();
        await modal.locator("button.btn-danger").dblclick();
        await modal.waitFor({state: "detached"});
        await u.settle();
        return ((await steps(id)).length === 2 && clean()) || "not deleted";
    });
    await check("E18", "back from a half filled activity: kept, as Odoo does, and marked as not complete", async () => {
        await u.go("odoo/marketing-campaigns");
        await page.locator(".o_kanban_record", {hasText: name}).click();
        await shown(".o_pan_flow_add");
        await page.click(".o_pan_flow_add");
        await modal.waitFor();
        await field("name", modal).locator("input").fill("Half");
        await page.goBack();
        await u.settle();
        await openCampaign(id);
        const kept = (await steps(id)).filter((s) => s.name === "Half");
        const problem = await row("Half").locator(".o_pan_flow_problem").count();
        await admin.call(STEP, "unlink", [kept.map((s) => s.id)]);
        await openCampaign(id);
        return (kept.length === 1 && problem === 1 && clean()) || `${kept.length} kept, ${problem} marked`;
    });
    await check("E19", "with the keyboard: open an activity, close it, add a next one", async () => {
        await row("Call").locator(".o_pan_flow_name").focus();
        await page.keyboard.press("Enter");
        await modal.waitFor();
        await page.keyboard.press("Escape");
        await modal.waitFor({state: "detached"});
        await row("Call").locator(".o_pan_flow_next").focus();
        await page.keyboard.press("Enter");
        await shown("[data-trigger=activity_done]");
        await page.keyboard.press("ArrowDown");
        await page.keyboard.press("Enter");
        await modal.waitFor();
        await page.keyboard.press("Escape");
        await modal.waitFor({state: "detached"});
        return clean();
    });

    // ---------------------------------------------------------- testing

    await check("E20", "a test: a record, then activity by activity", async () => {
        await page.click("button[name=action_pan_test]");
        await modal.waitFor();
        await modal.locator("button[name=test_record]").dblclick();
        await shown(".o_pan_flow_run");
        await u.settle();
        const tests = await admin.count(PARTICIPANT, [["configuration_id", "=", id], ["is_test", "=", true]]);
        if (tests !== 1) {
            return `${tests} tests`;
        }
        await page.locator(".o_pan_flow_run").first().dblclick();
        await shown(".o_pan_flow_row[data-state=done]");
        await u.settle();
        const count = await admin.get(CAMPAIGN, id, "record_count");
        const to = mailbox.mails.splice(0).flatMap((mail) => mail.to).join();
        return (count === 0 && to === "mia@test.example.com" && clean()) || `${count} got in, mail to ${to}`;
    });
    await check("E21", "a test asks before it works on the real record", async () => {
        const reader = await admin.create("mailing.contact", {
            name: `Reader ${RUN}`,
            email: "reader@test.example.com",
        });
        const real = await admin.create(CAMPAIGN, {
            name: `Real ${RUN}`,
            model_id: await model("mailing.contact"),
            pan_all_contacts: true,
            editable_domain: `[('id', '=', ${reader})]`,
        });
        await admin.create(STEP, {
            name: "Tag",
            configuration_id: real,
            step_type: "tag",
            trigger_type: "start",
            trigger_interval: 0,
            pan_tag_ref: `res.partner.category,${tag}`,
        });
        await openCampaign(real);
        await page.click("button[name=action_pan_test]");
        await modal.waitFor();
        await modal.locator("button[name=test_record]").click();
        await page.locator(".o_pan_flow_run").click();
        const text = await modal.innerText();
        await modal.locator("button:has-text('Cancel')").click();
        const tags = () => admin.get("mailing.contact", reader, "tag_ids");
        if (!text.includes("real record") || (await tags()).length) {
            return text;
        }
        await page.locator(".o_pan_flow_run").click();
        await modal.locator("button.btn-primary").click();
        await shown(".o_pan_flow_row[data-state=done]");
        return ((await tags()).length === 1 && clean()) || "no tag";
    });

    // ---------------------------------------------------------- running

    await check("E22", "Start says how many get in; two tabs and double clicks start it once", async () => {
        const other = await u.context.newPage();
        for (const tab of [page, other]) {
            await tab.goto(page.url().replace(/\/odoo.*/, `/odoo/marketing-campaigns/${id}`));
            await tab.click("button[name=action_pan_start]");
            await tab.waitForSelector(".modal button[name=action_start]");
        }
        const text = `${await field("audience", modal).innerText()} ${await field("now", modal).innerText()}`;
        await page.locator(".modal button[name=action_start]").dblclick();
        await other.locator(".modal button[name=action_start]").dblclick();
        await shown("button[name=done_automation]");
        await u.settle();
        await other.close();
        await intake();
        await intake();
        await work();
        const count = await admin.get(CAMPAIGN, id, "record_count");
        return (text === "3 Invitation: 3" && count === 3 && clean()) || `said ${text}, ${count} got in`;
    });
    await check("E23", "a figure opens the list behind it, with as many lines; Delete says what was done", async () => {
        await openCampaign(id);
        const figure = row("Invitation").locator("[data-result=sent]");
        const said = parseInt(await figure.innerText(), 10);
        await figure.click();
        await shown(".o_list_view");
        await u.settle();
        const lines = await page.locator(".o_data_row").count();
        await page.goBack();
        await shown(".o_pan_flow");
        await row("Invitation").locator(".o_pan_flow_delete").click();
        const text = await modal.innerText();
        await modal.locator("button:has-text('Cancel')").click();
        await modal.waitFor({state: "detached"});
        if (!text.includes("Already done: 3")) {
            return text;
        }
        return (said === 3 && lines === 3 && clean()) || `said ${said}, ${lines} lines`;
    });
    await check("E28", "a click in the mail counts, and starts what comes after it", async () => {
        const mail = mailbox.mails.find((one) => one.to.join().includes("anna@"));
        const link = mail?.text.match(/https?:\/\/[^"\s]*(\/r\/\w+\/m\/\d+)/)?.[1];
        if (mailbox.mails.length !== 3 || !link) {
            return `${mailbox.mails.length} mails, link ${link}`;
        }
        await new Session().fetch(link);
        await work();
        await openCampaign(id);
        const clicked = await row("Invitation").locator("[data-result=clicked]").innerText();
        const called = await admin.count("mail.activity", [
            ["res_model", "=", "res.partner"],
            ["res_id", "in", contacts],
        ]);
        await page.locator("button[name=action_pan_view_clicks]").click();
        await shown(".o_group_header, .o_data_row");
        return (clicked.startsWith("1") && called === 1 && clean()) || `${clicked}, ${called} to-dos`;
    });
    await check("E32", "the graph agrees with the figures; Filter says who fits, and the number opens them", async () => {
        await openCampaign(id);
        const card = row("Invitation");
        await card.locator("canvas").waitFor();
        const success = await card.locator("[data-line=success] b").innerText();
        const sent = parseInt(await card.locator("[data-result=sent]").innerText(), 10);
        const rows = await page.locator(".o_pan_flow_row").evaluateAll((all) => all.map((one) => +one.dataset.id));
        const step = rows[0];
        const [had] = await admin.call(STEP, "read", [[step], ["domain"]]);
        await admin.call(STEP, "write", [[step], {domain: `[("name", "ilike", "Anna ${RUN}")]`}]);
        await openCampaign(id);
        await page.locator(".o_pan_flow_filter").first().click();
        await shown(".o_pan_flow_matching");
        const words = await page.locator(".o_pan_flow_conditions").first().innerText();
        await page.locator(".o_pan_flow_matching").first().click();
        await shown(".o_list_view");
        await u.settle();
        const lines = await page.locator(".o_data_row").count();
        await admin.call(STEP, "write", [[step], {domain: had.domain}]);
        const said = `graph ${success}, sent ${sent}; ${words}; ${lines} lines`;
        const good = +success === sent && words.includes(`Name contains Anna ${RUN}`) && /\b1 record/.test(words) && lines === 1;
        return (good && clean()) || said;
    });
    await check("E33", "the campaigns are in columns New, Running, Stopped; without campaigns the starters show", async () => {
        await u.go("odoo/marketing-campaigns");
        const columns = await page.locator(".o_kanban_group .o_column_title").allInnerTexts();
        const names = columns.map((name) => name.split(/[\n(]/)[0].trim()).join();
        await page.locator(".o_searchview_input").pressSequentially(`Nothing ${RUN}`);
        await page.keyboard.press("Enter");
        await page.locator(".o_pan_starter").first().click({trial: true});
        const empty = await page.locator(".o_kanban_group").count();
        return (names === "New,Running,Stopped" && empty === 3 && clean()) || `${columns}, ${empty} when empty`;
    });
    await check("E34", "the reports open with their chart; Templates lists the mails, not to be made, archived or sent there", async () => {
        const wrong = [];
        for (const name of ["automation_record_action", "automation_record_step_action", "link_tracker_click_action"]) {
            await u.go(`odoo/action-pan_marketing_automation.${name}`);
            await shown(".o_graph_renderer canvas");
            (await page.locator(".o_switch_view.o_list").count()) || wrong.push(`${name} has no list`);
        }
        await openCampaign(id);
        await page.locator("button[name=action_pan_view_templates]").click();
        await shown(".o_list_view .o_data_row");
        (await page.locator(".o_list_button_add").isVisible()) && wrong.push("New");
        await u.settle();
        await page.locator(".o_data_row .o_list_record_selector input").first().click();
        await shown(".o_selection_box");
        // Only who may export has something to choose here.
        (await page.locator(".o_cp_action_menus .dropdown-toggle").count()) && wrong.push("Actions");
        await openCampaign(id);
        await page.locator("button[name=action_pan_view_templates]").click();
        await page.locator(".o_data_row .o_data_cell[name=subject]").first().click();
        await shown(".o_form_view .o_field_widget[name=subject]");
        for (const name of ["action_launch", "action_schedule"]) {
            (await page.locator(`button[name=${name}]`).isVisible()) && wrong.push(name);
        }
        (await page.locator(".o_form_button_create").isVisible()) && wrong.push("New on the mail");
        return wrong.join() || clean();
    });
    await check("E24", "a participant is found by name, with what it had and when", async () => {
        await openCampaign(id);
        await page.locator("button[name=action_pan_view_participants]").first().click();
        await shown(".o_list_view");
        await page.locator(".o_searchview_input").pressSequentially(`Anna ${RUN}`);
        await shown(".o_searchview_autocomplete .o-dropdown-item, .o_searchview_autocomplete li");
        await page.keyboard.press("Enter");
        await u.settle();
        if ((await page.locator(".o_data_row").count()) !== 1) {
            return `not found: ${await page.locator(".o_control_panel, .o_content").allInnerTexts()}`;
        }
        await page.locator(".o_data_row .o_data_cell").first().click();
        await shown(".o_pan_flow_row");
        const text = await page.locator(".o_pan_flow").innerText();
        return (text.includes("Invitation") && text.includes("Done") && clean()) || text;
    });
    await check("E25", "after a stop, Start says how many are overdue", async () => {
        const later = await admin.create(STEP, {
            name: "Later",
            configuration_id: id,
            parent_id: (await steps(id)).find((s) => s.name === "Invitation").id,
            step_type: "activity",
            activity_type_id: await admin.ref("mail.mail_activity_data_todo"),
            trigger_type: "after_step",
            trigger_interval: 1,
        });
        await openCampaign(id);
        await page.click(".alert button[name=action_pan_update]");
        await modal.waitFor();
        const outdated = await field("outdated_count", modal).innerText();
        await modal.locator("button[name=action_start]:visible").click();
        await modal.waitFor({state: "detached"});
        await u.settle();
        await page.click("button[name=done_automation]");
        await shown("button[name=action_pan_start]");
        const waiting = await admin.call("automation.record.step", "search", [
            [["configuration_step_id", "=", later], ["state", "=", "scheduled"]],
        ]);
        await admin.call("automation.record.step", "write", [waiting, {scheduled_date: "2026-01-01 00:00:00"}]);
        await page.click("button[name=action_pan_start]");
        await modal.waitFor();
        const text = await field("overdue_count", modal).innerText();
        await page.keyboard.press("Escape");
        await modal.waitFor({state: "detached"});
        return (waiting.length === 3 && outdated === "3" && text.trim() === "3" && clean()) || `${waiting.length}, said ${text}`;
    });

    const texts = await admin.count("ir.module.module", [
        ["name", "=", "pan_marketing_automation_sms"],
        ["state", "=", "installed"],
    ]);
    texts && await check("E29", "a text message: written in its own form, without Send", async () => {
        const made = await admin.create(CAMPAIGN, {
            name: `Texts ${RUN}`,
            model_id: await model("res.partner"),
        });
        await openCampaign(made);
        await page.click(".o_pan_flow_add");
        await modal.waitFor();
        await field("name", modal).locator("input").fill("Text");
        await select("step_type", "SMS", modal);
        await modal.locator("button[name=action_pan_edit_mailing]:visible").click();
        await shown(".o_field_widget[name=body_plaintext]");
        await field("sms_subject").locator("input, textarea").first().fill("Hello");
        await field("body_plaintext").locator("textarea").fill("See you soon");
        const send = await page
            .locator("button[name=action_put_in_queue]:visible, button[name=action_send_mail]:visible, button[name=action_launch]:visible, button[name=action_schedule]:visible, [name=mailing_model_id_container]:visible, .nav-link[name=ab_testing]:visible")
            .count();
        await page.locator(".o_control_panel .breadcrumb a", {hasText: `Texts ${RUN}`}).click();
        await shown(".o_pan_flow_row");
        await u.settle();
        const text = await row("Text").innerText();
        const wrong = /open|repl|mail/i.test(text) || (await row("Text").locator(".o_pan_flow_problem").count());
        return (!send && !wrong && clean()) || `${send} ${text}`;
    });

    await check("E30", "a running campaign asks before more people get in", async () => {
        const lists = [];
        for (const one of ["News", "Offers"]) {
            lists.push(
                await admin.create("mailing.list", {
                    name: `${one} ${RUN}`,
                    contact_ids: [[0, 0, {name: one, email: `${one.toLowerCase()}@test.example.com`}]],
                })
            );
        }
        const listed = await admin.create(CAMPAIGN, {
            name: `Listed ${RUN}`,
            model_id: await model("mailing.contact"),
            pan_mailing_list_ids: [[4, lists[0]]],
        });
        await admin.create(STEP, {
            name: "Tag",
            configuration_id: listed,
            step_type: "tag",
            trigger_type: "start",
            trigger_interval: 0,
            pan_tag_ref: `res.partner.category,${tag}`,
        });
        await admin.call(CAMPAIGN, "start_automation", [[listed]]);
        await openCampaign(listed);
        const now = () => admin.get(CAMPAIGN, listed, "pan_mailing_list_ids");
        const add = async (answer) => {
            await choose("pan_mailing_list_ids", `Offers ${RUN}`);
            await page.locator(".o_form_button_save").click();
            await modal.waitFor();
            const text = await modal.innerText();
            await modal.locator(answer).click();
            await modal.waitFor({state: "detached"});
            await u.settle();
            return text;
        };
        const text = await add("button:has-text('Cancel')");
        if (!text.includes("1 more") || (await now()).length !== 1) {
            return text;
        }
        await page.locator(".o_form_button_cancel").click();
        await add("button.btn-primary");
        return ((await now()).length === 2 && clean()) || "not saved";
    });

    await check("E31", "Double Opt-in: opening the link confirms nothing, the button does", async () => {
        const list = await admin.create("mailing.list", {name: `Sign up ${RUN}`});
        const starter = (await admin.call(CAMPAIGN, "pan_create_starter", ["double_opt_in"])).res_id;
        await admin.call(CAMPAIGN, "write", [[starter], {pan_mailing_list_ids: [[4, list]]}]);
        await admin.call(CAMPAIGN, "start_automation", [[starter]]);
        await admin.create("mailing.contact", {
            name: "Cato",
            email: "cato@test.example.com",
            list_ids: [[4, list]],
        });
        await intake();
        await work();
        const mail = mailbox.mails.find((one) => one.to.join().includes("cato@"));
        const link = mail?.text.match(/\/campaign\/confirm\/\d+\/\w+/)?.[0];
        if (!link) {
            return "no confirm link in the mail";
        }
        const confirmed = () =>
            admin.count("automation.record.step", [
                ["configuration_id", "=", starter],
                ["pan_confirmed_on", "!=", false],
            ]);
        const visitor = await open(null);
        await visitor.page.goto(page.url().replace(/\/odoo.*/, link));
        const button = visitor.page.locator("button:text-is('Confirm')");
        await button.waitFor();
        const opened = await confirmed();
        await button.click();
        await visitor.page.waitForSelector("h1:has-text('is confirmed')");
        const errors = visitor.errors.join(" | ");
        await visitor.close();
        await work();
        const listed = await admin.count("mailing.contact", [
            ["email", "=", "cato@test.example.com"],
            ["list_ids.name", "=", "Confirmed"],
        ]);
        await admin.call(CAMPAIGN, "done_automation", [[starter]]);
        return errors || (opened === 0 && (await confirmed()) === 1 && listed === 1) || `${opened}, listed ${listed}`;
    });

    // ---------------------------------------------------------- a phone, and large numbers

    await check("E26", "on a phone nothing sticks out, an activity can be added, and Stop is on the screen", async () => {
        const phone = await open(LOGIN, {password: PASSWORD, phone: true});
        const wide = [];
        const measure = async (what) => {
            await phone.settle();
            const over = await phone.page.evaluate(
                () => [...document.querySelectorAll(".modal, .o_content, body")]
                    .some((el) => el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== "hidden")
            );
            over && wide.push(what);
        };
        await phone.go("odoo/marketing-campaigns");
        await measure("campaigns");
        await phone.go(`odoo/marketing-campaigns/${id}`);
        await measure("campaign");
        await phone.page.click(".o_pan_flow_add");
        await phone.page.waitForSelector(".modal .o_form_view");
        await measure("activity");
        const participant = await admin.call(PARTICIPANT, "search", [[["configuration_id", "=", id]]]);
        await phone.go(`odoo/marketing-campaigns/${id}/automation.record/${participant[0]}`);
        await measure("participant");
        const [running] = await admin.call(CAMPAIGN, "search", [
            [["state", "=", "periodic"], ["id", "not in", before]],
        ]);
        await phone.go(`odoo/marketing-campaigns/${running}`);
        if (!(await phone.page.locator("button[name=done_automation]").isVisible())) {
            wide.push("no Stop");
        }
        const errors = phone.errors.join(" | ");
        await phone.close();
        return errors || wide.join(", ") || true;
    });
    const BIG = parseInt(process.env.BIG || "10000", 10);
    await check("E27", `a campaign of ${BIG} participants and 6 activities opens within 5 seconds`, async () => {
        const many = await admin.create("mailing.list", {name: `Many ${RUN}`});
        for (let at = 0; at < BIG; at += 1000) {
            const batch = Array.from({length: Math.min(1000, BIG - at)}, (_, i) => ({
                name: `Many ${at + i}`,
                email: `many${at + i}@test.example.com`,
                list_ids: [[4, many]],
            }));
            await admin.call("mailing.contact", "create", [batch]);
        }
        const big = await admin.create(CAMPAIGN, {
            name: `Big ${RUN}`,
            model_id: await model("mailing.contact"),
            pan_mailing_list_ids: [[4, many]],
        });
        let parent = false;
        for (let i = 1; i <= 6; i++) {
            parent = await admin.create(STEP, {
                name: `Activity ${i}`,
                configuration_id: big,
                parent_id: parent,
                step_type: "tag",
                trigger_type: parent ? "after_step" : "start",
                trigger_interval: 0,
                pan_tag_ref: `res.partner.category,${tag}`,
            });
        }
        await admin.call(CAMPAIGN, "start_automation", [[big]]);
        const count = (domain) =>
            admin.count("automation.record.step", [["configuration_step_id.configuration_id", "=", big], ...domain]);
        // Some of them stay planned with a large number: this is about the screens.
        for (let i = 0; i < 20 && (await count([["state", "=", "done"]])) < 6 * BIG; i++) {
            await intake();
            await work();
        }
        const done = await count([["state", "=", "done"]]);
        const got = await admin.get(CAMPAIGN, big, "record_count");
        console.log(`     ${got} participants, ${done} activities done`);
        const slow = [];
        for (const [what, path, selector] of [
            ["campaign", `marketing-campaigns/${big}`, ".o_pan_flow_row:nth-child(6)"],
            ["graphs of it", `marketing-campaigns/${big}`, ".o_pan_flow_row:nth-child(6) .o_pan_flow_graph canvas"],
            ["campaigns", "marketing-campaigns", ".o_kanban_record"],
        ]) {
            const start = Date.now();
            await page.goto(page.url().replace(/\/odoo.*/, `/odoo/${path}`));
            await shown(selector, {timeout: 60000});
            const ms = Date.now() - start;
            console.log(`     ${what}: ${ms} ms`);
            ms > 5000 && slow.push(`${what} ${ms} ms`);
        }
        await admin.call(CAMPAIGN, "done_automation", [[big]]);
        return slow.join() || (got === BIG && done > 0 && clean()) || `${got} got in, ${done} done`;
    });

    const made = await admin.call(CAMPAIGN, "search", [[["id", "not in", before]]]);
    await admin.call(CAMPAIGN, "write", [made, {active: false}]);
    await admin.call("ir.mail_server", "write", [[mailServer], {active: false}]);
    mailbox.close();
    await u.close();
};
