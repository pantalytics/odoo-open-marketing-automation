# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models
from odoo.tools import SQL


class AutomationRecord(models.Model):
    """A participant confirms once, whichever mail has the button that was pressed."""

    _inherit = "automation.record"

    def _pan_confirming(self):
        """The activity whose mail was confirmed: the first, when there are more."""
        self.ensure_one()
        confirmed = self.automation_step_ids.filtered("pan_confirmed_on")
        return confirmed.sorted(lambda s: (s.pan_confirmed_on, s.id))[:1]

    def _pan_lock_confirming(self):
        """One click at a time. A second one that waited here fails, as this writes the
        row, and Odoo tries that request again: then it sees the first."""
        if self:
            self.env.flush_all()
            self.env.cr.execute(
                SQL(
                    "UPDATE automation_record SET write_date = write_date"
                    " WHERE id IN %s",
                    tuple(self.ids),
                )
            )


class AutomationRecordStep(models.Model):
    _inherit = "automation.record.step"

    def _pan_happened(self):
        """Confirmed is about the participant. ``confirm_elsewhere``: by another mail than
        this one, so what waits for a confirmation of this one never starts."""
        happened = super()._pan_happened()
        confirming = self.record_id._pan_confirming()
        if confirming:
            happened["confirm"] = confirming.pan_confirmed_on
            if confirming != self:
                happened["confirm_elsewhere"] = confirming.pan_confirmed_on
        return happened

    def _pan_confirm(self):
        """The button on the page of the confirm link in this activity's mail. Who gets
        there opened the mail and clicked in it, as Odoo counts a click on a link."""
        steps = self.exists()
        steps.record_id._pan_lock_confirming()
        new = steps.filtered(lambda s: "click" not in s._pan_happened())
        new.pan_trace_ids.set_opened()
        new.pan_trace_ids.set_clicked()
        cleaned_up = new.filtered(lambda s: not s.pan_trace_ids)
        cleaned_up._set_mail_open()
        cleaned_up._set_mail_clicked()
        for step in steps:
            if not step.record_id._pan_confirming():
                step.pan_confirmed_on = fields.Datetime.now()
                step._pan_on_event("confirm")
                step._pan_end_unconfirmed()

    def _pan_end_unconfirmed(self):
        """What waits elsewhere for this participant to confirm, or not to."""
        Config = self.env["automation.configuration.step"]
        for step in self.record_id.automation_step_ids - self.child_ids:
            event, waits = Config._pan_events().get(step.trigger_type, (None, False))
            if event == "confirm" and step.state == "scheduled":
                reason = "confirm_elsewhere" if waits else "confirm"
                step._reject(Config._pan_happened_text(reason))
