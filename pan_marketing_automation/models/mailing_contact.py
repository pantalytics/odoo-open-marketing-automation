# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import Command, models


class MailingContact(models.Model):
    """What the server actions of the starter campaigns do."""

    _inherit = "mailing.contact"

    def _pan_confirm(self):
        """Double opt-in: who confirmed is on this list."""
        confirmed = self.env["automation.configuration"]._pan_starter_record(
            "mailing.list", "starter_list_confirmed", {"name": self.env._("Confirmed")}
        )
        for contact in self:
            subscription = contact.subscription_ids.filtered(
                lambda s: s.list_id == confirmed
            )
            if subscription:
                subscription.opt_out = False
            else:
                contact.write(
                    {"subscription_ids": [Command.create({"list_id": confirmed.id})]}
                )

    def _pan_tag_interested(self):
        tag = self.env["automation.configuration"]._pan_starter_record(
            "res.partner.category",
            "starter_tag_interested",
            {"name": self.env._("Interested")},
        )
        self.write({"tag_ids": [Command.link(tag.id)]})
