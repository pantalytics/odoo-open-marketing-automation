# Copyright 2024 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class MailActivity(models.Model):
    _inherit = "mail.activity"

    automation_record_step_id = fields.Many2one("automation.record.step")

    def _action_done(self, *args, **kwargs):
        for step in self.automation_record_step_id.sudo():
            step._set_activity_done()
        return super(
            MailActivity,
            self.with_context(
                automation_done=True,
            ),
        )._action_done(*args, **kwargs)

    def unlink(self):
        # The activities already done are archived, they cannot be cancelled anymore
        steps = self.filtered("active").automation_record_step_id
        if steps and not self.env.context.get("automation_done"):
            steps.sudo()._set_activity_cancel()
        return super().unlink()
