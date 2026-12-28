# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models
from odoo.fields import Domain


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

    def _pan_by_a_person(self, domain):
        """An automatic answer is nothing the recipient of a campaign's mail did. The
        other mailings are Odoo's."""
        if not self.env.context.get("pan_automatic_answer"):
            return self, domain
        others = Domain("pan_record_step_id", "=", False)
        return self.filtered_domain(others), domain and Domain(domain) & others

    def set_opened(self, domain=None):
        self, domain = self._pan_by_a_person(domain)
        traces = super().set_opened(domain=domain)
        traces.pan_record_step_id.sudo()._set_mail_open()
        return traces

    def set_clicked(self, domain=None):
        traces = super().set_clicked(domain=domain)
        traces.pan_record_step_id.sudo()._set_mail_clicked()
        return traces

    def set_replied(self, domain=None):
        self, domain = self._pan_by_a_person(domain)
        traces = super().set_replied(domain=domain)
        traces.pan_record_step_id.sudo()._set_mail_reply()
        return traces

    def set_bounced(self, domain=None, bounce_message=False):
        traces = super().set_bounced(domain=domain, bounce_message=bounce_message)
        traces.pan_record_step_id.sudo()._set_mail_bounced()
        return traces
