# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import fields, models


class PanCampaignStart(models.TransientModel):
    """Asks before many people get something at once: at Start, and at Update Participants."""

    _name = "pan.campaign.start"
    _description = "Start a Campaign"

    configuration_id = fields.Many2one(
        "automation.configuration", required=True, ondelete="cascade"
    )
    only_update = fields.Boolean()
    audience_count = fields.Integer(related="configuration_id.pan_audience_count")
    overdue_count = fields.Integer(related="configuration_id.pan_overdue_count")
    outdated_count = fields.Integer(related="configuration_id.pan_outdated_count")
    update_participants = fields.Boolean(
        "Update Participants",
        default=True,
        help="Plan the activities that were added later for who is past that point.",
    )
    audience = fields.Char("New Participants", readonly=True)
    now = fields.Text("At Once", readonly=True)
    now_updated = fields.Text("At Once with Update", readonly=True)
    later = fields.Text("Waiting for Sending Hours", readonly=True)
    later_updated = fields.Text("Waiting for Sending Hours with Update", readonly=True)
    sending_starts = fields.Datetime(readonly=True)

    def action_start(self):
        self.ensure_one()
        campaign = self.configuration_id
        if self.only_update:
            campaign._pan_check_startable()
            campaign.update_participants()
        elif not campaign._pan_is_running():
            campaign.start_automation()
            if self.update_participants and campaign.pan_outdated_count:
                campaign.update_participants()
        return {"type": "ir.actions.act_window_close"}
