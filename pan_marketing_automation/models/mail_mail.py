# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models

from .automation_record_step_mail import PanSending


class MailMail(models.Model):
    _inherit = "mail.mail"

    pan_record_step_id = fields.Many2one(
        "automation.record.step",
        string="Campaign Activity",
        ondelete="set null",
        index="btree_not_null",
        readonly=True,
    )

    def process_email_queue(self, email_ids=(), batch_size=1000):
        """The campaign that is sending a mail does so itself: two senders are two mails."""
        filters = [
            *self.env.context.get("filters", []),
            "|",
            ("pan_record_step_id", "=", False),
            ("pan_record_step_id.state", "!=", "running"),
        ]
        queue = self.with_context(filters=filters)
        return super(MailMail, queue).process_email_queue(
            email_ids=email_ids, batch_size=batch_size
        )

    def _postprocess_sent_message(
        self, success_pids, success_emails, failure_reason=False, failure_type=None
    ):
        """A mail that failed and was sent again from Odoo's Emails is done: a retry in
        the campaign would send it twice."""
        steps = self.sudo().pan_record_step_id
        result = super()._postprocess_sent_message(
            success_pids,
            success_emails,
            failure_reason=failure_reason,
            failure_type=failure_type,
        )
        if not failure_type:
            failed = steps.filtered(lambda step: step.state in ("error", "cancel"))
            failed._pan_finish()._trigger_activities()
        return result

    def _prepare_outgoing_list(self, mail_server=False, doc_to_followers=None):
        """The last step before the mail server is called. Odoo has marked the mail as
        failed by now; committing that is what makes a crash leave a trace."""
        campaign = self.sudo().pan_record_step_id.configuration_id
        self = self.with_context(**campaign._pan_website_context())
        emails = super()._prepare_outgoing_list(
            mail_server=mail_server, doc_to_followers=doc_to_followers
        )
        if isinstance(self.env.context.get("pan_sending"), PanSending):
            Step = self.env["automation.record.step"]
            self.failure_reason = Step._pan_cut_off_text()
            Step._pan_checkpoint()
        return emails
