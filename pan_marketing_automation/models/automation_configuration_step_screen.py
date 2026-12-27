# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .automation_configuration_step_results import RESULTS
from .mail_render_mixin import CONFIRM

UNITS = [
    ("hours", "Hours"),
    ("days", "Days"),
    ("weeks", "Weeks"),
    ("months", "Months"),
]


class AutomationConfigurationStep(models.Model):
    """What the screens show of an activity: its dialog and its place in the flow."""

    _inherit = "automation.configuration.step"

    name = fields.Char("Activity Name")
    step_type = fields.Selection(
        string="Activity Type",
        selection_add=[
            ("mailing", "Email"),
            ("mail", "Email Template"),
            ("action", "Server Action"),
            ("activity", "Create Activity"),
            ("tag", "Add Tag"),
            ("list", "Add to Mailing List"),
            ("list_remove", "Remove from Mailing List"),
        ],
        ondelete={"tag": "cascade", "list": "cascade", "list_remove": "cascade"},
    )
    parent_id = fields.Many2one(string="Activity")
    trigger_type = fields.Selection(string="Trigger")
    trigger_interval_type = fields.Selection(selection_add=UNITS)
    expiry_interval_type = fields.Selection(selection_add=UNITS)
    trigger_date_kind = fields.Selection(
        string="Count From",
        selection_add=[("offset", "Trigger"), ("date", "Date on the Record")],
    )
    trigger_date_field_id = fields.Many2one(string="Date")
    mail_template_id = fields.Many2one(string="Email Template")
    mail_author_id = fields.Many2one(string="From")
    server_action_id = fields.Many2one(string="Server Action")
    activity_type_id = fields.Many2one(string="Activity to Create")
    activity_user_type = fields.Selection(
        string="Assigned To",
        selection_add=[("specific", "User"), ("generic", "User on the Record")],
    )
    activity_user_id = fields.Many2one(string="User")
    activity_user_field_id = fields.Many2one(string="User Field")

    pan_target_problem = fields.Char(related="configuration_id.pan_target_problem")
    # The dialog's way to write trigger_interval, which is below 0 for before a date.
    pan_delay = fields.Integer("Delay", compute="_compute_pan_delay", readonly=False)
    pan_delay_side = fields.Selection(
        [("before", "Before"), ("after", "After")],
        string="Before or After",
        compute="_compute_pan_delay",
        readonly=False,
    )
    pan_trigger_choices = fields.Json(compute="_compute_pan_trigger_choices")

    @api.depends("configuration_id.name")
    @api.depends_context("pan_name_campaign")
    def _compute_display_name(self):
        """In a report over all campaigns the name of an activity does not say enough."""
        super()._compute_display_name()
        if self.env.context.get("pan_name_campaign"):
            for step in self.filtered("configuration_id"):
                step.display_name = f"{step.name} ({step.configuration_id.name})"

    # ------------------------------------------------------------
    # The dialog
    # ------------------------------------------------------------

    @api.depends("trigger_interval")
    def _compute_pan_delay(self):
        for step in self:
            step.pan_delay = abs(step.trigger_interval)
            step.pan_delay_side = "before" if step.trigger_interval < 0 else "after"

    @api.onchange("pan_delay", "pan_delay_side", "trigger_date_kind")
    def _onchange_pan_delay(self):
        before = self.trigger_date_kind == "date" and self.pan_delay_side == "before"
        delay = abs(self.pan_delay)
        self.trigger_interval = -delay if before else delay

    @api.depends("parent_id.step_type")
    def _compute_pan_trigger_choices(self):
        """A parent decides what can be waited for. Without one, choose it first."""
        for step in self:
            if step.parent_id:
                step.pan_trigger_choices = ["start", *step.parent_id._pan_next_types()]
            else:
                step.pan_trigger_choices = ["start", "after_step"]

    def _pan_next_types(self):
        """What can be waited for after this activity. Confirmed or not: when its mail has
        the link for it."""
        self.ensure_one()
        types = dict(self.trigger_child_types or {})
        if not self._pan_asks_to_confirm():
            types.pop("mail_confirm", None)
            types.pop("mail_not_confirm", None)
        return types

    def _pan_asks_to_confirm(self):
        return CONFIRM in (self.sudo().pan_mailing_id.body_html or "")

    @api.onchange("parent_id")
    def _onchange_pan_parent(self):
        if self.parent_id and self.trigger_type not in self.pan_trigger_choices:
            self.trigger_type = "after_step"

    @api.constrains("parent_id")
    def _check_pan_parent(self):
        if self._has_cycle():
            raise ValidationError(self.env._("An activity cannot follow itself."))
        for step in self.filtered("parent_id"):
            if step.parent_id.configuration_id != step.configuration_id:
                raise ValidationError(
                    self.env._("An activity follows one of the same campaign.")
                )

    @api.depends("step_type")
    def _compute_activity_info(self):
        result = super()._compute_activity_info()
        for step in self:
            if step.step_type == "activity" and not step.activity_user_type:
                step.activity_user_type = "specific"
        return result

    @api.constrains("step_type")
    def _check_pan_children(self):
        if not self.env.context.get("pan_type_goes"):  # a channel is uninstalled
            self.child_ids._check_parent_configuration()

    @api.onchange("expiry")
    def _onchange_pan_expiry(self):
        if self.expiry and self.expiry_interval <= 0:
            self.expiry_interval = 1
            self.expiry_interval_type = "days"

    @api.model
    def _trigger_types(self):
        types = super()._trigger_types()
        names = {
            "start": self.env._("Start of the campaign"),
            "after_step": self.env._("Another activity"),
            "mail_open": self.env._("Opened"),
            "mail_not_open": self.env._("Not opened"),
            "mail_reply": self.env._("Replied"),
            "mail_not_reply": self.env._("Not replied"),
            "mail_click": self.env._("Clicked"),
            "mail_not_clicked": self.env._("Not clicked"),
            "mail_bounce": self.env._("Bounced"),
            "activity_done": self.env._("Activity done"),
            "activity_not_done": self.env._("Activity not done"),
            "activity_cancel": self.env._("Activity cancelled"),
        }
        for key, name in names.items():
            if key in types:
                types[key]["name"] = name
        types["mail_confirm"] = {
            **types["mail_click"],
            "name": self.env._("Confirmed"),
            "step_type": ["mailing"],
            "icon": "fa fa-check-square-o",
            "message_configuration": self.env._("Confirmed"),
            "message": self.env._("Not confirmed yet"),
        }
        types["mail_not_confirm"] = {
            **types["mail_not_clicked"],
            "name": self.env._("Not confirmed"),
            "step_type": ["mailing"],
            "icon": "fa fa-square-o",
            "message_configuration": self.env._("Not confirmed"),
        }
        return types

    # ------------------------------------------------------------
    # In words
    # ------------------------------------------------------------

    def _pan_interval_text(self, number, unit):
        _ = self.env._
        if number == 1:
            return {
                "hours": _("1 hour"),
                "days": _("1 day"),
                "weeks": _("1 week"),
                "months": _("1 month"),
            }[unit]
        return {
            "hours": _("%s hours", number),
            "days": _("%s days", number),
            "weeks": _("%s weeks", number),
            "months": _("%s months", number),
        }[unit]

    def _pan_when_text(self):
        """When this activity runs, counted from its trigger."""
        self.ensure_one()
        _ = self.env._
        interval = self._pan_interval_text(
            abs(self.trigger_interval), self.trigger_interval_type
        )
        if self.trigger_date_kind == "date":
            date = self.sudo().trigger_date_field_id.field_description or _("a date")
            if not self.trigger_interval:
                return _("On %s", date)
            if self.trigger_interval < 0:
                return _("%(interval)s before %(date)s", interval=interval, date=date)
            return _("%(interval)s after %(date)s", interval=interval, date=date)
        if self.trigger_interval <= 0:
            return _("Immediately")
        return _("After %s", interval)

    def _pan_detail_text(self):
        """What it does: the subject, the action or the activity type."""
        self.ensure_one()
        step = self.sudo()
        if step.step_type == "mail":
            return step.mail_template_id.name
        if step.step_type == "action":
            return step.server_action_id.name
        if step.step_type == "tag":
            return (tag := step._pan_tag()) and tag.display_name
        if step.step_type == "list":
            return step.pan_list_id.name
        if step.step_type == "list_remove":
            return ", ".join(step._pan_leave_lists().mapped("name"))
        if step.step_type == "activity":
            return step.activity_summary or step.activity_type_id.name
        return step.pan_mailing_id.subject

    # ------------------------------------------------------------
    # The flow
    # ------------------------------------------------------------

    def _pan_in_order(self):
        """These activities as a tree: each with its depth, and its children after it."""
        rows = []
        children = {}
        for step in self.sorted(lambda s: (s.trigger_interval_hours, s.id)):
            children.setdefault(step.parent_id.id, []).append(step)

        def walk(parent_id, depth):
            for step in children.get(parent_id, []):
                rows.append((step, depth))
                walk(step.id, depth + 1)

        walk(False, 0)
        return rows

    def _pan_flow_row(self, depth):
        self.ensure_one()
        types = self._trigger_types()
        trigger = types[self.trigger_type]
        icon = self._step_icons().get(self.step_type, "fa fa-cog")
        missing = self.pan_missing_app and self._pan_problem() and self.pan_missing_app
        return {
            "id": self.id,
            "name": self.name,
            "depth": depth,
            "type": self.step_type,
            "type_label": missing
            or dict(self._fields["step_type"]._description_selection(self.env))[
                self.step_type
            ],
            "icon": "fa fa-chain-broken" if missing else icon,
            "detail": self._pan_detail_text() or "",
            "edit_action": self._pan_edit_action(),
            "sends": self.step_type
            in self.env["automation.record.step"]._pan_opt_out_types(),
            "event": trigger["name"] if trigger.get("message_configuration") else "",
            "event_icon": trigger.get("icon") or "",
            "when": self._pan_when_text(),
            "expiry": self._pan_interval_text(
                self.expiry_interval, self.expiry_interval_type
            )
            if self.expiry and self.expiry_interval
            else "",
            "filtered": (self.domain or "[]").strip() != "[]",
            "problem": self._pan_problem() or "",
            "results": self._pan_flow_results(),
            "next": [
                {"trigger": key, "name": child["name"], "icon": child.get("icon", "")}
                if key != "after_step"
                else {
                    "trigger": key,
                    "name": self.env._("After this activity"),
                    "icon": "fa fa-clock-o",
                }
                for key, child in self._pan_next_types().items()
            ],
        }

    def _pan_edit_action(self):
        """The method that opens what this activity sends, for a type that has it."""
        types = self.env["automation.configuration"]._pan_mailing_step_types()
        return "action_pan_edit_mailing" if self.step_type in types else ""

    def _pan_flow_results(self):
        """The figures, with their share of what was sent. Nothing before it ran."""
        self.ensure_one()
        counts = {result: self[f"pan_{result}_count"] for result in RESULTS}
        if not any(counts.values()):
            return []
        sends = (
            self.step_type in self.env["automation.record.step"]._pan_opt_out_types()
        )
        always = (
            ("sent", "opened", "clicked", "replied", "bounced") if sends else ("sent",)
        )
        results = []
        domains = self.env[self._name]._pan_result_domains().get(self.step_type, {})
        for result, count in counts.items():
            if result in domains and domains[result].is_false():
                continue  # a text message does not tell whether it was read
            if not count and result not in always:
                continue
            label = self._fields[f"pan_{result}_count"]._description_string(self.env)
            if result == "sent" and not sends:
                label = self.env._("Done")
            share = result in ("opened", "clicked", "replied", "bounced")
            results.append(
                {
                    "result": result,
                    "name": label,
                    "count": count,
                    "share": round(100 * count / counts["sent"])
                    if share and counts["sent"]
                    else None,
                }
            )
        return results
