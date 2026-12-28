# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, fields, models
from odoo.fields import Domain

EVENTS = {
    "sms_click": ("click", True),
    "sms_not_clicked": ("click", False),
    "sms_bounce": ("bounce", True),
}
SMS_FIELDS = ["mailing_type", "subject", "body_plaintext", "sms_allow_unsubscribe"]


def _as_mailings(steps):
    """The uninstall hook did more than this already."""
    steps.step_type = "mailing"


class AutomationConfigurationStep(models.Model):
    """A text message is a mailing of SMS Marketing."""

    _inherit = "automation.configuration.step"

    step_type = fields.Selection(
        selection_add=[("mailing",), ("sms", "SMS"), ("mail",)],
        ondelete={"sms": _as_mailings},
    )

    @api.model
    def _step_icons(self):
        return {**super()._step_icons(), "sms": "fa fa-mobile"}

    @api.model
    def _trigger_types(self):
        """What a text message can tell. Nobody knows whether it was read."""
        return {
            **super()._trigger_types(),
            "sms_click": {
                "name": self.env._("Clicked"),
                "allow_expiry": True,
                "step_type": ["sms"],
                "color": "text-success",
                "icon": "fa fa-hand-pointer-o",
                "message_configuration": self.env._("Clicked after"),
                "message": self.env._("Not clicked yet"),
            },
            "sms_not_clicked": {
                "name": self.env._("Not clicked"),
                "allow_expiry": True,
                "step_type": ["sms"],
                "color": "text-danger",
                "icon": "fa fa-hand-pointer-o",
                "message_configuration": self.env._("Not clicked within"),
                "message": False,
            },
            "sms_bounce": {
                "name": self.env._("Bounced"),
                "allow_expiry": True,
                "step_type": ["sms"],
                "color": "text-danger",
                "icon": "fa fa-exclamation-circle",
                "message_configuration": self.env._("Bounced after"),
                "message": self.env._("Not bounced yet"),
            },
        }

    @api.model
    def _pan_events(self):
        return {**super()._pan_events(), **EVENTS}

    def _pan_happened_text(self, event):
        if self.trigger_type in EVENTS or self.parent_id.step_type == "sms":
            text = {
                "click": self.env._("The text message was clicked"),
                "bounce": self.env._("The text message was not delivered"),
            }.get(event)
            if text:
                return text
        return super()._pan_happened_text(event)

    @api.model
    def _pan_result_domains(self):
        domains = super()._pan_result_domains()
        done = Domain("state", "=", "done")
        return {
            **domains,
            # Sent stays sent when the provider reports later that it did not arrive.
            "sms": {
                **domains["mailing"],
                "sent": done,
                "opened": Domain.FALSE,
                "replied": Domain.FALSE,
                "bounced": done & Domain("mail_status", "=", "bounce"),
            },
        }

    # ------------------------------------------------------------
    # The text message
    # ------------------------------------------------------------

    def write(self, vals):
        result = super().write(vals)
        if "step_type" in vals:
            self._pan_set_mailing_type()
        return result

    def _pan_adopt_mailing(self):
        super()._pan_adopt_mailing()
        self._pan_set_mailing_type()

    def _pan_set_mailing_type(self):
        """The mailing follows the activity when somebody makes a text message of a mail
        or the other way round. Each keeps its own text."""
        for step in self:
            wanted = {"sms": "sms", "mailing": "mail"}.get(step.step_type)
            mailing = step.pan_mailing_id
            if wanted and mailing and mailing.mailing_type != wanted:
                mailing.sudo().mailing_type = wanted

    def action_pan_edit_mailing(self):
        action = super().action_pan_edit_mailing()
        if self.step_type == "sms":
            action["context"] = {
                **action["context"],
                "default_mailing_type": "sms",
                "default_sms_allow_unsubscribe": True,
                "mailing_sms": True,
            }
        return action

    def _pan_edit_action(self):
        if self.step_type == "sms":
            return "action_pan_edit_mailing"
        return super()._pan_edit_action()

    def _pan_problem(self):
        problem = super()._pan_problem()
        if problem or self.step_type != "sms":
            return problem
        Model = self.env.get(self.configuration_id.model)
        if Model is None or not (
            any(name in Model._fields for name in Model._phone_get_number_fields())
            or Model._mail_get_partner_fields()
        ):
            return self.env._("These records have no phone number.")
        if not self.pan_mailing_id:
            return self.env._("The activity has no text message.")
        if not (self.pan_mailing_id.body_plaintext or "").strip():
            return self.env._("The text message has no text.")
        return False

    def _pan_try(self, env, record):
        result = super()._pan_try(env, record)
        if self.step_type == "sms":
            self._pan_sms_composer(env, record.ids)._prepare_mass_sms_values(record)
        return result

    def _pan_count_reached(self, env, domain):
        Model = env[self.configuration_id.model].with_context(active_test=False)
        if self.step_type != "sms" or "phone_sanitized" not in Model._fields:
            return super()._pan_count_reached(env, domain)
        domain &= Domain("phone_sanitized", "!=", False)
        domain &= Domain("phone_sanitized_blacklisted", "=", False)
        return Model._read_group(domain, [], ["phone_sanitized:count_distinct"])[0][0]

    def _pan_sms_composer(self, env, res_ids):
        """One composer for all these records, made by the campaign's responsible."""
        self.ensure_one()
        vals = {
            **self.pan_mailing_id._send_sms_get_composer_values(res_ids),
            "mass_force_send": False,
            # The note on the record is made when the message went.
            "mass_keep_log": False,
        }
        context = self.configuration_id._pan_website_context()
        return env["sms.composer"].with_context(**context, active_id=False).create(vals)

    def _export_step(self, extra_data):
        data = super()._export_step(extra_data)
        if self.step_type == "sms" and self.pan_mailing_id:
            data["pan_mailing"] = {
                name: self.pan_mailing_id[name] for name in SMS_FIELDS
            }
        return data
