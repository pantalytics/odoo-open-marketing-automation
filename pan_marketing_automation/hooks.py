# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, fields

INTAKE = "automation_oca.cron_configuration_run"
TRIGGERS = {"mail_confirm": "mail_click", "mail_not_confirm": "mail_not_clicked"}


def post_init_hook(env):
    """New records get in within the hour; the OCA looks four times a day."""
    env.ref(INTAKE).write({"interval_number": 30, "interval_type": "minutes"})


def uninstall_hook(env):
    """Leave Email Marketing with mails it does not send, and the OCA's module as it was."""
    campaigns = (
        env["automation.configuration"].with_context(active_test=False).search([])
    )
    campaigns.filtered(lambda c: c.state in ("periodic", "ondemand")).state = "done"
    # By OCA's job these would run after all.
    env["automation.record.step"].search(
        [("state", "in", ("scheduled", "running"))]
    )._pan_cancel(False)
    # The OCA's module does not know these triggers.
    for ours, theirs in TRIGGERS.items():
        env["automation.configuration.step"].with_context(active_test=False).search(
            [("trigger_type", "=", ours)]
        ).trigger_type = theirs
        env.flush_all()
        env.cr.execute(
            "UPDATE automation_record_step SET trigger_type = %s WHERE trigger_type = %s",
            (theirs, ours),
        )
    env["mail.mail"].search(
        [("pan_record_step_id", "!=", False), ("state", "=", "outgoing")]
    ).write({"state": "cancel"})

    mailings = (
        env["mailing.mailing"]
        .with_context(active_test=False)
        .search([("pan_configuration_id", "!=", False)])
    )
    env.flush_all()
    if mailings:
        # Sent, to nobody. By SQL: the model refuses it for as long as the module is here.
        env.cr.execute(
            """UPDATE mailing_mailing
                  SET state = 'done', kpi_mail_required = FALSE, mailing_domain = %s,
                      sent_date = COALESCE(sent_date, %s)
                WHERE id IN %s""",
            ("[(0, '=', 1)]", fields.Datetime.now(), tuple(mailings.ids)),
        )
        env.invalidate_all()

    env.ref(
        "mass_mailing.mailing_mailing_action_mail"
    ).domain = "[('mailing_type', '=', 'mail')]"
    env.ref("automation_oca.automation_root_menu").active = True
    env.cr.execute(
        "ALTER TABLE mailing_subscription ALTER COLUMN create_date DROP DEFAULT"
    )
    env.ref(INTAKE).write({"interval_number": 6, "interval_type": "hours"})
    env.ref("mass_mailing.group_mass_mailing_user").implied_ids = [
        Command.unlink(env.ref("automation_oca.group_automation_manager").id)
    ]
