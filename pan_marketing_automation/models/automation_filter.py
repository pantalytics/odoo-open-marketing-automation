# Copyright 2026 Pantalytics B.V.
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from odoo import models


class AutomationFilter(models.Model):
    _inherit = "automation.filter"

    def write(self, vals):
        result = super().write(vals)
        if {"domain", "model_id"} & set(vals):
            campaigns = (
                self.env["automation.configuration"]
                .sudo()
                .with_context(active_test=False)
                .search([("filter_id", "in", self.ids)])
            )
            campaigns.sudo(self.env.su)._pan_take_over()
            campaigns._check_pan_filter_target()
            campaigns.filtered(lambda c: c._pan_is_running())._pan_check_running()
        return result
