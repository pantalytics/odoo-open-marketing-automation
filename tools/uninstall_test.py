"""Uninstall for real, which a unit test may not: planned mails do not go out after it.

ci_test.sh gives this to `odoo shell` twice, in a database with the modules: the first
time it plans and uninstalls, the second time, in a new process, it runs OCA's jobs.
"""

import sys

from odoo.addons.base.models.ir_mail_server import IrMail_Server

env = globals()["env"]  # odoo shell's
sent = []
IrMail_Server._connect__ = lambda self, *args, **kwargs: None


def send_email(self, message, *args, **kwargs):
    sent.append(message["Subject"])
    return message["Message-Id"]


IrMail_Server.send_email = send_email
REF = "uninstall test"
Step = env["automation.record.step"]


def add_step(campaign, name, **vals):
    return env["automation.configuration.step"].create(
        {
            "name": name,
            "configuration_id": campaign.id,
            "trigger_type": "start",
            "trigger_interval": 0,
            **vals,
        }
    )


def plan_and_uninstall():
    contacts = env["res.partner"].create(
        [{"name": n, "email": f"{n}@test.example.com", "ref": REF} for n in "abc"]
    )
    template = env["mail.template"].create(
        {
            "name": REF,
            "subject": "Template",
            "model_id": env["ir.model"]._get("res.partner").id,
            "email_to": "{{ object.email }}",
            "use_default_to": False,
            "body_html": "<p>Hello</p>",
        }
    )
    for name in ("Running", "Stopped"):
        campaign = env["automation.configuration"].create(
            {
                "name": f"{REF} {name}",
                "model_id": env["ir.model"]._get("res.partner").id,
                "editable_domain": f"[('ref', '=', '{REF}')]",
            }
        )
        first = add_step(campaign, "First", step_type="mailing")
        env["mailing.mailing"].create(
            {
                "subject": name,
                "body_html": "<p>Hello</p>",
                "body_arch": "<p>Hello</p>",
                "email_from": "a@test.example.com",
                "mailing_model_id": campaign.model_id.id,
                "pan_automation_step_id": first.id,
            }
        )
        add_step(
            campaign,
            "Template",
            trigger_interval=1,
            step_type="mail",
            mail_template_id=template.id,
        )
        campaign.start_automation()
        campaign.run_automation()
        Step._cron_automation_steps()
        if name == "Stopped":
            campaign.done_automation()
    planned = Step.search_count([("state", "=", "scheduled")])
    if (len(sent), planned) != (2 * len(contacts), 2 * len(contacts)):
        sys.exit(f"FAILED: sent {sent}, planned {planned}")
    # What waits is due the moment the modules are gone.
    env.cr.execute(
        "UPDATE automation_record_step SET scheduled_date = now() - interval '1 hour'"
        " WHERE state = 'scheduled'"
    )
    env.cr.commit()
    env["ir.module.module"].search(
        [("name", "=", "pan_marketing_automation")]
    ).button_immediate_uninstall()
    print("uninstalled")


def nothing_goes_out():
    left = env["ir.module.module"].search(
        [("name", "like", "pan_marketing"), ("state", "=", "installed")]
    )
    env["automation.configuration"].cron_automation()
    Step._cron_automation_steps()
    env["mail.mail"].process_email_queue()
    waiting = Step.search_count([("state", "=", "scheduled")])
    if left or sent or waiting:
        sys.exit(
            f"FAILED: modules {left.mapped('name')}, sent {sent}, waiting {waiting}"
        )
    # Every activity can still be opened.
    env["automation.configuration.step"].search([]).mapped("trigger_type_data")
    Step.search([]).mapped("trigger_type_data")
    print("UNINSTALL OK")


if "pan_user_id" in env["automation.configuration"]._fields:
    env["automation.configuration"].search([]).write({"state": "done"})
    plan_and_uninstall()
else:
    nothing_goes_out()
