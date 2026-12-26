# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class MailingSubscription(models.Model):
    _inherit = "mailing.subscription"

    def init(self):
        """When somebody joined a list. Adding a list to a contact writes the bare row,
        without the date that Only New goes by. The uninstall hook takes this back."""
        self.env.cr.execute(
            "ALTER TABLE mailing_subscription"
            " ALTER COLUMN create_date SET DEFAULT (now() AT TIME ZONE 'UTC')"
        )
