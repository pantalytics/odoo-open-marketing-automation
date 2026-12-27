# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models
from odoo.exceptions import UserError


class AutomationConfigurationStep(models.Model):
    """An activity that somebody changes while participants wait for it."""

    _inherit = "automation.configuration.step"

    def write(self, vals):
        campaign = vals.get("configuration_id")
        if campaign and any(step.configuration_id.id != campaign for step in self):
            # Its participants would go with it, to a filter and a state of another one.
            raise UserError(self.env._("An activity stays in its campaign."))
        types = {step: step.step_type for step in self}
        places = {step: (step.trigger_type, step.parent_id) for step in self}
        result = super().write(vals)
        for step in self:
            if step.step_type != types[step]:
                step._pan_waiting().step_type = step.step_type
            if (step.trigger_type, step.parent_id) != places[step]:
                step._pan_plan_waiting()
        return result

    def _pan_waiting(self):
        """What is planned of this activity."""
        return (
            self.env["automation.record.step"]
            .sudo()
            .search(
                [("configuration_step_id", "in", self.ids), ("state", "=", "scheduled")]
            )
        )

    def _pan_plan_waiting(self):
        """It has another trigger, or follows another activity. Who waits for it gets the
        plan that belongs to that, or none yet when they are not there. What followed it
        already, before a Retry, keeps it as it is."""
        if self.env.context.get("pan_type_goes"):  # the same trigger, by another name
            return
        waiting = self._pan_waiting().filtered(
            lambda s: not s.is_test and not s.child_ids
        )
        participants = waiting.record_id
        waiting.unlink()
        if participants:
            campaign = self.sudo().configuration_id
            campaign._pan_plan_added(self.sudo(), participants)._trigger_activities()
