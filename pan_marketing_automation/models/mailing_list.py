# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import api, models
from odoo.exceptions import UserError

from .automation_configuration import RUNNING
from .automation_configuration_audience import CONTACT


class MailingList(models.Model):
    _inherit = "mailing.list"

    @api.ondelete(at_uninstall=False)
    def _unlink_except_removed_from(self):
        """Without it that activity would be about the campaign's own lists."""
        step = (
            self.env["automation.configuration.step"]
            .sudo()
            .search(
                [("step_type", "=", "list_remove"), ("pan_list_id", "in", self.ids)],
                limit=1,
            )
        )
        if step:
            raise UserError(
                self.env._(
                    'Campaign "%s" removes contacts from this mailing list.',
                    step.configuration_id.name,
                )
            )

    @api.ondelete(at_uninstall=False)
    def _unlink_except_added_to(self):
        """Without it that activity leaves everybody out. An archived list still takes
        them, so archiving is fine."""
        step = self.env["automation.configuration.step"]._pan_used_by_running(
            [("step_type", "=", "list"), ("pan_list_id", "in", self.ids)]
        )
        if step:
            raise UserError(
                self.env._(
                    'The running campaign "%s" adds contacts to this mailing list. '
                    "Stop it first.",
                    step.configuration_id.name,
                )
            )

    @api.ondelete(at_uninstall=False)
    def _unlink_except_running(self):
        """Without its last list a running campaign rejects everybody who is in it."""
        campaigns = self.env["automation.configuration"].sudo()
        running = campaigns.search(
            [("state", "in", RUNNING), ("model_id.model", "=", CONTACT)]
        )
        for campaign in running:
            try:
                lists = campaign._pan_lists()
            except Exception:  # its filter does not work, which the campaign shows
                continue
            if lists & self and not lists - self:
                raise UserError(
                    self.env._(
                        'The running campaign "%s" needs its mailing list. Stop it first.',
                        campaign.name,
                    )
                )
