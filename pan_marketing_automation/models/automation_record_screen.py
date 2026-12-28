# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.fields import Domain


class AutomationRecord(models.Model):
    """What the screens show of a participant."""

    _inherit = "automation.record"
    _description = "Campaign Participant"
    _order = "id desc"

    name = fields.Char("Participant", search="_search_name")
    state = fields.Selection(
        selection_add=[("run", "In Progress"), ("done", "Completed")]
    )
    configuration_id = fields.Many2one(string="Campaign")
    is_test = fields.Boolean("Test")
    pan_flow = fields.Json(compute="_compute_pan_flow")
    pan_ended_because = fields.Char(
        "Ended Because", compute="_compute_pan_ended_because"
    )

    @api.model
    def _search_name(self, operator, value):
        """By the name of the record, as its own app finds it."""
        if operator not in ("ilike", "in", "like", "=ilike", "=like"):
            return NotImplemented
        domain = Domain.FALSE
        used = (
            self.env["automation.configuration"].sudo().with_context(active_test=False)
        )
        for (model,) in used._read_group([], ["model_id"]):
            Model = self.env.get(model.model)
            if Model is None or not Model.has_access("read"):
                continue
            found = Model.with_context(active_test=False)._search(
                [("display_name", operator, value)]
            )
            domain |= Domain("model", "=", model.model) & Domain("res_id", "in", found)
        return domain

    @api.depends("pan_end_reason", "state", "automation_step_ids.pan_reason")
    def _compute_pan_ended_because(self):
        """Why somebody left, or why no mail was sent to who is through."""
        ends = dict(self._fields["pan_end_reason"]._description_selection(self.env))
        sends = self.env["automation.record.step"]._pan_opt_out_types()
        for participant in self:
            steps = participant.automation_step_ids.sorted("id")
            steps = steps.filtered(lambda s: s.step_type in sends) or steps
            reason = ends.get(participant.pan_end_reason)
            if (
                not reason
                and participant.state == "done"
                and "done" not in steps.mapped("state")
            ):
                reason = next(filter(None, steps.mapped("pan_reason")), False)
            participant.pan_ended_because = reason

    @api.depends("automation_step_ids.state")
    def _compute_pan_flow(self):
        for participant in self:
            steps = participant.automation_step_ids
            children = {}
            for step in steps.sorted("id"):
                children.setdefault(step.parent_id.id, []).append(step)
            rows = []

            def walk(parent_id, depth, children=children, rows=rows):
                for step in children.get(parent_id, []):
                    rows.append(step._pan_flow_row(depth))
                    walk(step.id, depth + 1)

            walk(False, 0)
            participant.pan_flow = rows


class AutomationRecordStep(models.Model):
    """What the screens show of a participant's activity."""

    _inherit = "automation.record.step"
    _description = "Campaign Participant Activity"

    name = fields.Char("Activity")
    record_id = fields.Many2one(string="Participant")
    configuration_id = fields.Many2one(string="Campaign")
    configuration_step_id = fields.Many2one(string="Campaign Activity")
    step_type = fields.Selection(string="Activity Type")
    scheduled_date = fields.Datetime("Scheduled")
    processed_on = fields.Datetime("Processed")
    is_test = fields.Boolean(string="Test")

    def _pan_marks(self):
        """What the recipient did, as the figures of the campaign count it."""
        self.ensure_one()
        if self.state != "done" or self.step_type == "action":
            return []
        happened = self._pan_happened()
        names = {
            "open": self.env._("Opened"),
            "click": self.env._("Clicked"),
            "reply": self.env._("Replied"),
            "bounce": self.env._("Bounced"),
            "done": self.env._("Done"),
            "cancel": self.env._("Cancelled"),
        }
        # What this kind of activity can tell: of a text nobody knows who read it.
        Step = self.env["automation.configuration.step"]
        types = Step._trigger_types()
        told = {
            event
            for trigger, (event, _yes) in Step._pan_events().items()
            if self.step_type in types[trigger].get("step_type", [])
        }
        return [
            {"name": name, "bad": event in ("bounce", "cancel")}
            for event, name in names.items()
            if event in happened and event in told
        ]

    def _pan_flow_row(self, depth):
        self.ensure_one()
        types = self.env["automation.configuration.step"]._trigger_types()
        trigger = types.get(self.trigger_type) or {}
        waits = self.state == "scheduled" and not self.scheduled_date
        date = self._pan_expected() if self.state == "scheduled" else self.processed_on
        states = dict(self._fields["state"]._description_selection(self.env))
        open_step = self.state == "scheduled" and bool(self.configuration_step_id)
        # Not for who was left out on purpose: a reminder to who opened the mail.
        failed = self.state in ("error", "cancel")
        return {
            "id": self.id,
            "name": self.name or "",
            "depth": depth,
            "type": self.step_type,
            "type_label": self.step_name or "",
            "icon": self.step_icon or "fa fa-cog",
            "state": self.state,
            "state_label": states[self.state],
            "event": trigger.get("name", "")
            if trigger.get("message_configuration")
            else "",
            "event_icon": trigger.get("icon") or "",
            "waits": waits,
            "date": fields.Datetime.to_string(date) if date else "",
            "reason": self.pan_reason or "",
            "marks": self._pan_marks(),
            "run": self.is_test and open_step,
            "for_real": self.pan_runs_for_real,
            "cancel": open_step and not self.is_test,
            "retry": failed
            and bool(self.configuration_step_id)
            and not self.record_id.pan_end_reason,
        }

    def action_pan_open_participant(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "automation.record",
            "res_id": self.record_id.id,
            "views": [(False, "form")],
            "context": {"create": False},
        }
