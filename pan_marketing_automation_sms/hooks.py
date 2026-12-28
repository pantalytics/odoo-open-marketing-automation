# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json

from odoo.tools import SQL

# What stays when this module goes: a mailing, which tells the same things.
TRIGGERS = {
    "sms_click": "mail_click",
    "sms_not_clicked": "mail_not_clicked",
    "sms_bounce": "mail_bounce",
}


def uninstall_hook(env):
    """The campaigns stay and go on without their text messages: the activity becomes a
    mailing without a text, which the job leaves out, with who had it and its figures."""
    env["sms.sms"].sudo().search(
        [("pan_record_step_id", "!=", False), ("state", "=", "outgoing")]
    ).state = "canceled"

    Step = env["automation.configuration.step"].with_context(active_test=False)
    texts = Step.search([("step_type", "=", "sms")])
    # A text that was a mail before may still have that mail's body.
    texts.pan_mailing_id.write({"body_html": False, "body_arch": False})
    # The triggers after them follow below.
    texts.with_context(pan_type_goes=True).write(
        {"step_type": "mailing", "pan_missing_app": "SMS"}
    )
    for step in Step.search([("trigger_type", "in", list(TRIGGERS))]):
        step.with_context(pan_type_goes=True).trigger_type = TRIGGERS[step.trigger_type]

    env.flush_all()
    env.cr.execute(
        SQL(
            """UPDATE automation_record_step
                  SET step_type = CASE step_type WHEN 'sms' THEN 'mailing' ELSE step_type END,
                      trigger_type = COALESCE(%s::jsonb ->> trigger_type, trigger_type)
                WHERE step_type = 'sms' OR trigger_type IN %s""",
            json.dumps(TRIGGERS),
            tuple(TRIGGERS),
        )
    )
    env.invalidate_all()

    action = env.ref(
        "mass_mailing_sms.mailing_mailing_action_sms", raise_if_not_found=False
    )
    if action:
        action.domain = "[('mailing_type', '=', 'sms')]"
