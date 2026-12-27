# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import is_html_empty

INTERVALS = [("weeks", "Week(s)"), ("months", "Month(s)")]
MAILING_FIELDS = [
    "subject",
    "preview",
    "body_arch",
    "body_html",
    "email_from",
    "reply_to_mode",
    "reply_to",
]


def _in_days(name):
    """The longer units go with this module; the delay stays about as long."""

    def ondelete(steps):
        for step in steps:
            days = 7 if step[f"{name}_type"] == "weeks" else 30
            step.write({f"{name}_type": "days", name: step[name] * days})

    return {"weeks": ondelete, "months": ondelete}


class AutomationConfigurationStep(models.Model):
    _inherit = "automation.configuration.step"

    configuration_id = fields.Many2one(index=True)
    parent_id = fields.Many2one(index=True)
    step_type = fields.Selection(
        selection_add=[("mailing", "Mailing"), ("mail",)],
        ondelete={"mailing": "cascade"},
        default="mailing",
    )
    trigger_interval_type = fields.Selection(
        selection_add=INTERVALS, ondelete=_in_days("trigger_interval")
    )
    expiry_interval_type = fields.Selection(
        selection_add=INTERVALS, ondelete=_in_days("expiry_interval")
    )
    pan_mailing_id = fields.Many2one(
        "mailing.mailing",
        string="Mail",
        ondelete="restrict",
        copy=False,
        index="btree_not_null",
    )

    pan_missing_app = fields.Char(
        readonly=True, help="What this activity was before its app was uninstalled."
    )

    @api.model
    def _step_icons(self):
        return {
            **super()._step_icons(),
            "mailing": "fa fa-envelope",
            "tag": "fa fa-tag",
            "list": "fa fa-list-ul",
            "list_remove": "fa fa-user-times",
        }

    @api.model
    def _trigger_types(self):
        """A mailing tells the same things as a mail, and every activity can expire."""
        types = super()._trigger_types()
        mailing_types = self.env["automation.configuration"]._pan_mailing_step_types()
        for trigger in types.values():
            trigger["allow_expiry"] = True
            if "mail" in trigger.get("step_type", []):
                trigger["step_type"] = [*trigger["step_type"], *mailing_types]
        return types

    @api.depends("trigger_type")
    def _compute_expiry(self):
        for step in self:
            step.expiry = step.expiry

    # ------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        steps = super().create(vals_list)
        steps._pan_check_action()
        steps._pan_adopt_mailing()
        steps.configuration_id._pan_take_over()
        return steps

    def write(self, vals):
        if vals.get("pan_list_id"):
            vals = {**vals, "pan_missing_list": False}
        result = super().write(vals)
        if "server_action_id" in vals:
            self._pan_check_action()
        if {"pan_mailing_id", "configuration_id"} & set(vals):
            self._pan_adopt_mailing()
        self.configuration_id._pan_take_over()
        return result

    def unlink(self):
        """Who waits for this activity does not get it; who had it keeps it in the history."""
        steps = self | self.search([("id", "child_of", self.ids)])
        steps.check_access("unlink")
        mailings = steps.sudo().pan_mailing_id
        for step in steps:
            for key in ("step", "date"):
                step.configuration_id.sudo()._pan_note_error(f"{key}_{step.id}")
        self.env["automation.record.step"].sudo().search(
            [("configuration_step_id", "in", steps.ids), ("state", "=", "scheduled")]
        )._pan_cancel(self.env._("The activity was deleted"))
        result = super(AutomationConfigurationStep, steps).unlink()
        mailings._pan_let_go()
        return result

    def copy_data(self, default=None):
        vals_list = super().copy_data(default)
        for step, vals in zip(self, vals_list):
            if step.pan_mailing_id and "pan_mailing_id" not in (default or {}):
                vals["pan_mailing_id"] = step.pan_mailing_id.copy({"name": False}).id
        return vals_list

    def _pan_copy_to(self, campaign, parent=None):
        for step in self:
            copy = step.copy(
                {
                    "configuration_id": campaign.id,
                    "parent_id": parent.id if parent else False,
                }
            )
            step.child_ids._pan_copy_to(campaign, copy)

    def _pan_check_action(self):
        """Any server action is for who may make them. Others choose from those that an
        administrator made available in campaigns."""
        if self.env.su or self.env["ir.actions.server"].has_access("write"):
            return
        for action in self.sudo().server_action_id:
            if not action.pan_in_campaigns:
                raise AccessError(
                    self.env._(
                        'Only an administrator can put the server action "%s" in a campaign.',
                        action.name,
                    )
                )

    # ------------------------------------------------------------
    # The mailing
    # ------------------------------------------------------------

    def _pan_adopt_mailing(self):
        """Every activity has a mailing of its own."""
        for step in self.filtered("pan_mailing_id"):
            mailing = step.pan_mailing_id
            if mailing.pan_automation_step_id == step:
                continue
            if mailing.pan_configuration_id or mailing.state != "draft":
                mailing = mailing.copy({"name": False})
            mailing.sudo().write(
                {
                    "pan_automation_step_id": step.id,
                    "pan_configuration_id": step.configuration_id.id,
                }
            )
            mailing.sudo()._pan_follow_campaign()
            if step.pan_mailing_id != mailing:
                step.pan_mailing_id = mailing

    def action_pan_edit_mailing(self):
        """Open the mail of this activity, or a new one."""
        self.ensure_one()
        campaign = self.configuration_id
        return {
            "type": "ir.actions.act_window",
            "name": self.name,
            "res_model": "mailing.mailing",
            "res_id": self.pan_mailing_id.id,
            "view_mode": "form",
            "context": {
                "default_pan_automation_step_id": self.id,
                "default_mailing_model_id": campaign.model_id.id,
                "default_contact_list_ids": campaign.pan_mailing_list_ids.ids,
                "default_user_id": campaign.pan_user_id.id,
            },
        }

    # ------------------------------------------------------------
    # Is it complete
    # ------------------------------------------------------------

    def _pan_problem(self):
        """What is missing before this activity can run, in words."""
        self.ensure_one()
        if self.trigger_date_kind == "date" and not self.trigger_date_field_id:
            return self.env._("Choose the date it counts from.")
        if problem := self._pan_closed_date():
            return problem
        if (
            self.trigger_type == "mail_not_confirm"
            and not self.parent_id._pan_asks_to_confirm()
        ):  # nobody could confirm, so everybody would get it
            return self.env._(
                'The mail of "%s" has no confirm button.', self.parent_id.name
            )
        if self.step_type == "mailing":
            mailing = self.pan_mailing_id
            if self.configuration_id.model == "mailing.list":
                return self.env._(
                    "A list has no email address. Use Mailing Contact and filter on the list."
                )
            if self.pan_missing_app and is_html_empty(mailing.body_html):
                return self.env._("%s is not installed any more.", self.pan_missing_app)
            if not mailing:
                return self.env._("The activity has no mail.")
            if not (mailing.subject or "").strip():
                return self.env._("The mail has no subject.")
            if is_html_empty(mailing.body_html):
                return self.env._("The mail has no text.")
            if placeholder := mailing._pan_placeholder():
                return self.env._('Replace "%s" in the mail.', placeholder)
        if problem := self.configuration_id._pan_unfilled(self._pan_own_filter):
            return problem
        if self.step_type == "mail" and not self.mail_template_id:
            return self.env._("Choose an email template.")
        if self.step_type == "action" and not self.server_action_id:
            return self.env._("Choose a server action.")
        if self.step_type == "tag" and not self._pan_tag():
            return self.env._("Choose a tag.")
        if self.step_type in ("list", "list_remove") and self.pan_missing_list:
            return self.env._(
                'Choose a mailing list: "%s" is not here.', self.pan_missing_list
            )
        if self.step_type == "list" and not self.pan_list_id:
            return self.env._("Choose a mailing list.")
        if self.step_type == "list_remove" and not self._pan_leave_lists():
            return self.env._("Choose a mailing list.")
        if self.step_type == "activity":
            Model = self.env.get(self.configuration_id.model)
            if Model is not None and "activity_ids" not in Model._fields:
                return self.env._(
                    "%s has no activities.", self.configuration_id.model_id.sudo().name
                )
            if not self.activity_type_id:
                return self.env._("Choose an activity type.")
        return False

    def _pan_try(self, env, record):
        """Prepare this activity for a record without doing it. Raises what is wrong."""
        env[record._name].search(self._pan_domain(env), limit=1)
        if self.step_type in ("mailing", "mail"):
            composer = self._pan_composer(env, record.ids)
            composer._prepare_mail_values(record.ids)
        if self.step_type == "activity":
            # What Odoo asks of who plans one, said now and not per participant.
            document = env[record._name].browse(record.ids)
            document.check_access(getattr(document, "_mail_post_access", "write"))
        if self.step_type == "tag":
            env[record._name].browse(record.ids).check_access("write")
        if self.step_type == "list":
            env["mailing.subscription"].check_access("create")
        if self.step_type == "list_remove":
            env["mailing.subscription"].check_access("unlink")

    # ------------------------------------------------------------
    # Export
    # ------------------------------------------------------------

    def _export_step(self, extra_data):
        data = super()._export_step(extra_data)
        if self.pan_mailing_id:
            data["pan_mailing"] = {
                name: str(self.pan_mailing_id[name])
                for name in MAILING_FIELDS
                if self.pan_mailing_id[name]
            }
        if self.step_type in ("list", "list_remove"):
            data["pan_list"] = self.pan_list_id.name or self.pan_missing_list
        return data
