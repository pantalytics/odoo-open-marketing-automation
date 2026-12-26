"""Uninstall the app of a campaign's target for real: CRM, for a campaign on leads.

ci_test.sh gives this to `odoo shell` five times, in a database with the modules: it
installs CRM; it runs a campaign on leads and uninstalls CRM; it opens the campaign and
installs CRM again; it runs another one and uninstalls CRM and our modules in one go; the
campaigns on leads are gone as Odoo does with mailings, and it installs them all again.
"""

import sys

from odoo.addons.base.models.ir_mail_server import IrMail_Server

env = globals()["env"]  # odoo shell's
sent = []
IrMail_Server._connect__ = lambda self, *args, **kwargs: None


def send_email(self, message, *args, **kwargs):
    sent.append(message["To"])
    return message["Message-Id"]


IrMail_Server.send_email = send_email
REF = "target test"
TOGETHER = "target test, together"
KEPT = "target test, on contacts"
MAIL = '<p>Hello</p><a href="/unsubscribe_from_list">Unsubscribe</a>'
Campaign = env["automation.configuration"]
Step = env["automation.record.step"]
crm = env["ir.module.module"].search([("name", "=", "crm")])
ours = env["ir.module.module"].search([("name", "=", "pan_marketing_automation")])


def run_and_uninstall(ref, modules):
    leads = env["crm.lead"].create(
        [{"name": ref, "email_from": f"{n}@test.example.com"} for n in "abc"]
    )
    campaign = Campaign.create(
        {
            "name": ref,
            "model_id": env["ir.model"]._get("crm.lead").id,
            "editable_domain": f"[('name', '=', '{ref}')]",
        }
    )
    for delay in (0, 1):
        step = env["automation.configuration.step"].create(
            {
                "name": f"Mail {delay}",
                "configuration_id": campaign.id,
                "trigger_type": "start",
                "trigger_interval": delay,
                "step_type": "mailing",
            }
        )
        env["mailing.mailing"].create(
            {
                "subject": "Hello",
                "body_html": MAIL,
                "body_arch": MAIL,
                "email_from": "a@test.example.com",
                "mailing_model_id": campaign.model_id.id,
                "pan_automation_step_id": step.id,
            }
        )
    campaign.start_automation()
    campaign.run_automation()
    Step._cron_automation_steps()
    if len(sent) != len(leads):
        sys.exit(f"FAILED: sent {sent}")
    env.cr.commit()
    modules.button_immediate_uninstall()
    print("uninstalled")


def open_and_install():
    env.cr.execute("SELECT to_regclass('crm_lead')")
    [(table,)] = env.cr.fetchall()
    Campaign.cron_automation()
    Step._cron_automation_steps()
    env["mail.mail"].process_email_queue()
    admin = campaign.with_user(env.ref("base.user_admin"))
    row = admin.web_read({"pan_flow": {}, "state": {}, "pan_target_problem": {}})[0]
    mailings = admin.automation_step_ids.pan_mailing_id
    figures = [len(mailing.mailing_trace_ids) for mailing in mailings]
    planned = Step.search_count(
        [("configuration_id", "=", campaign.id), ("state", "=", "scheduled")]
    )
    if (
        table
        or sent
        or planned
        or row["state"] != "done"
        or "not installed" not in (row["pan_target_problem"] or "")
        or len(row["pan_flow"]) != 2
        or sorted(figures) != [0, 3]
    ):
        sys.exit(f"FAILED: {table}, sent {sent}, planned {planned}, {row}, {figures}")
    install(crm)
    print("TARGET OK")


def install(modules):
    env.cr.commit()
    modules.button_immediate_install()
    env.cr.execute(
        "SELECT name FROM ir_module_module WHERE id = ANY(%s) AND state != 'installed'",
        [modules.ids],
    )
    missing = env.cr.fetchall()
    env.cr.execute("SELECT COUNT(*) FROM crm_lead WHERE name LIKE %s", [REF + "%"])
    [(leads,)] = env.cr.fetchall()
    if missing or leads:
        sys.exit(f"FAILED: not installed {missing}, {leads} leads came back")


def all_gone_and_install():
    env.cr.execute("SELECT to_regclass('crm_lead')")
    [(table,)] = env.cr.fetchall()
    Campaign.cron_automation()
    Step._cron_automation_steps()
    env["mail.mail"].process_email_queue()
    env["mailing.mailing"]._process_mass_mailing_queue()
    names = Campaign.with_context(active_test=False).search([]).mapped("name")
    if table or sent or [name for name in names if REF in name] != [KEPT]:
        sys.exit(f"FAILED: {table}, sent {sent}, campaigns {names}")
    install(crm | ours)
    print("TOGETHER OK")


campaign = Campaign.search([("name", "=", REF)])
if ours.state != "installed":
    all_gone_and_install()
elif not campaign and crm.state == "installed":
    run_and_uninstall(REF, crm)
elif crm.state == "installed":
    contacts = env["ir.model"]._get("res.partner")
    Campaign.create({"name": KEPT, "model_id": contacts.id})
    run_and_uninstall(TOGETHER, crm | ours)
elif campaign:
    open_and_install()
else:
    crm.button_immediate_install()
