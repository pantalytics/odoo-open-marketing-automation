"""Uninstall for real, which a unit test may not: planned mails and texts do not go out.

ci_test.sh gives this to `odoo shell` twice, in a database with the modules: the first
time it plans and uninstalls, the second time, in a new process, it runs Odoo's jobs and OCA's.
"""

import sys

from odoo.addons.base.models.ir_mail_server import IrMail_Server
from odoo.addons.sms.tools.sms_api import SmsApi

env = globals()["env"]  # odoo shell's
sent = []
IrMail_Server._connect__ = lambda self, *args, **kwargs: None


def send_email(self, message, *args, **kwargs):
    sent.append(message["Subject"])
    return message["Message-Id"]


IrMail_Server.send_email = send_email
SmsApi._contact_iap = lambda self, *args, **kwargs: sent.append(args) or []
REF = "uninstall test"
Step = env["automation.record.step"]
TEXTS = "pan_record_step_id" in env["sms.sms"]._fields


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
        [
            {
                "name": name,
                "email": f"{name}@test.example.com",
                "phone": f"+3247000000{i}",
                "ref": REF,
            }
            for i, name in enumerate("abc")
        ]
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
        if TEXTS:
            text = add_step(campaign, "Text", trigger_interval=1, step_type="sms")
            env["mailing.mailing"].with_context(
                **text.action_pan_edit_mailing()["context"]
            ).create({"subject": "Text", "body_plaintext": "Hello"})
        campaign.start_automation()
        campaign.run_automation()
        Step._cron_automation_steps()
        if name == "Stopped":
            campaign.done_automation()
    planned = Step.search_count([("state", "=", "scheduled")])
    kinds = 2 if TEXTS else 1
    if (len(sent), planned) != (2 * len(contacts), 2 * kinds * len(contacts)):
        sys.exit(f"FAILED: sent {sent}, planned {planned}")
    if TEXTS:  # and one that a stopped server left in the queue
        env["sms.sms"].create(
            {
                "number": contacts[0].phone,
                "body": "Hello",
                "pan_record_step_id": Step.search(
                    [("step_type", "=", "sms"), ("state", "=", "scheduled")], limit=1
                ).id,
            }
        )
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
    env["sms.sms"]._process_queue()
    env["mailing.mailing"]._process_mass_mailing_queue()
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
