# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class MailingTrace(models.Model):
    """The trace is what happened. It tells the participant's activity."""

    _inherit = "mailing.trace"

    pan_record_step_id = fields.Many2one(
        "automation.record.step",
        string="Campaign Activity",
        ondelete="set null",
        index="btree_not_null",
        readonly=True,
    )

    def set_sent(self, domain=None):
        traces = super().set_sent(domain=domain)
        # A mail that failed and was sent again from the list of emails.
        failed = traces.pan_record_step_id.sudo().filtered(
            lambda step: step.state == "error"
        )
        failed._pan_finish()._trigger_activities()
        return traces

    def set_opened(self, domain=None):
        traces = super().set_opened(domain=domain)
        traces.pan_record_step_id.sudo()._set_mail_open()
        return traces

    def set_clicked(self, domain=None):
        traces = super().set_clicked(domain=domain)
        traces.pan_record_step_id.sudo()._set_mail_clicked()
        return traces

    def set_replied(self, domain=None):
        traces = super().set_replied(domain=domain)
        traces.pan_record_step_id.sudo()._set_mail_reply()
        return traces

    def set_bounced(self, domain=None, bounce_message=False):
        traces = super().set_bounced(domain=domain, bounce_message=bounce_message)
        traces.pan_record_step_id.sudo()._set_mail_bounced()
        return traces
