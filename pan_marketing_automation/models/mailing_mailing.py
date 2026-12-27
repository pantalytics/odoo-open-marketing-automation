# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re
from html import unescape

from odoo import api, fields, models
from odoo.exceptions import UserError

NOBODY = "[(0, '=', 1)]"
# What a starter campaign cannot know. A mail that still has it does not go out.
CODE = "[DISCOUNT CODE]"
CATALOG = "https://www.example.com/your-catalog"


class MailingMailing(models.Model):
    """The mail of a campaign's activity. Only the campaign sends it: it stays a draft
    for Email Marketing, whose queue, statistics mail and buttons leave it alone."""

    _inherit = "mailing.mailing"

    pan_automation_step_id = fields.Many2one(
        "automation.configuration.step",
        string="Campaign Activity",
        ondelete="set null",
        copy=False,
        index="btree_not_null",
        readonly=True,
    )
    pan_configuration_id = fields.Many2one(
        "automation.configuration",
        string="Campaign",
        ondelete="set null",
        copy=False,
        index="btree_not_null",
        readonly=True,
    )

    def _pan_placeholder(self):
        """What the marketer still has to fill in, if anything. Also when it is partly in
        bold, or only a link."""
        self.ensure_one()
        source = f"{self.subject or ''} {self.preview or ''} {self.body_html or ''}"
        shown = unescape(re.sub(r"<[^>]*>", "", source))
        both = re.sub(r"\s+", " ", f"{unescape(source)} {shown}").lower()
        return next((text for text in (CODE, CATALOG) if text.lower() in both), False)

    @api.depends("pan_configuration_id")
    def _compute_mailing_domain(self):
        # Uninstalled together with the app of a target: our column is gone by now.
        uninstalling = getattr(self.pool, "uninstalling_modules", ())
        if "pan_marketing_automation" in uninstalling:
            return super()._compute_mailing_domain()
        campaigns = self.filtered("pan_configuration_id")
        campaigns.mailing_domain = NOBODY
        return super(MailingMailing, self - campaigns)._compute_mailing_domain()

    @api.model_create_multi
    def create(self, vals_list):
        mailings = super().create(vals_list)
        for mailing in mailings.filtered("pan_automation_step_id"):
            step = mailing.pan_automation_step_id
            step.check_access("write")
            mailing.sudo().pan_automation_step_id = False  # the step takes it, once
            step.with_env(self.env).pan_mailing_id = mailing
        return mailings

    def write(self, vals):
        if vals.get("state", "draft") != "draft":
            self._pan_refuse_sending()
        if not vals.get("active", True):
            self._pan_refuse_archiving()
        result = super().write(vals)
        if {
            "subject",
            "preview",
            "body_arch",
            "body_html",
            "email_from",
            "reply_to",
        } & set(vals):
            self.pan_configuration_id._pan_take_over()
        return result

    def _pan_refuse_archiving(self):
        """It would go out all the same, out of sight."""
        steps = self.env["automation.configuration.step"].sudo()
        used = steps.search([("pan_mailing_id", "in", self.ids)])
        used.pan_mailing_id._pan_refuse_sending()

    def _pan_refuse_sending(self):
        for mailing in self.sudo():
            if mailing.pan_configuration_id:
                raise UserError(
                    self.env._(
                        'This mail belongs to the campaign "%s", which sends it.',
                        mailing.pan_configuration_id.name,
                    )
                )

    def _action_send_mail(self, res_ids=None):
        self._pan_refuse_sending()
        return super()._action_send_mail(res_ids)

    def _get_remaining_recipients(self):
        return [] if self.pan_configuration_id else super()._get_remaining_recipients()

    def _get_opt_out_list(self):
        """The composer asks for the addresses of the batch only."""
        return set() if self.pan_configuration_id else super()._get_opt_out_list()

    def _get_seen_list(self):
        return set() if self.pan_configuration_id else super()._get_seen_list()

    def action_pan_open_campaign(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "automation.configuration",
            "res_id": self.pan_configuration_id.id,
            "views": [(False, "form")],
        }

    def action_pan_edit_template(self):
        """The editor, as from the flow, but without a way to make another one."""
        self.ensure_one()
        action = self.pan_automation_step_id.action_pan_edit_mailing()
        action["context"] = {**action["context"], "create": False, "delete": False}
        return action

    def _pan_follow_campaign(self):
        for mailing in self:
            campaign = mailing.pan_configuration_id
            vals = {
                "campaign_id": campaign._pan_get_utm_campaign().id,
                "contact_list_ids": [
                    fields.Command.set(campaign.pan_mailing_list_ids.ids)
                ],
                "user_id": campaign.pan_user_id.id,
            }
            if mailing.mailing_model_id != campaign.model_id:
                vals["mailing_model_id"] = campaign.model_id.id
            mailing.write(vals)

    def _pan_let_go(self):
        """The activity is gone. A mail that went out keeps its figures and its
        unsubscribe links."""
        sent = self.filtered("mailing_trace_ids")
        sent.active = False
        (self - sent).unlink()
