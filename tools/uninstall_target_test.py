"""Uninstall the app of a campaign's target for real: CRM, for a campaign on leads.

ci_test.sh gives this to `odoo shell` three times, in a database with the modules: it
installs CRM; it runs a campaign on leads and uninstalls CRM; it opens the campaign and
installs CRM again.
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
MAIL = '<p>Hello</p><a href="/unsubscribe_from_list">Unsubscribe</a>'
Campaign = env["automation.configuration"]
Step = env["automation.record.step"]
crm = env["ir.module.module"].search([("name", "=", "crm")])


def run_and_uninstall():
    leads = env["crm.lead"].create(
        [{"name": REF, "email_from": f"{n}@test.example.com"} for n in "abc"]
    )
    campaign = Campaign.create(
        {
            "name": REF,
            "model_id": env["ir.model"]._get("crm.lead").id,
            "editable_domain": f"[('name', '=', '{REF}')]",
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
    crm.button_immediate_uninstall()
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
    env.cr.commit()
    crm.button_immediate_install()
    env.cr.execute("SELECT state FROM ir_module_module WHERE name = 'crm'")
    [(state,)] = env.cr.fetchall()
    env.cr.execute("SELECT COUNT(*) FROM crm_lead WHERE name = %s", [REF])
    [(leads,)] = env.cr.fetchall()
    if state != "installed" or leads:
        sys.exit(f"FAILED: CRM is {state}, {leads} leads came back")
    print("TARGET OK")


campaign = Campaign.search([("name", "=", REF)])
if campaign:
    open_and_install()
elif crm.state == "installed":
    run_and_uninstall()
else:
    crm.button_immediate_install()
