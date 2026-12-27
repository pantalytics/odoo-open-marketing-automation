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

    def _pan_answered(self):
        """The activity whose followers start by the confirmation: the one with the button
        that was pressed. When nothing follows that one on a confirmation, the earliest
        that has such followers. What started once stays the answer: one welcome."""
        confirming = self._pan_confirming()
        waits = self.automation_step_ids.filtered(
            lambda s: s.parent_id and s._pan_waits_to_confirm()
        )
        # Run by hand before anybody confirmed: that was no answer to it.
        started = waits.filtered(
            lambda s: (
                s.scheduled_date
                and not (
                    s.pan_by_hand
                    and s.processed_on
                    and s.processed_on < confirming.pan_confirmed_on
                )
            )
        )
        waiting = waits.filtered(
            lambda s: s.state == "scheduled" and not s.scheduled_date
        )
        # They can be added later: then nobody waits for them yet.
        followed = self.automation_step_ids.filtered(
            lambda s: (
                s.state == "done"
                and any(
                    child._pan_waits_to_confirm()
                    for child in s.configuration_step_id.child_ids
                )
            )
        )
        return (
            started.parent_id & confirming
            or started.parent_id._pan_earliest()
            or waits.parent_id & confirming
            or waiting.parent_id._pan_earliest()
            or followed & confirming
            or followed._pan_earliest()
            or confirming
        )

    def _pan_take_confirmation(self, others):
        """These participants were merged into this one, who goes on. When one of them
        confirmed, so did this one, without what they had by it already."""
        others = others.filtered(lambda p: p._pan_confirming())
        mine = self.automation_step_ids.sorted("id")
        if not others or not mine or self._pan_confirming():
            return
        (self | others)._pan_lock_confirming()
        theirs = others.automation_step_ids.filtered("pan_confirmed_on")
        first = theirs.sorted(lambda s: (s.pan_confirmed_on, s.id))[0]
        same = mine.filtered(
            lambda s: s.configuration_step_id == first.configuration_step_id
        )
        (same or mine)[0].pan_confirmed_on = first.pan_confirmed_on
        had = others.automation_step_ids.filtered(
            lambda s: s._pan_waits_to_confirm() and s.state != "scheduled"
        ).configuration_step_id
        planned_there = {
            step.configuration_step_id: step.scheduled_date
            for step in others.automation_step_ids
            if step._pan_waits_to_confirm()
            and step.state == "scheduled"
            and step.scheduled_date
        }
        others._pan_end("deleted")
        reason = self.env._("The address was confirmed")
        planned = mine.filtered(lambda s: s.configuration_step_id in had)
        planned.filtered(lambda s: s.state == "scheduled")._reject(reason)
        for config_step in had - planned.configuration_step_id:
            before = mine.filtered(
                lambda s, parent=config_step.parent_id: (
                    s.configuration_step_id == parent
                )
            )
            self.env["automation.record.step"].create(
                {
                    "record_id": self.id,
                    "parent_id": before.id,
                    "configuration_step_id": config_step.id,
                    **config_step._pan_rejection(reason),
                }
            )
        self._pan_start_confirmed()
        self._pan_take_planned(planned_there)

    def _pan_take_planned(self, dates):
        """What the confirmation had planned for the other one, when the mail before it
        never went out to this one: then nothing here waits for a confirmation."""
        known = self.automation_step_ids
        for config_step, date in dates.items():
            before = known.filtered(
                lambda s, parent=config_step.parent_id: (
                    s.configuration_step_id == parent
                )
            )
            if (
                before
                and before.state not in ("scheduled", "done")
                and config_step not in known.configuration_step_id
            ):
                self.env["automation.record.step"].create(
                    {
                        "record_id": self.id,
                        "parent_id": before.id,
                        "configuration_step_id": config_step.id,
                        "scheduled_date": date,
                    }
                )._trigger_activities()

    def _pan_start_confirmed(self):
        """The participant confirmed: start what waits for it, end what does not."""
        answered = self._pan_answered()
        answered._pan_on_event("confirm")
        answered._pan_end_unconfirmed()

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


class AutomationConfigurationStep(models.Model):
    _inherit = "automation.configuration.step"

    def _pan_waits_to_confirm(self):
        """It runs when somebody confirms."""
        event = self._pan_events().get(self.trigger_type)
        return event == ("confirm", True)


class AutomationRecordStep(models.Model):
    _inherit = "automation.record.step"

    def _pan_waits_to_confirm(self):
        return self.configuration_step_id._pan_waits_to_confirm()

    def _pan_earliest(self):
        """The one that ran first."""
        return self.sorted(lambda s: (s.processed_on or s.create_date, s.id))[:1]

    def _pan_happened(self):
        """Confirmed is about the participant. ``confirm_elsewhere``: by another mail than
        this one, so what waits for a confirmation of this one never starts."""
        happened = super()._pan_happened()
        confirming = self.record_id._pan_confirming()
        if confirming:
            happened["confirm"] = confirming.pan_confirmed_on
            if self.record_id._pan_answered() != self:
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
                step.record_id._pan_start_confirmed()

    def _pan_end_unconfirmed(self):
        """What waits elsewhere for this participant to confirm, or not to."""
        Config = self.env["automation.configuration.step"]
        for step in self.record_id.automation_step_ids - self.child_ids:
            event, waits = Config._pan_events().get(step.trigger_type, (None, False))
            if event == "confirm" and step.state == "scheduled":
                reason = "confirm_elsewhere" if waits else "confirm"
                step._reject(Config._pan_happened_text(reason))
