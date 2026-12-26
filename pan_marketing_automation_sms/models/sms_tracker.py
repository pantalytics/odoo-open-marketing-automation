# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models


class SmsTracker(models.Model):
    """What the provider answers, at once or later, goes to the trace. That tells the
    participant's activity."""

    _inherit = "sms.tracker"

    @api.model
    def _lock_records(self, records):
        """Not the mailing of a campaign: nothing is written on it, and it would keep
        another batch, and who edits the text, waiting for the provider."""
        if records._name == "mailing.mailing":
            records = records.filtered(lambda m: not m.pan_configuration_id)
        return super()._lock_records(records)

    def _update_sms_traces(
        self, trace_status, failure_type=False, failure_reason=False
    ):
        traces = super()._update_sms_traces(
            trace_status, failure_type=failure_type, failure_reason=failure_reason
        )
        if self.env.context.get("pan_sms_answer"):
            return traces  # the batch that sends it settles this itself
        steps = traces.sudo().pan_record_step_id
        if trace_status in ("bounce", "error"):
            # Later than the sending itself: sent, but it did not arrive. While the batch
            # is still busy this is only written down: that also makes two transactions
            # that miss each other's change conflict, and one of them starts again.
            steps.filtered(lambda s: s.state == "running").mail_status = "bounce"
            steps.filtered(lambda s: s.state == "done")._set_mail_bounced()
        elif trace_status in ("process", "pending", "sent"):
            # The answer was lost, and now it turns out that it went.
            failed = steps.filtered(lambda s: s.state == "error")
            failed._pan_finish()._trigger_activities()
        return traces

    def _update_sms_mailings(self, trace_status, traces):
        """A campaign's mailing is never done: the next participant gets it too."""
        return super()._update_sms_mailings(
            trace_status,
            traces.filtered(lambda t: not t.mass_mailing_id.pan_configuration_id),
        )
